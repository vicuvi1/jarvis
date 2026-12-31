"""Cartesia's voice: the order of the voices, the free credits, and what happens on a Stop, without
internet, with a wrong key and with used-up credits. A small web server on this PC plays Cartesia
(its answers are written down from docs.cartesia.ai, 2026-12-30); nothing goes to the real one."""
import asyncio
import json
from contextlib import aclosing
from datetime import date
from types import SimpleNamespace

import httpx
import pytest
from aiohttp import web
from pipecat.frames.frames import ErrorFrame
from playwright import sync_api

from core.db import connect
from core.settings import CARTESIA_KEY, DEFAULTS, Settings, env_var
from tests.desktop_page import chromium, initial_state, open_page
from tests.test_edge_tts import Local, StandInEdge, audio
from tests.test_settings_page import app, vault  # noqa: F401
from voice import cartesia, phone_tts, profiles, speech_plan
from voice.cartesia import DEFAULT_VOICE, FREE_CREDITS, SPARE_CREDITS, CartesiaVoice, free_again
from voice.edge import EdgeFirst
from voice.online_voice import HttpVoice, KeyRefused, UsedUp
from voice.reply_cache import ReplyCache
from voice.speech import online_voices
from voice.speech_plan import order_from, order_of, plan_speech

KEY = "sk_car_test_0123456789"
SETTINGS = DEFAULTS | {"voice_order": ["cartesia", "edge", "local"]}


class Service:
    """Cartesia on this PC. status and code: what it answers; parts: the sound, piece by piece."""

    def __init__(self):
        self.status, self.code = 200, ""
        self.parts = [b"\x01\x02\x03", b"\x04\x05\x06"]  # a sample can be cut in two
        self.hang_after = None  # stop sending after this many parts
        self.asked, self.keys = [], []
        self.gone = asyncio.Event()  # the other side closed the connection

    async def speak(self, request):
        self.asked.append(await request.json())
        self.keys.append((request.headers["Authorization"], request.headers["Cartesia-Version"]))
        if self.status != 200:
            return web.json_response({"error_code": self.code, "title": "No", "message": "No"}, status=self.status)
        reply = web.StreamResponse()
        await reply.prepare(request)
        try:
            for number, part in enumerate(self.parts):
                if number == self.hang_after:
                    while True:
                        await asyncio.sleep(0.02)
                        if request.transport is None or request.transport.is_closing():
                            raise ConnectionResetError
                await reply.write(part)
                await asyncio.sleep(0.01)
        except (ConnectionResetError, asyncio.CancelledError):
            self.gone.set()
            raise
        return reply


@pytest.fixture
async def service(monkeypatch):
    playing = Service()
    server = web.Application()
    server.router.add_post("/tts/bytes", playing.speak)
    runner = web.AppRunner(server)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    address = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    monkeypatch.setattr(cartesia, "API", address)
    monkeypatch.setattr(CartesiaVoice, "url", f"{address}/tts/bytes")
    yield playing
    await runner.cleanup()


@pytest.fixture
def on(monkeypatch):
    """on(date): what day it is for the count of the credits."""
    def go(day: str):
        monkeypatch.setattr(cartesia, "today", lambda: date.fromisoformat(day))
    go("2026-12-30")
    return go


class Voice(ReplyCache, EdgeFirst, Local):
    """The voice on this PC with Cartesia and Microsoft's voice in front of it, in this order."""

    def __init__(self, *order, online_only=False, reachable=True):
        super().__init__()
        self.order, self.online_only = order, online_only
        self.edge = next((voice for voice in order if voice.place == "edge"), None)
        self.failures = []
        self.on_speech_failed = lambda *args: self.failures.append(args)
        here = SimpleNamespace(reachable=lambda: reachable, check=lambda: None)
        for voice in order:
            voice.online = here if voice.place == "cartesia" else SimpleNamespace(reachable=lambda: True, check=lambda: None)

    async def say(self, text, context="reply-1"):
        return [frame async for frame in self.run_tts(text, context)]


@pytest.fixture
async def daniel(service):
    voice = CartesiaVoice(KEY, "")
    yield voice
    await voice.aclose()


# It speaks

async def test_it_speaks_with_the_newest_model_and_the_picked_voice(service, daniel, on):
    voice = Voice(daniel, StandInEdge())
    assert audio(await voice.say("It is five.")) == b"\x01\x02\x03\x04\x05\x06"
    asked, = service.asked
    assert asked["model_id"] == "sonic-3.6" and asked["transcript"] == "It is five." and asked["language"] == "en"
    assert asked["voice"] == DEFAULT_VOICE
    assert asked["output_format"] == {"container": "raw", "encoding": "pcm_s16le", "sample_rate": 24000}
    assert service.keys == [(f"Bearer {KEY}", cartesia.API_VERSION)]
    assert voice.last_voice == "cartesia" and voice.fallback == "" and voice.spoken == [] and voice.edge.calls == 0


def test_the_installed_pipecat_knows_this_model():
    from pipecat.services.cartesia.tts import CartesiaTTSService

    assert CartesiaTTSService(api_key="x", settings=CartesiaTTSService.Settings(voice="v"))._settings.model == cartesia.MODEL


async def test_each_language_gets_its_own_voice(service, on):
    voice = CartesiaVoice(KEY, "english", "romanian", "en", both=True)
    for text in ("The weather is fine today.", "Vremea este frumoasă astăzi.", "17"):
        async for _ in voice.stream(text):
            pass
    await voice.aclose()
    assert [(one["voice"], one["language"]) for one in service.asked] == [("english", "en"), ("romanian", "ro"), ("english", "en")]


# A Stop

async def test_a_stop_closes_the_connection_and_nobody_else_speaks(service, daniel, on):
    service.hang_after = 1
    voice = Voice(daniel, StandInEdge())
    frames = []

    async def speak():
        async for frame in voice.run_tts("It is five.", "reply-1"):
            frames.append(frame)

    speaking = asyncio.create_task(speak())
    while not frames:
        await asyncio.sleep(0.01)
    speaking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await speaking
    await asyncio.wait_for(service.gone.wait(), 3)
    assert voice.edge.calls == 0 and voice.spoken == [] and voice.failures == []
    assert not daniel.resting(), "a Stop is no failure of the voice"
    service.hang_after = None
    assert audio(await voice.say("Next one.", "reply-2")), "it speaks again at once"


async def test_after_a_stop_the_next_turn_opens_the_connection_ahead_again(service, daniel, on, monkeypatch):
    opened = []

    async def head(url, timeout):
        opened.append(url)

    monkeypatch.setattr(daniel.client(), "head", head)

    async def user_starts_to_talk():
        daniel.prepare()
        await asyncio.sleep(0.05)

    await user_starts_to_talk()
    [_ async for _ in daniel.stream("It is five.")]
    await user_starts_to_talk()
    assert len(opened) == 1, "after a whole phrase its connection is still there"
    service.hang_after = 1
    async with aclosing(daniel.stream("A longer answer.")) as pieces:
        await anext(pieces)
    await user_starts_to_talk()
    assert len(opened) == 2, "a phrase that was cut off took its connection with it"


async def test_a_stop_before_any_sound_ends_the_request(service, daniel, on):
    service.hang_after = 0
    voice = Voice(daniel, StandInEdge())
    speaking = asyncio.create_task(voice.say("It is five."))
    while not service.asked:
        await asyncio.sleep(0.01)
    speaking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await speaking
    await asyncio.wait_for(service.gone.wait(), 3)
    assert voice.edge.calls == 0 and voice.spoken == []


# The next voice takes over

async def test_without_internet_the_next_voice_speaks_and_nothing_is_sent(service, daniel, on):
    voice = Voice(daniel, StandInEdge(), reachable=False)
    assert audio(await voice.say("It is five.")) == b"edge"
    assert service.asked == [] and cartesia.credits()["used"] == 0
    alone = Voice(daniel, reachable=False)
    assert audio(await alone.say("It is five.")) == b"ko" and alone.fallback == "offline"


async def test_a_server_that_vanished_hands_the_phrase_on(daniel, on, monkeypatch):
    monkeypatch.setattr(CartesiaVoice, "url", "http://127.0.0.1:9/tts/bytes")
    voice = Voice(daniel, StandInEdge())
    assert audio(await voice.say("It is five.")) == b"edge" and voice.last_voice == "edge"


async def test_a_wrong_key_gives_the_phrase_to_the_next_voice_at_once(service, daniel, on):
    service.status, service.code = 401, "unauthorized"
    voice = Voice(daniel, StandInEdge())
    assert audio(await voice.say("It is five.")) == b"edge" and voice.fallback == "key"
    assert cartesia.credits()["problem"] == "key" and cartesia.credits()["used"] == 0
    assert audio(await voice.say("Next reply.", "reply-2")) == b"edge"
    assert len(service.asked) == 1, "it isn't asked again with every sentence"
    cartesia.new_key()
    assert cartesia.credits()["problem"] == ""


async def test_a_slow_start_hands_the_phrase_on(service, daniel, on):
    service.hang_after = 0
    voice = Voice(daniel, StandInEdge())
    assert audio(await asyncio.wait_for(voice.say("It is five."), 2.4)) == b"edge"
    await asyncio.wait_for(service.gone.wait(), 3)


async def test_a_reply_stays_with_the_voice_that_took_over_and_the_next_one_tries_again(service, daniel, on):
    service.status, service.code = 500, "internal_error"
    voice = Voice(daniel, StandInEdge())
    assert audio(await voice.say("One.")) == b"edge"
    service.status = 200
    assert audio(await voice.say("Two.")) == b"edge" and len(service.asked) == 1
    assert audio(await voice.say("Three.", "reply-2")) == b"\x01\x02\x03\x04\x05\x06"


async def test_when_every_online_voice_fails_the_one_on_this_pc_speaks(service, daniel, on):
    service.status, service.code = 500, "internal_error"
    voice = Voice(daniel, StandInEdge())
    voice.edge.fail = "first"
    assert audio(await voice.say("It is five.")) == b"ko"
    assert voice.spoken == ["It is five."]


async def test_a_voice_that_breaks_off_repeats_nothing(service, daniel, on, monkeypatch):
    monkeypatch.setattr("voice.online_voice.GAP_TIMEOUT", 0.2)
    service.hang_after = 1
    voice = Voice(daniel, StandInEdge())
    assert audio(await voice.say("Half a sentence.")) == b"\x01\x02"
    assert voice.edge.calls == 0 and voice.failures == [("reply-1", "Half a sentence.", "stall", True)]


async def test_without_the_local_voice_in_the_order_the_failure_is_said(service, daniel, on):
    service.status, service.code = 401, ""
    voice = Voice(daniel, online_only=True)
    frames = await voice.say("It is five.")
    assert any(isinstance(frame, ErrorFrame) for frame in frames) and voice.spoken == []


# Free only

async def test_the_free_amount_ends_before_it_is_used_up_and_comes_back(service, daniel, on):
    voice = Voice(daniel, StandInEdge())
    cartesia._change(used=FREE_CREDITS - SPARE_CREDITS - 12)
    assert audio(await voice.say("It is five.")) == b"\x01\x02\x03\x04\x05\x06"  # 11 letters
    assert audio(await voice.say("It is six.", "reply-2")) == b"edge"
    assert len(service.asked) == 1 and not cartesia.credits()["speaks"]
    on("2027-01-30")  # it renews today, but nobody says at what hour
    assert audio(await voice.say("It is six.", "reply-3")) == b"edge"
    on("2027-01-31")
    assert audio(await voice.say("It is six.", "reply-4")) == b"\x01\x02\x03\x04\x05\x06"
    assert cartesia.credits()["used"] == len("It is six.")


async def test_only_the_voice_on_this_pc_left_says_used_up(service, daniel, on):
    cartesia._change(used=FREE_CREDITS)
    voice = Voice(daniel)
    assert audio(await voice.say("It is five.")) == b"ko" and voice.fallback == "used_up"
    alone = Voice(daniel, online_only=True)
    assert any(isinstance(frame, ErrorFrame) for frame in await alone.say("It is five.")) and service.asked == []


async def test_when_cartesia_says_used_up_it_is_asked_once_a_day(service, daniel, on):
    """The credits can also go in Cartesia's own playground, which this count doesn't see."""
    service.status, service.code = 402, "quota_exceeded"
    voice = Voice(daniel, StandInEdge())
    assert audio(await voice.say("One.")) == b"edge" and voice.fallback == "used_up"
    assert cartesia.credits() | {"speaks": False, "left": 0, "problem": "used_up"} == cartesia.credits()
    daniel.rests_until = 0
    assert audio(await voice.say("Two.", "reply-2")) == b"edge" and len(service.asked) == 1
    on("2026-12-31")
    assert audio(await voice.say("Three.", "reply-3")) == b"edge" and len(service.asked) == 2
    daniel.rests_until = 0
    on("2027-01-05")
    service.status = 200
    assert audio(await voice.say("Four.", "reply-4")) == b"\x01\x02\x03\x04\x05\x06"
    now = cartesia.credits()
    assert (now["used"], now["day"], now["again"], now["problem"]) == (5, 5, "2027-02-06", "")


async def test_used_up_is_known_by_its_name_whatever_the_status(on):
    for status in (402, 403, 429, 400):
        assert isinstance(cartesia.refusal(httpx.Response(status, json={"error_code": "quota_exceeded"})), UsedUp)
    assert isinstance(cartesia.refusal(httpx.Response(401, text="no json")), KeyRefused)
    busy = cartesia.refusal(httpx.Response(429, json={"error_code": "concurrency_limited"}))
    assert not isinstance(busy, (UsedUp, KeyRefused))


async def test_a_count_that_cant_be_kept_sends_nothing(service, daniel, on, monkeypatch):
    monkeypatch.setattr(cartesia.os, "replace", lambda *args: (_ for _ in ()).throw(PermissionError()))
    voice = Voice(daniel, StandInEdge())
    assert audio(await voice.say("It is five.")) == b"edge" and service.asked == []


def test_a_count_that_cant_be_read_counts_as_used_up(on):
    cartesia.FILE.write_text("{broken", encoding="utf-8")
    assert not cartesia.fits("Hello.") and cartesia.credits()["left"] == 0


def test_the_count_survives_a_restart_and_a_change_of_the_day(on):
    assert cartesia.take("x" * 500)
    assert json.loads(cartesia.FILE.read_text())["used"] == 500
    cartesia.set_day(4)
    assert cartesia.credits()["used"] == 500 and cartesia.credits()["again"] == "2027-01-05"
    cartesia.set_day(99)
    assert cartesia.credits()["day"] == 4


def test_free_only_is_on_until_the_user_switches_it_off(on):
    assert cartesia.credits()["free_only"] is True
    cartesia._change(used=FREE_CREDITS)
    assert not cartesia.take("Hello.")
    cartesia.set_free_only(False)
    assert cartesia.take("Hello.")
    cartesia.set_free_only(True)
    assert not cartesia.take("Hello.")


@pytest.mark.parametrize("day, now, again", [
    (30, "2026-12-30", "2027-01-31"), (31, "2027-01-30", "2027-02-01"), (31, "2027-02-01", "2027-03-01"),
    (15, "2026-12-14", "2026-12-16"), (15, "2026-12-15", "2027-01-16"), (1, "2026-12-31", "2027-01-02")])
def test_the_day_after_the_renewal(day, now, again):
    assert free_again(day, date.fromisoformat(now)).isoformat() == again


# The order

def test_an_order_has_each_voice_once_and_nothing_after_this_pc():
    assert order_from(["cartesia", "edge", "cartesia", "local", "openai"]) == ("cartesia", "edge", "local")
    assert order_from(["x", 5, None]) == order_from("edge") == order_from(None) == ()
    assert order_of({"voice_order": [], "tts_engine": "auto"}) == ("edge", "local"), "as before for who never chose"
    assert order_of({"voice_order": ["local"], "tts_engine": "auto"}) == ("local",)


def test_the_voices_are_made_in_the_users_order(monkeypatch):
    monkeypatch.delenv("TTS_ENGINE", raising=False)
    monkeypatch.setattr(speech_plan, "env_var", lambda name: KEY)
    monkeypatch.setattr("voice.speech.env_var", lambda name: KEY if name == CARTESIA_KEY else None)
    edge = StandInEdge()
    for order in (["cartesia", "edge", "local"], ["edge", "cartesia", "local"], ["edge", "cartesia"]):
        plan = plan_speech(SETTINGS | {"voice_order": order})
        assert plan.places == tuple(order) and plan.online_only is ("local" not in order)
        assert [voice.place for voice in online_voices(plan, SETTINGS, edge)] == [one for one in order if one != "local"]
    plan = plan_speech(SETTINGS)
    assert plan.lines() == ["What Jarvis says goes to Cartesia. When that fails, it goes to Microsoft's online voices. "
                            "The voice on this PC takes over when that fails."]
    local = plan_speech(SETTINGS | {"voice_order": ["local"]}, both=True)
    assert local.places == ("local",) and online_voices(local, SETTINGS, None) == ()


# The phone

async def test_the_phone_uses_the_same_order(monkeypatch, on):
    asked = []

    async def mp3(text, key, voice, language, timeout):
        asked.append((key, voice, language))
        if len(asked) > 1:
            raise UsedUp
        return b"cartesia-mp3"

    async def edge(text, voice, **tuned):
        return b"edge-mp3"

    monkeypatch.delenv("TTS_ENGINE", raising=False)
    monkeypatch.setattr(speech_plan, "env_var", lambda name: KEY)
    monkeypatch.setattr(phone_tts, "env_var", lambda name: KEY)
    monkeypatch.setattr(cartesia, "speak_mp3", mp3)
    monkeypatch.setattr(phone_tts, "_edge_mp3", edge)
    settings = SETTINGS | {"cartesia_voice": "one", "cartesia_voice_ro": "two", "both_languages": True}
    assert (await phone_tts.speak_for_phone("The weather is fine today.", settings)).audio == b"cartesia-mp3"
    assert (await phone_tts.speak_for_phone("Vremea este frumoasă astăzi.", settings)).audio == b"edge-mp3"
    assert asked == [(KEY, "one", "en"), (KEY, "two", "ro")]
    only = settings | {"voice_order": ["cartesia", "local"]}
    assert (await phone_tts.speak_for_phone("The weather is fine today.", only)).voice == "text", "no voice that wasn't chosen"


async def test_the_phones_answer_counts_too(service, on):
    assert await cartesia.speak_mp3("It is five.", KEY, "", "en", 5) == b"\x01\x02\x03\x04\x05\x06"
    assert service.asked[0]["output_format"]["container"] == "mp3" and cartesia.credits()["used"] == 11
    cartesia._change(used=FREE_CREDITS)
    assert await cartesia.speak_mp3("It is five.", KEY, "", "en", 5) == b"" and len(service.asked) == 1


# The preview

async def test_a_preview_says_who_spoke_and_why(service, on, monkeypatch):
    def make_tts(language, name, local, online, online_only, chunking):
        return Voice(*online, online_only=online_only)

    monkeypatch.delenv("TTS_ENGINE", raising=False)
    for module in ("voice.speech_plan", "voice.speech"):
        monkeypatch.setattr(f"{module}.env_var", lambda name: KEY)
    monkeypatch.setattr(profiles, "make_tts", make_tts)
    draft = SETTINGS | {"voice_order": ["cartesia", "local"]}
    sound, _, heard = await profiles.preview(draft)
    assert sound == b"\x01\x02\x03\x04\x05\x06" and heard.startswith("You heard Daniel") and "Cartesia" in heard
    assert cartesia.credits()["used"] == len(profiles.SAMPLE)
    service.status, service.code = 401, ""
    _, _, heard = await profiles.preview(draft)
    assert heard.startswith("Cartesia didn't speak (") and heard.endswith("so you heard the voice on this PC.") and "key" in heard
    cartesia._change(used=FREE_CREDITS)
    _, _, heard = await profiles.preview(draft)
    assert "free amount is used up" in heard and "voice on this PC" in heard and len(service.asked) == 2


# The key

class Answers:
    """httpx.get as Cartesia answers it for a key."""

    def __init__(self, status=200):
        self.status, self.headers = status, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        self.headers.append(headers)
        if self.status is None:
            raise httpx.ConnectError("offline")
        return httpx.Response(self.status, json={"data": [], "has_more": False})


def test_a_pasted_key_works_at_once_and_is_kept_in_the_keyring_only(app, vault, monkeypatch, on):  # noqa: F811
    restarts = []
    monkeypatch.setattr(app, "settings_changed", lambda keys: restarts.append(keys))
    monkeypatch.setattr(cartesia.httpx, "get", Answers())
    card = app.prefs.do("cartesia")
    assert (card["has_key"], card["source"], card["order"]) == (False, "No key yet", ["edge", "local"])
    card = app.prefs.do("cartesia", "key", f"  {KEY} ")
    assert (card["error"], card["has_key"], card["source"]) == ("", True, "Windows Credential Manager")
    assert card["order"] == ["cartesia", "edge", "local"] and restarts == [{"voice_order"}]
    assert env_var(CARTESIA_KEY) == KEY and vault.passwords[("jarvis", f"app.{CARTESIA_KEY}")] == KEY
    assert plan_speech(app.settings.all()).places == ("cartesia", "edge", "local")
    kept = json.dumps([card, app.prefs.do("services"), app.prefs.do("changed"), app.initial_state()], default=str)
    assert KEY not in kept and KEY not in "\n".join(app.db.iterdump())
    row = {one["name"]: one for one in app.prefs.do("services")[2]["rows"]}["Cartesia"]
    assert (row["state"], row["used"], row["source"]) == ("ready", "Speaks", "Windows Credential Manager")

    app.settings.set("voice_order", ["edge", "cartesia"])
    assert app.prefs.do("cartesia", "key", KEY)["order"] == ["edge", "cartesia"], "a new key leaves the user's order"
    card = app.prefs.do("cartesia", "remove")
    assert (card["has_key"], card["order"]) == (False, ["edge"]) and not vault.passwords


@pytest.mark.parametrize("key, status, said", [
    ("", 200, "Paste your key"), ("sk_car_admin_1", 200, "admin key"), (KEY, 401, "doesn't accept"),
    (KEY, None, "couldn't be reached"), (KEY, 500, "had a problem")])
def test_a_key_that_doesnt_work_isnt_kept(app, vault, monkeypatch, key, status, said):  # noqa: F811
    monkeypatch.setattr(app, "settings_changed", lambda keys: pytest.fail("nothing changed"))
    monkeypatch.setattr(cartesia.httpx, "get", Answers(status))
    card = app.prefs.do("cartesia", "key", key)
    assert said in card["error"] and not card["has_key"] and card["order"] == ["edge", "local"] and not vault.passwords


def test_the_voices_come_page_by_page_with_the_recommended_ones_first(monkeypatch):
    pages = {None: {"data": [{"id": "b", "name": "Bea", "gender": "feminine"}], "has_more": True},
             "b": {"data": [{"id": "a", "name": "Al", "gender": "masculine"}], "has_more": False}}
    seen = []

    def answer(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=pages[request.url.params.get("starting_after")])

    real = httpx.Client
    monkeypatch.setattr(cartesia.httpx, "Client", lambda **options: real(transport=httpx.MockTransport(answer), **options))
    found = cartesia.voices(KEY, "ro")
    assert list(found) == ["a", "b"] and [one["language"] for one in seen] == ["ro", "ro"]
    assert next(iter(cartesia.voices(KEY, "en"))) == DEFAULT_VOICE


def test_only_real_ids_and_orders_are_saved(tmp_path):
    from ui.app import JarvisApp

    settings = Settings(connect(tmp_path / "jarvis.db"))
    api = SimpleNamespace(settings=settings, engine=None, settings_changed=lambda keys: None, choose_microphone=lambda index: None)
    JarvisApp.save_settings(api, {"voice_order": ["edge", "cartesia", "local"], "cartesia_voice": DEFAULT_VOICE, "cartesia_voice_ro": "../x"})
    assert settings.get("voice_order") == ["edge", "cartesia", "local"]
    assert settings.get("cartesia_voice") == DEFAULT_VOICE and settings.get("cartesia_voice_ro") == ""
    JarvisApp.save_settings(api, {"voice_order": ["x"]})
    assert settings.get("voice_order") == ["edge", "cartesia", "local"]


# The page

PLACES = {"edge": {"name": "Microsoft's online voice", "ready": True}, "cartesia": {"name": "Cartesia", "ready": True},
          "local": {"name": "The voice on this PC", "ready": True}}
CREDITS = {"used": 5000, "day": 30, "again": "2027-01-31", "free_only": True, "problem": "", "left": 15000, "total": 20000,
           "spare": 1000, "minutes": 20, "speaks": True}
NO_KEY = {"has_key": False, "saved_here": False, "source": "No key yet", "order": ["edge", "local"], "error": "", "credits": CREDITS,
          "places": PLACES | {"cartesia": {"name": "Cartesia", "ready": False}}}
WITH_KEY = NO_KEY | {"has_key": True, "saved_here": True, "source": "Windows Credential Manager", "places": PLACES,
                     "order": ["cartesia", "edge", "local"]}


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def voice_page(browser, card):
    page, errors = open_page(browser, width=1440, height=900, reduced=True, answers={"prefs.cartesia": card, "sound_check": {
        "message": "You heard Daniel, one of Cartesia's voices."}, "save_settings": initial_state()["settings"]}, state=initial_state())
    page.evaluate("openSettings('voice')")
    page.wait_for_function("document.getElementById('cartesia-key-now').textContent !== ''")
    return page, errors


def calls(page, *name):
    return [call for call in page.evaluate("window.calls") if tuple(call[:len(name)]) == name]


def order_shown(page):
    return page.evaluate("[...document.querySelectorAll('#voice-order select')].map((select) => select.value)")


def test_pasting_the_key_on_the_page(browser):
    page, errors = voice_page(browser, NO_KEY)
    assert not page.is_visible("#cartesia-more") and not page.is_visible("#cartesia-remove")
    assert order_shown(page) == ["edge", "local"]
    assert page.evaluate("document.querySelector('#voice-order option[value=cartesia]').disabled")
    page.evaluate(f"window.sampleAnswers['prefs.cartesia'] = {json.dumps(WITH_KEY)}")
    page.fill("#cartesia-key", KEY)
    page.press("#cartesia-key", "Enter")
    page.wait_for_function("document.getElementById('cartesia-note').textContent.startsWith('Saved')")
    assert ["prefs", "cartesia", "key", KEY] in calls(page, "prefs", "cartesia")
    assert page.input_value("#cartesia-key") == "" and page.is_visible("#cartesia-more")
    assert order_shown(page) == ["cartesia", "edge", "local"] and page.is_checked("#cartesia-free")
    assert "15,000 of 20,000" in page.inner_text("#cartesia-left") and "20 minutes" in page.inner_text("#cartesia-left")
    assert errors == []


def test_a_refused_key_stays_in_the_field_with_the_reason(browser):
    page, errors = voice_page(browser, NO_KEY | {"error": "Cartesia doesn't accept that key. Copy it again."})
    page.fill("#cartesia-key", KEY)
    page.click("#cartesia-save")
    page.wait_for_function("document.getElementById('cartesia-note').textContent.includes('accept')")
    assert page.input_value("#cartesia-key") == KEY and not page.is_visible("#cartesia-more")
    page.evaluate("showSettingsTab('basics')")
    assert page.input_value("#cartesia-key") == "", "no typed key outlives the place it was typed in"
    assert errors == []


def test_the_order_is_changed_and_saved_on_the_page(browser):
    page, errors = voice_page(browser, WITH_KEY)
    assert [label.split("\n")[0].strip() for label in page.locator("#voice-order label").all_inner_texts()] == [
        "Speaks first", "Speaks second", "Speaks third"]
    page.select_option("#voice-order [data-slot='0']", "edge")
    assert order_shown(page) == ["edge", "cartesia", "local"]
    page.wait_for_function("window.calls.some((call) => call[0] === 'save_settings')")
    assert calls(page, "save_settings")[-1][1] == {"voice_order": ["edge", "cartesia", "local"]}
    page.select_option("#voice-order [data-slot='1']", "local")
    assert order_shown(page) == ["edge", "local"]
    page.select_option("#voice-order [data-slot='1']", "cartesia")
    assert order_shown(page) == ["edge", "cartesia", "local"]
    page.select_option("#voice-order [data-slot='2']", "")
    assert order_shown(page) == ["edge", "cartesia", ""]
    page.select_option("#voice-order [data-slot='0']", "local")
    assert order_shown(page) == ["local"]
    assert errors == []


def test_free_only_the_day_and_the_preview(browser):
    used_up = CREDITS | {"left": 900, "used": 19100, "speaks": False}
    page, errors = voice_page(browser, WITH_KEY | {"credits": used_up})
    assert page.inner_text("#cartesia-left") == "Used up. Your next voice speaks until 31 January, then Cartesia is back."
    page.locator("#cartesia-free").evaluate("(node) => node.click()")
    page.wait_for_function("window.calls.some((call) => call[1] === 'cartesia' && call[2] === 'free_only')")
    assert calls(page, "prefs", "cartesia", "free_only")[-1][3] is False
    page.select_option("#cartesia-day", "4")
    page.wait_for_function("window.calls.some((call) => call[1] === 'cartesia' && call[2] === 'day')")
    assert calls(page, "prefs", "cartesia", "day")[-1][3] == 4
    page.click("#cartesia-preview")
    page.wait_for_function("document.getElementById('cartesia-heard').textContent.startsWith('You heard')")
    assert calls(page, "sound_check")[-1][7]["voice_order"] == ["cartesia", "local"]
    assert errors == []


def test_the_page_loads_nothing_when_the_card_is_late(browser):
    page, errors = open_page(browser, width=1024, height=768, reduced=True, answers={"prefs.cartesia": None}, state=initial_state())
    page.evaluate("openSettings('voice')")
    page.wait_for_selector("#voice-order select")
    assert order_shown(page) == ["edge", "local"] and errors == []


def test_http_voices_warm_up_without_sending_words():
    assert HttpVoice.warm_url == "" and CartesiaVoice.warm_url and "tts" not in CartesiaVoice.warm_url

"""The voice room: the knobs of each voice, services with a key of the user's own, the letters they give for free, a
change while Jarvis runs, and takes to compare. The services are played by a stand-in on this PC (their answers are
written down from their documentation, 2027-01-01); nothing goes to a real one."""
import asyncio
import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from pipecat.frames.frames import ErrorFrame
from playwright import sync_api

from core.settings import DEFAULTS, VOICE_KEYS
from tests.desktop_page import chromium, initial_state, open_page, send
from tests.test_edge_tts import Local, StandInEdge, audio
from tests.test_engine import engine as running_engine  # noqa: F401
from tests.test_settings_page import app, vault  # noqa: F401
from voice import letters, room, services, speech, speech_plan, supertonic, takes
from voice.edge import EdgeFirst
from voice.reply_cache import ReplyCache
from voice.services import SERVICES, aws_headers

KEYS = {"elevenlabs": "sk_eleven", "speechify": "sk_speechify", "azure": "azure-key", "polly": "AKIAUSER:secret/words"}
PCM = np.arange(2400, dtype=np.int16).tobytes()


@pytest.fixture(autouse=True)
def count(tmp_path, monkeypatch):
    monkeypatch.setattr(letters, "FILE", tmp_path / "voice_letters.json")
    return letters.FILE


def mp3() -> bytes:
    """Half a second of sound as MP3."""
    import io

    import av

    file = io.BytesIO()
    with av.open(file, "w", format="mp3") as made:
        stream = made.add_stream("libmp3lame", rate=24000, layout="mono")
        frame = av.AudioFrame.from_ndarray(np.full((1, 12000), 3000, np.int16), format="s16p", layout="mono")
        frame.rate = 24000
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            made.mux(packet)
    return file.getvalue()


def voice(place: str, answer, language="en", both=False, **knobs):
    """One service whose requests go to answer(request) on this PC."""
    settings = {"voice_room": {place: {"voice": "one", "voice_ro": "two"} | knobs}}
    made = SERVICES[place](KEYS[place], room.knobs(settings, place), language, both)
    made._client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return made


async def heard(made, text="It is five.") -> bytes:
    return b"".join([piece async for piece in made.stream(text)])


# The knobs

def test_only_knobs_that_exist_within_their_range_are_kept():
    wild = {"azure": {"region": "evil.example/", "speed": 500, "voice": "en-US-AvaNeural", "pitch": True, "x": 1}, "nobody": {"speed": 100},
            "local": {"warm": 1, "share": 30, "voice": "M9"}, "cartesia": "fast", "openai": {"how": "x" * 301}}
    assert room.clean(wild) == {"azure": {"voice": "en-US-AvaNeural"}, "local": {"share": 30}}
    assert room.clean(None) == room.clean([1]) == {}
    now = room.merged({"local": {"share": 30, "speed": 90}}, {"local": {"speed": 110}, "polly": {"region": "us-east-1"}})
    assert now == {"local": {"share": 30, "speed": 110}, "polly": {"region": "us-east-1"}}
    assert room.knobs({"voice_room": now}, "local")["speed"] == 110 and room.knobs({}, "azure")["region"] == "westeurope"


# The services: what is sent, and what comes back

@pytest.mark.parametrize("place, address, inside", [
    ("elevenlabs", "https://api.elevenlabs.io/v1/text-to-speech/one/stream?output_format=pcm_24000", '"speed":1.1'),
    ("speechify", "https://api.speechify.ai/v1/audio/stream", "<prosody rate=\\\"110%\\\">It is five.</prosody>"),
    ("azure", "https://westeurope.tts.speech.microsoft.com/cognitiveservices/v1", "<voice name=\"one\"><prosody rate=\"+10%\">It is five.</prosody>"),
    ("polly", "https://polly.eu-central-1.amazonaws.com/v1/speech", "<speak><prosody rate=\\\"110%\\\">It is five.</prosody></speak>")])
async def test_each_service_gets_its_own_request_and_its_sound_is_played(place, address, inside):
    asked = []

    def answer(request):
        asked.append(request)
        return httpx.Response(200, content=mp3() if SERVICES[place].mp3 else PCM)

    made = voice(place, answer, speed=110)
    sound = await heard(made)
    assert sound == PCM if not SERVICES[place].mp3 else 0.4 < len(sound) / 48000 < 0.7
    request, = asked
    assert str(request.url) == address and inside in request.content.decode()
    secret = KEYS[place].split(":")[-1]
    assert secret in "".join(request.headers.values()) or place == "polly"
    assert place != "polly" or secret not in str(request.headers) + request.content.decode(), "only a signature is sent"
    assert letters.card(place)["used"] == len("It is five.")


def test_words_that_look_like_markup_stay_words():
    made = voice("azure", None)
    body = made.request('5 < 6 & "so" </voice>')["content"].decode()
    assert "5 &lt; 6 &amp; \"so\" &lt;/voice&gt;</voice></speak>" in body


def test_each_language_gets_its_voice_and_a_service_without_one_is_passed_over():
    romanian = "Vremea este frumoasă astăzi, mergem la plimbare."
    made = voice("speechify", None, both=True)
    assert (made.voice_for("The weather is fine today."), made.voice_for(romanian)) == ("one", "two")
    assert json.dumps(made.request(romanian)["json"]).count("ro-RO") == 1
    assert not voice("polly", None, both=True, voice_ro="").can_say(romanian), "the next voice in the order speaks it"
    assert voice("elevenlabs", None, both=True, voice_ro="").voice_for(romanian) == "one", "its voices speak Romanian too"


@pytest.mark.parametrize("place, status, body, reason", [
    ("elevenlabs", 401, '{"detail":{"status":"invalid_api_key"}}', "key"), ("elevenlabs", 401, '{"detail":{"status":"quota_exceeded"}}', "used_up"),
    ("speechify", 402, "{}", "used_up"), ("azure", 401, "", "key"), ("azure", 429, "", "error"),
    ("azure", 403, '{"error":{"message":"Out of call volume quota for F0."}}', "used_up"), ("polly", 403, "{}", "key"), ("polly", 500, "", "error")])
async def test_a_refused_phrase_goes_to_the_next_voice_and_isnt_counted(place, status, body, reason):
    class Voice(ReplyCache, EdgeFirst, Local):
        pass

    made = voice(place, lambda request: httpx.Response(status, text=body))
    made.online = SimpleNamespace(reachable=lambda: True, check=lambda: None)
    both = Voice()
    both.order, both.online_only, both.edge = (made, StandInEdge()), False, None
    both.order[1].online = made.online
    both.on_speech_failed = lambda *args: None
    frames = [frame async for frame in both.run_tts("It is five.", "reply")]
    assert audio(frames) == b"edge" and not any(isinstance(frame, ErrorFrame) for frame in frames)
    assert both.fallback == reason and letters.card(place)["used"] == 0
    assert made.resting() is (reason in ("key", "used_up"))


def test_amazons_own_example_gets_the_same_signature():
    """"get-vanilla" of AWS' Signature Version 4 test suite."""
    at = datetime(2015, 8, 30, 12, 36, tzinfo=UTC)
    signed = aws_headers("GET", "example.amazonaws.com", "/", "", b"", "AKIDEXAMPLE", "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
                         "us-east-1", "service", at, more={})
    assert signed["authorization"].endswith("Signature=5fa00fa31553b73ebf1942676e86291e8372ff2a2260956d9b8aae1d763fbf31")


# The free amount

def test_a_service_that_could_send_a_bill_stops_before_the_free_amount_is_over(count, monkeypatch):
    nearly = letters.FREE["azure"] * 95 // 100
    count.write_text(json.dumps({"azure": {"month": letters.month(), "letters": nearly - 5, "free_only": True},
                                 "elevenlabs": {"month": letters.month(), "letters": 30_000, "free_only": True}}))
    assert letters.take("azure", "five.") and not letters.take("azure", "x") and not letters.card("azure")["speaks"]
    assert letters.take("elevenlabs", "It only stops, it never costs."), "the service itself says when it is used up"
    letters.set_free_only("azure", False)
    assert letters.take("azure", "The user switched the limit off.")

    class NextMonth(date):
        @classmethod
        def today(cls):
            return cls(2999, 1, 1)

    monkeypatch.setattr(letters, "date", NextMonth)
    assert letters.card("azure")["used"] == 0 and letters.card("azure")["free_only"] is False


def test_a_count_that_cant_be_read_means_used_up(count):
    count.write_text("{broken")
    assert not letters.take("polly", "x") and not letters.card("azure")["speaks"] and letters.take("speechify", "x")


# The running voice

def with_keys(monkeypatch, *places):
    monkeypatch.delenv("TTS_ENGINE", raising=False)
    kept = {VOICE_KEYS[place]: KEYS.get(place, "key") for place in places}
    monkeypatch.setattr(speech_plan, "env_var", kept.get)


class Running(ReplyCache, EdgeFirst, Local):
    """A voice on this PC as make_tts gives it."""

    def __init__(self, settings):
        super().__init__()
        self.voice_model = (settings["tts"], speech.voice_for(settings))
        self._settings = SimpleNamespace(speed=1.0, voice="af_heart", language="en")
        self.order = ()


def test_a_turned_knob_reaches_the_voice_that_is_running(monkeypatch):
    with_keys(monkeypatch, "elevenlabs")
    settings = DEFAULTS | {"voice_order": ["elevenlabs", "edge", "local"], "voice_room": {"elevenlabs": {"voice": "ana", "speed": 90}}}
    running = Running(settings)
    running.order = (StandInEdge(),)
    assert speech.takes_voice(running, settings)
    before = speech.change_voice(running, settings)
    assert [one.place for one in before] == ["edge"] and [one.place for one in running.order] == ["elevenlabs", "edge"]
    assert running.order[0].knobs["speed"] == 90 and running.order[0].voice_for("Hello there") == "ana"
    speech.change_voice(running, settings | {"voice_room": {"local": {"speed": 120, "pauses": 50}}})
    assert (running.local_speed, running.pause_scale) == (1.2, 0.5)
    assert not speech.takes_voice(running, settings | {"tts": "supertonic"}), "another model: the voice starts again"
    assert not speech.takes_voice(running, settings | {"voice_order": ["local"]}), "the pieces of a reply change too"


async def test_of_two_quick_changes_the_last_one_speaks(running_engine, monkeypatch):  # noqa: F811
    with_keys(monkeypatch)
    engine = running_engine
    engine.tts, engine.status = Running(DEFAULTS), "speaking"
    engine.tts.second, engine.tts.order = None, (StandInEdge(),)
    engine.started_with = (dict(DEFAULTS), "key")
    for speed in (110, 130):
        await engine._apply_live(DEFAULTS | {"voice_room": {"local": {"speed": speed}}})
        await asyncio.sleep(0.06)
    engine.status = "idle"
    await asyncio.sleep(0.25)
    assert engine.tts.local_speed == 1.3


def test_supertonic_speaks_at_every_speed_the_page_offers():
    asked = []

    def synthesize(text, *, speed, **_):
        assert 0.7 <= speed <= 2.0, "its package refuses others"
        asked.append(speed)
        return np.zeros(100), 0.1

    tts = SimpleNamespace(model=SimpleNamespace(synthesize=synthesize), look=None, steps=5)
    for speed in (0.6, 1.0, 1.4):
        supertonic.SupertonicService.make(tts, "Hello.", "en", speed)
    assert asked == [0.7, 1.05, pytest.approx(1.47)]


def test_the_bigger_part_of_the_users_mix_gives_the_accent():
    local = room.knobs({}, "local") | {"first": "bm_george", "second": "af_heart"}
    name, mix, accent = speech.own_mix(local | {"share": 70})
    assert mix == {"bm_george": 0.7, "af_heart": pytest.approx(0.3)} and accent.value == "en-GB" and "70" in name
    assert speech.own_mix(local | {"share": 20})[2].value == "en-US"
    assert speech.own_mix(local | {"second": "bm_george"})[:2] == ("bm_george", {"bm_george": 1.0})
    assert speech.own_mix(local | {"first": "own_mix"})[1].keys() == {"bm_george", "af_heart"}, "a mix is never mixed again"


# Takes

@pytest.fixture
def booth(monkeypatch):
    """Takes with pretend voices, and every voice that was made."""
    with_keys(monkeypatch, "elevenlabs")
    built = []

    def make_tts(language, name, chosen, online, online_only, local):
        built.append(Running(DEFAULTS | {"tts": name}))
        built[-1].voice_model = (name, chosen)
        speech.give_online(built[-1], online, online_only)
        return built[-1]

    async def stream(self, text):
        yield PCM

    monkeypatch.setattr(takes, "make_tts", make_tts)
    monkeypatch.setattr(services.ElevenLabsVoice, "stream", stream)
    monkeypatch.setattr(speech.EdgeVoice, "stream", stream)
    monkeypatch.setattr("voice.online_voice.Online.reachable", lambda self: True)
    return takes.Takes(), built


SETTINGS = DEFAULTS | {"voice_room": {"elevenlabs": {"voice": "ana"}}}


def test_a_take_is_one_voice_alone_and_the_last_five_stay(booth):
    made, built = booth
    take = made.make(SETTINGS, "local", "  Hello.  ")
    assert (take["number"], take["place"], take["text"], take["engine"], take["pcm"]) == (1, "local", "Hello.", "Kokoro", b"ko")
    assert made.make(SETTINGS, "elevenlabs", "Hello.")["pcm"] == PCM and len(built) == 1, "no model is loaded again for it"
    for _ in range(5):
        made.make(SETTINGS, "edge", "")
    assert [one["number"] for one in made.listed()] == [7, 6, 5, 4, 3] and all("pcm" not in one for one in made.listed())
    assert made.find(1) is None and made.settings_of(1, SETTINGS) == {}
    assert made.make(SETTINGS, "local", "Vremea este frumoasă astăzi.")["language"] == "ro"


def test_a_voice_that_cant_speak_says_why_and_no_other_takes_over(booth, monkeypatch):
    made, _ = booth

    async def refused(self, text):
        raise services.KeyRefused
        yield b""

    monkeypatch.setattr(services.ElevenLabsVoice, "stream", refused)
    with pytest.raises(ValueError, match="ElevenLabs couldn't speak: .*key"):
        made.make(SETTINGS, "elevenlabs", "Hello.")
    with pytest.raises(ValueError, match="no voice picked"):
        made.make(SETTINGS | {"voice_room": {}}, "elevenlabs", "Hello.")
    assert made.listed() == []


def test_choosing_a_take_brings_back_how_it_was_made(booth):
    made, _ = booth
    made.make(SETTINGS | {"voice_room": {"elevenlabs": {"voice": "ana", "speed": 80}}}, "elevenlabs", "Hello.")
    now = SETTINGS | {"voice_order": ["edge", "local"], "edge_voice": "en-US-AvaMultilingualNeural", "tts": "supertonic",
                      "voice_room": {"elevenlabs": {"voice": "bea", "speed": 110}, "local": {"speed": 90}}}
    chosen = made.settings_of(1, now)
    assert chosen["voice_order"] == ["elevenlabs", "edge", "local"]
    assert chosen["voice_room"]["elevenlabs"]["voice"] == "ana" and chosen["voice_room"]["elevenlabs"]["speed"] == 80
    assert chosen["voice_room"]["local"] == {"speed": 90}, "the other voices keep what they have now"
    assert set(chosen) == {"voice_order", "voice_room"}
    made.make(SETTINGS, "edge", "Hello.")
    chosen = made.settings_of(2, now)
    assert chosen["edge_voice"] == SETTINGS["edge_voice"] and "tts" not in chosen


async def test_play_closes_the_ears_and_a_stop_keeps_the_take(booth):
    made, _ = booth
    written, events = [], []

    async def write(frame):
        written.append(frame)
        assert engine.gate.muted
        if len(written) == stop_after:
            engine.cancel_check = True
        return True

    gate = SimpleNamespace(held=False, muted=False, talking_secs=None, recent=[])
    engine = SimpleNamespace(gate=gate, output=SimpleNamespace(sample_rate=24000, write_audio_frame=write), status="idle", checking=False,
                             cancel_check=False, muted=False, on_event=events.append)
    stop_after = 0
    result = await made.play(engine, SETTINGS, "elevenlabs", "Hello.")
    assert result["played"] == 1 and events == [{"type": "take", "number": 1, "secs": 0.1}] and len(written) == 3
    stop_after = 4
    assert (await made.again(engine, 1))["error"] == "Stopped." and len(written) == 4 and made.find(1)
    assert not gate.muted and not engine.checking
    engine.status = "speaking"
    assert "Wait" in (await made.play(engine, SETTINGS, "local", "Hello."))["error"]


# The key of a service, through the page's own door

VOICES = {"elevenlabs": {"voices": [{"voice_id": "zed", "name": "Zed", "category": "premade", "labels": {"gender": "male"}},
                                    {"voice_id": "own", "name": "Mine", "category": "cloned"}]},
          "speechify": [{"id": "ana", "display_name": "Ana", "locale": "ro-RO", "gender": "female"}, {"id": "al", "display_name": "Al", "locale": "en-US"}],
          "azure": [{"ShortName": "en-US-AvaMultilingualNeural", "DisplayName": "Ava", "Locale": "en-US", "Gender": "Female"},
                    {"ShortName": "ro-RO-EmilNeural", "DisplayName": "Emil", "Locale": "ro-RO", "Gender": "Male"}],
          "polly": {"Voices": [{"Id": "Joanna", "Name": "Joanna", "LanguageCode": "en-US", "SupportedEngines": ["neural", "standard"]},
                               {"Id": "Carmen", "Name": "Carmen", "LanguageCode": "ro-RO", "SupportedEngines": ["standard"]}]}}


@pytest.fixture
def asks(monkeypatch):
    """Every request that only reads; asks.status is what the service answers."""
    seen = SimpleNamespace(requests=[], status=200, body=None)

    def answer(request):
        seen.requests.append(request)
        place = next(place for place, words in (("elevenlabs", "eleven"), ("speechify", "speechify"), ("azure", "microsoft"), ("polly", "polly"))
                     if words in request.url.host)
        return httpx.Response(seen.status, json=VOICES[place]) if seen.status == 200 else httpx.Response(seen.status, text=seen.body or "")

    real = httpx.Client
    monkeypatch.setattr(services.httpx, "Client", lambda **options: real(transport=httpx.MockTransport(answer), **options))
    return seen


@pytest.mark.parametrize("place, picked", [
    ("elevenlabs", {"voice": "zed", "voice_ro": ""}), ("speechify", {"voice": "al", "voice_ro": "ana"}),
    ("azure", {"region": "northeurope", "voice": "en-US-AvaMultilingualNeural", "voice_ro": "ro-RO-EmilNeural"}),
    ("polly", {"region": "northeurope", "voice": "Joanna:neural", "voice_ro": "Carmen:standard"})])
def test_a_pasted_key_works_at_once_and_stays_in_the_keyring(app, vault, asks, monkeypatch, place, picked):  # noqa: F811
    changed = []
    monkeypatch.setattr(app, "settings_changed", changed.append)
    card = app.prefs.do("room", "key", place, {"key": f" {KEYS[place]} ", "region": "NorthEurope"})
    assert card["error"] == "" and card["order"][0] == place and card["places"][place]["ready"] and card["places"][place]["saved_here"]
    assert app.settings.get("voice_room")[place] == picked and changed == [{"voice_order"}]
    assert vault.passwords == {("jarvis", f"app.{VOICE_KEYS[place]}"): KEYS[place]}
    kept = json.dumps([card, app.prefs.do("services"), app.initial_state()], default=str) + "\n".join(app.db.iterdump())
    assert KEYS[place].split(":")[-1] not in kept
    assert not letters.FILE.exists(), "checking a key uses nothing of the free amount"

    restarts = []
    monkeypatch.setattr(app, "restart_engine", lambda: restarts.append(1))
    assert app.prefs.do("room", "key", place, {"key": f"{KEYS[place]}2", "region": "northeurope"})["error"] == ""
    assert restarts == [1] and len(changed) == 1, "the voice that speaks already still holds the old key"
    vault.passwords[("jarvis", f"app.{VOICE_KEYS[place]}")] = KEYS[place]

    app.settings.set("voice_room", room.merged(app.settings.get("voice_room"), {place: {"speed": 80}}))
    asks.status, before = 401, dict(vault.passwords)
    assert "doesn't accept" in app.prefs.do("room", "key", place, {"key": "another", "region": "northeurope"})["error"]
    assert vault.passwords == before, "a wrong key never replaces the right one"
    gone = app.prefs.do("room", "remove", place)
    assert gone["order"] == ["edge", "local"] and not gone["places"][place]["ready"] and not vault.passwords
    assert app.settings.get("voice_room")[place]["speed"] == 80, "the knobs are still there for the next key"


def test_a_key_that_came_by_itself_gets_a_voice(app, vault, asks):  # noqa: F811
    """From another PC or a Windows variable: without a voice picked it would never speak."""
    vault.passwords[("jarvis", "app.ELEVENLABS_API_KEY")] = KEYS["elevenlabs"]
    found = app.prefs.do("room", "voices", "elevenlabs")
    assert found["picked"] == {"voice": "zed"} == app.settings.get("voice_room")["elevenlabs"]
    app.settings.set("voice_room", {"elevenlabs": {"voice": "ana"}})
    assert app.prefs.do("room", "voices", "elevenlabs")["picked"] == {}, "a choice stays"


def test_a_key_without_its_region_or_rights_says_what_to_do(app, vault, asks):  # noqa: F811
    assert "region" in app.prefs.do("room", "key", "azure", {"key": "k", "region": "x/../"})["error"] and not asks.requests
    assert "Paste" in app.prefs.do("room", "key", "azure", {})["error"]
    asks.status, asks.body = 401, '{"detail":{"status":"missing_permissions"}}'
    assert "may not do that" in app.prefs.do("room", "key", "elevenlabs", {"key": "k"})["error"] and not vault.passwords
    assert "isn't there" in app.prefs.do("room", "key", "nobody", {"key": "k"})["error"]


# The page

@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        opened = chromium(playwright)
        yield opened
        opened.close()


def take(number, place, **settings):
    return {"number": number, "place": place, "text": "Hello.", "language": "en", "engine": "Kokoro", "first_ms": 420, "secs": 2.0,
            "settings": settings}


def room_page(browser, ready=(), width=1440, answers=None, **card):
    state = initial_state()
    for place in ready:
        state["room"]["places"][place] |= {"ready": True, "saved_here": True}
    state["room"] |= card
    page, errors = open_page(browser, width=width, height=900, reduced=True, state=state, answers={"save_settings": state["settings"]} | (answers or {}))
    page.evaluate("openSettings('room')")
    page.wait_for_selector(".voice-item")
    return page, errors


def asked(page, what):
    return [call[2:] for call in page.evaluate("window.calls") if call[:2] == ["prefs", "room"] and call[2:3] == [what]]


def test_play_sends_what_the_page_shows_and_the_takes_can_be_compared(browser):
    made = [take(1, "local", tts="natural", kokoro_voice="own_mix", voice_room={"local": {"first": "bm_george", "second": "af_heart", "share": 70}})]
    page, errors = room_page(browser)
    page.click('[data-voice="local"]')
    page.select_option("#tts", "natural")
    page.select_option("#kokoro-voice", "own_mix")
    page.evaluate("""() => { const share = document.querySelector('[data-knob="share"]'); share.value = 70;
        share.dispatchEvent(new Event('input', { bubbles: true })); share.dispatchEvent(new Event('change', { bubbles: true })); }""")
    assert page.inner_text('[data-shows="share"]') == "70 / 30"
    page.evaluate("made => { sampleAnswers['prefs.room'] = { takes: made, played: 1 }; }", made)
    page.fill("#booth-text", "Hello.")
    page.click("#booth-play")
    page.wait_for_selector(".take")
    (_, place, sent), = asked(page, "play")
    assert place == "local" and sent["text"] == "Hello."
    assert sent["draft"]["kokoro_voice"] == "own_mix" and sent["draft"]["voice_room"]["local"]["share"] == 70
    assert page.inner_text(".take-words b") == "Kokoro, George + Heart 70 / 30" and "0.4 s" in page.inner_text(".take-words small")
    page.click(".take-play")
    page.wait_for_function("window.calls.some((call) => call[1] === 'room' && call[2] === 'again')")
    assert asked(page, "again") == [["again", "", 1]]
    send(page, {"type": "take", "number": 1, "secs": 2.0})
    assert page.locator(".take.playing").count() == 1
    page.wait_for_function("window.calls.some((call) => call[0] === 'save_settings')")
    saved = {key: value for call in page.evaluate("window.calls") if call[0] == "save_settings" for key, value in call[1].items()}
    assert saved["kokoro_voice"] == "own_mix" and saved["voice_room"]["local"]["share"] == 70
    assert errors == []


def test_a_key_is_pasted_checked_and_never_stays_on_the_page(browser):
    page, errors = room_page(browser)
    page.click('[data-voice="polly"]')
    assert page.is_disabled("#booth-play") and page.is_disabled("#voice-first")
    page.evaluate("sampleAnswers['prefs.room'] = { error: 'Amazon Polly doesn\\'t accept that key.' }")
    page.fill('[aria-label="Access key ID"]', "AKIA1")
    page.fill('[aria-label="Secret access key"]', "secret")
    page.press('[aria-label="Secret access key"]', "Enter")
    page.wait_for_function("document.getElementById('service-note').textContent.includes('accept')")
    assert asked(page, "key") == [["key", "polly", {"key": "AKIA1:secret", "region": "eu-central-1"}]]
    page.evaluate("showSettingsTab('basics')")
    assert page.input_value('[aria-label="Secret access key"]') == "" and page.input_value('[aria-label="Region"]') == "eu-central-1"
    assert errors == []


def test_speak_with_this_voice_puts_it_first(browser):
    page, errors = room_page(browser, ready=["elevenlabs"], answers={})
    page.click('[data-voice="elevenlabs"]')
    page.click("#voice-first")
    page.wait_for_function("window.calls.some((call) => call[0] === 'save_settings')")
    assert [call for call in page.evaluate("window.calls") if call[0] == "save_settings"][-1][1]["voice_order"] == ["elevenlabs", "edge", "local"]
    assert page.is_disabled("#voice-first") and page.inner_text('[data-voice="elevenlabs"] small') == "Speaks first"
    page.click('[data-voice="local"]')
    page.click("#voice-first")
    assert page.evaluate("voiceOrder") == ["local"], "nothing comes after the voice on this PC"
    assert errors == []


def test_the_voices_are_a_list_for_the_keyboard(browser):
    page, errors = room_page(browser)
    page.focus('[data-voice="edge"]')
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.dataset.voice") == "local" and page.is_visible("#tts") and not page.is_visible("#edge-rate")
    assert errors == []


@pytest.mark.parametrize("width", [1024, 1440, 1920])
def test_nothing_sticks_out_of_the_room(browser, width):
    page, errors = room_page(browser, ready=["elevenlabs", "azure"], width=width)
    for place in ("edge", "local", "elevenlabs", "azure", "polly", "cartesia", "openai"):
        page.evaluate(f"voiceRoom.select('{place}')")
        wide = page.evaluate("""() => [...document.querySelectorAll('#voices *, #booth *')].filter((node) => node.checkVisibility() &&
            node.getBoundingClientRect().right > document.getElementById('voices').getBoundingClientRect().right + 1).map((node) => node.className)""")
        assert wide == [], place
    assert errors == []


def test_the_guide_plays_a_voice_as_soon_as_it_is_clicked(browser):
    page, errors = open_page(browser, reduced=True)
    page.evaluate("openGuide()")
    while not page.locator("text=Click one to hear it.").count():
        page.click("#first-start-next", timeout=3000)
    page.evaluate("sampleAnswers['prefs.room'] = { error: 'Wait until Jarvis is ready, then press Play again.' }")
    page.click('button:has-text("Ryan")')
    page.wait_for_selector("text=Wait until Jarvis is ready")
    calls = [call for call in page.evaluate("window.calls") if call[:2] in (["prefs", "set_voice"], ["prefs", "room"])]
    assert calls == [["prefs", "set_voice", "en-GB-RyanNeural"], ["prefs", "room", "play", "edge", {"draft": {}, "text": ""}]]
    assert errors == []

"""Calls through WhatsApp and Viber, with pretend apps: the right person or nobody is called, the
paid button is never pressed, and the other side hears Jarvis or the call ends. Nothing here opens
the real apps or uses sound."""
import asyncio
import json
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import TranscriptionFrame
from pipecat.processors.frame_processor import FrameProcessor

from brain.calls import SAYINGS, CallSession, guard, make_plan, plan_preview
from core.actions import action_key
from plugins.calls import apps
from tests.test_call_audio import StandInTTS
from tests.test_calls import USER, ScriptedClaude, calls, pretend_line, text, tool  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_natural_talk import FakeApp, ducker
from voice import app_audio, call_pipeline
from voice.ducking import QUIET

NUMBER = "+40 21 555 0124"
ONLY_DIGITS = "40215550124"
PAGE, CALL = 1, 2


# The apps' windows


class Pretend:
    """One button or text; pressing it runs a function and is remembered."""

    def __init__(self, desk, kind, name="", *, place=(0, 0, 10, 10), made_as="", enabled=True, then=None):
        self.desk, self.kind, self.name, self.place = desk, kind, name, place
        self.made_as, self.enabled, self.then = made_as, enabled, then

    def press(self):
        self.desk.pressed.append(self.name or self.made_as)
        if self.then:
            self.then()
        return True


class PretendDesk:
    def __init__(self):
        self.windows = {PAGE: []}
        self.ids = {}
        self.pressed = []

    def add(self, window, kind, name="", **more):
        self.windows.setdefault(window, []).append(Pretend(self, kind, name, **more))

    def controls(self, window, *kinds, page=False):
        return [c for c in self.windows.get(window, []) if c.kind in kinds]

    def with_id(self, window, name):
        return self.ids.get((window, name))


@pytest.fixture(autouse=True)
def both_apps_are_there(monkeypatch):
    """Whatever this PC has: on GitHub's Linux there is no WhatsApp and no cable for the voice."""
    monkeypatch.setattr(apps, "installed", lambda app: True)
    monkeypatch.setattr(apps, "cable_microphone", lambda: True)


@pytest.fixture
def desk(monkeypatch):
    desk = PretendDesk()
    monkeypatch.setattr(apps, "windows_of", lambda process_id: list(desk.windows))
    monkeypatch.setattr(apps, "window_in_front", lambda: 0)
    monkeypatch.setattr(apps.AppLine, "open", lambda self, address: desk.pressed.append(address))
    for name, secs in (("OPEN_SECS", 0.4), ("RING_SECS", 0.2), ("PANEL_SECS", 0.1),
                       ("HANG_UP_SECS", 0.1), ("LOOK_EVERY_SECS", 0.01)):
        monkeypatch.setattr(apps, name, secs)
    return desk


def line_on(kind, desk):
    line = kind()
    line.desk, line.process_id = desk, 1
    return line


def whatsapp(desk, shown: str, in_a_message: str = ""):
    """WhatsApp with one chat open, whose contact panel shows this number."""
    def ring():
        desk.windows[CALL] = []
        desk.ids[(CALL, apps.END_CALL_ID)] = Pretend(desk, apps.BUTTON, "End call", then=over)

    def over():
        desk.windows.pop(CALL)
        desk.ids.clear()

    def panel():
        desk.add(PAGE, apps.TEXT, shown, place=(900, 300, 100, 20))

    desk.add(PAGE, apps.BUTTON, "Ana", place=(400, 10, 300, 40), then=panel)
    desk.add(PAGE, apps.BUTTON, "Voice call", place=(800, 10, 40, 40), then=ring)
    if in_a_message:
        desk.add(PAGE, apps.TEXT, in_a_message, place=(500, 500, 100, 20))


def test_whatsapp_calls_the_person_whose_number_it_shows(desk):
    whatsapp(desk, shown="+40 21 555 0124")
    line = line_on(apps.WhatsAppLine, desk)
    line.call(NUMBER)
    assert desk.pressed == [f"whatsapp://send?phone={ONLY_DIGITS}", "Ana", "Voice call"]
    assert line.state() == "ringing"
    desk.ids[(CALL, "CallStatusText")] = Pretend(desk, apps.TEXT, "0:03")
    assert line.state() == "talking"
    assert line.hang_up() and line.state() == "ended"


@pytest.mark.parametrize("message", ["", "+40 21 555 0124"])
def test_whatsapp_never_calls_from_another_chat(desk, message):
    """Not even when that chat has a message with the right number in it."""
    whatsapp(desk, shown="+40 21 555 9999", in_a_message=message)
    with pytest.raises(apps.CallProblem) as problem:
        line_on(apps.WhatsAppLine, desk).call(NUMBER)
    assert not problem.value.started and "Voice call" not in desk.pressed


def test_a_call_that_cant_be_seen_may_be_ringing(desk):
    whatsapp(desk, shown=NUMBER)
    desk.windows[PAGE][1].then = None
    with pytest.raises(apps.CallProblem) as problem:
        line_on(apps.WhatsAppLine, desk).call(NUMBER)
    assert problem.value.started and "may be ringing" in str(problem.value)


def viber(desk, shown: str):
    """Viber with one chat open: the call button opens the menu with the free and the paid call."""
    def ring():
        for n in range(4):
            desk.add(PAGE, apps.BUTTON, place=(n * 50, 0, 40, 40), made_as="VideoButton_QMLTYPE_7",
                     enabled=n != 2)

    def menu():
        desk.add(PAGE, apps.MENU_ITEM, "Free Viber call", then=ring)
        desk.add(PAGE, apps.MENU_ITEM, f"{shown} (Viber Out)")

    desk.add(PAGE, apps.BUTTON, made_as="ViberOutCallButton_QMLTYPE_9")
    desk.add(PAGE, apps.BUTTON, made_as="ViberCallButton_QMLTYPE_8", then=menu)


def test_viber_presses_the_free_call_only(desk):
    viber(desk, shown="+40 21 555 0124")
    line = line_on(apps.ViberLine, desk)
    line.call(NUMBER)
    assert desk.pressed[-1] == "Free Viber call"
    assert not any("Out" in name for name in desk.pressed)
    assert line.state() == "ringing"
    line.in_call()[-2].enabled = True
    assert line.state() == "talking"


def test_viber_never_calls_from_another_chat(desk):
    viber(desk, shown="+40 21 555 9999")
    with pytest.raises(apps.CallProblem, match="right person"):
        line_on(apps.ViberLine, desk).call(NUMBER)
    assert "Free Viber call" not in desk.pressed and not any("Out" in name for name in desk.pressed)


def test_viber_without_a_free_call_presses_nothing(desk):
    desk.add(PAGE, apps.BUTTON, made_as="ViberOutCallButton_QMLTYPE_9")
    with pytest.raises(apps.CallProblem):
        line_on(apps.ViberLine, desk).call(NUMBER)
    assert desk.pressed == [f"viber://chat?number=%2B{ONLY_DIGITS}"]


def test_same_number_matches_local_trunk_and_rejects_wrong():
    assert apps.same_number("069 650 225 (Viber Out)", "+37369650225")
    assert apps.same_number("0721 123 456", "+40721123456")
    assert apps.same_number("+373 69 650 225", "37369650225")
    assert not apps.same_number("069 650 229", "+37369650225")
    assert not apps.same_number("650225", "+37369650225")


def test_viber_matches_local_moldova_format_and_romanian_menu(desk):
    def ring():
        for n in range(4):
            desk.add(PAGE, apps.BUTTON, place=(n * 50, 0, 40, 40), made_as="VideoButton_QMLTYPE_7",
                     enabled=n != 2)

    def menu():
        desk.add(PAGE, apps.MENU_ITEM, "Apel gratuit", then=ring)
        desk.add(PAGE, apps.MENU_ITEM, "069 650 225 (Viber Out)")

    desk.add(PAGE, apps.BUTTON, made_as="ViberCallButton_QMLTYPE_8", then=menu)
    line = line_on(apps.ViberLine, desk)
    line.call("+37369650225")
    assert desk.pressed[-1] == "Apel gratuit"
    assert line.state() == "ringing"


# The plan


def app_plan(**changes):
    args = {"to": {"name": "Ana", "number": NUMBER}, "via": "whatsapp", "objective": "Ask about dinner at 8"}
    return make_plan(args | changes, user=USER, max_minutes=10, may_commit_allowed=True)


def test_the_yes_card_says_which_app():
    assert "WhatsApp" in plan_preview(app_plan()) and "free" in plan_preview(app_plan())
    assert "Viber" in plan_preview(app_plan(via="viber"))


async def test_without_a_phone_provider_the_free_apps_are_offered(calls):  # noqa: F811
    calls.saved["provider"] = "off"
    args = {"to": {"name": "Ana", "number": NUMBER}, "objective": "Ask about dinner"}
    refused = await calls.plan_tool(args)
    assert refused.is_error and "WhatsApp" in refused.content
    assert not (await calls.plan_tool(args | {"via": "viber"})).is_error


async def test_a_number_called_before_is_found_by_name(calls):  # noqa: F811
    args = {"to": {"name": "Ana"}, "via": "whatsapp", "objective": "Ask about dinner"}
    asked = await calls.plan_tool(args)
    assert asked.is_error and "Ana's number" in asked.content
    calls.ctx.store.execute("INSERT INTO calls (id, plan, created, started, status) VALUES ('c1', ?, 1, 1, 'done')",
                            (json.dumps(app_plan()),))
    assert "+" + ONLY_DIGITS in (await calls.plan_tool(args)).content
    assert (await calls.plan_tool(args | {"to": {"name": "Anabel"}})).is_error


async def test_a_romanian_call_opens_and_defers_in_romanian():
    plan = app_plan(language="ro")
    session = CallSession(plan=plan, user=USER, client=ScriptedClaude())
    assert session.greet().startswith("Bună ziua, sunt Jarvis, un asistent AI")
    assert guard("Perfect, rezerv masa.", plan, USER) == (
        SAYINGS["ro"]["cant_commit"].format(user=USER), "commitment")
    assert guard("Do you accept walk-ins?", app_plan(), USER)[1] == ""


# The plugin and the app together


class PretendApp:
    """Stands in for AppLine. states: what the window shows, one per look (the last one stays)."""

    app = "WhatsApp"

    def __init__(self, states=("ringing", "talking"), hears=True, problem=None):
        self.states, self.hears, self.problem = list(states), hears, problem
        self.process_id = 77
        self.done = []

    async def do(self, work, *args):
        return work(*args)

    def prepare(self):
        self.done.append("prepare")

    def call(self, number):
        self.done.append(number)
        if self.problem:
            raise self.problem

    def state(self):
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def give_voice(self):
        return True

    def hears_jarvis(self):
        return self.hears

    def hang_up(self):
        self.done.append("hang up")
        return True

    def close(self):
        self.done.append("close")


async def test_calls_are_ready_with_an_app_and_without_a_phone_provider(calls, monkeypatch):  # noqa: F811
    calls.saved["provider"] = "off"
    monkeypatch.setattr(apps, "installed", lambda app: False)
    assert "phone provider" in calls.not_ready()
    monkeypatch.setattr(apps, "installed", lambda app: app == "viber")
    assert calls.not_ready() is None


@pytest.fixture
def in_app(calls, monkeypatch):  # noqa: F811
    """The calls plugin without a phone provider, and a way to choose what the app does."""
    calls.saved["provider"] = "off"
    waits = type(calls).run_in_app.__globals__  # the plugin manager loads it under its own name
    monkeypatch.setitem(waits, "WATCH_EVERY_SECS", 0.01)
    monkeypatch.setitem(waits, "VOICE_WAIT_SECS", 0.05)

    def use(line):
        monkeypatch.setitem(apps.LINES, "whatsapp", lambda: line)
        return line

    return use


def waits_for_the_app(manager):
    """Stands in for the pipeline: the call lasts until the app says it is gone."""
    async def start(event):
        event["accepted"] = True
        call, session = event["call"], event["session"]

        async def follow():
            event["ready"].set()
            waiting = asyncio.create_task(call["answered"].wait())
            gone = asyncio.create_task(call["gone"].wait())
            await asyncio.wait({waiting, gone}, return_when=asyncio.FIRST_COMPLETED)
            if waiting.done():
                await event["events"]("status", {"status": "talking"})
                await gone
            waiting.cancel()
            session.ended = session.ended or ("line dropped" if waiting.done() else "no answer")
            event["done"].set_result(session)

        event["follow"] = asyncio.create_task(follow())
        manager.keep = event  # the task needs somebody to hold it

    return manager.bus.subscribe("call_start", start)


async def planned_in_app(calls) -> str:  # noqa: F811
    made = await calls.plan_tool({"to": {"name": "Ana", "number": NUMBER}, "via": "whatsapp",
                                  "objective": "Ask about dinner at 8"})
    assert not made.is_error, made.content
    return made.content.split()[1]


async def until_over(calls):  # noqa: F811
    until = time.monotonic() + 5  # by the clock: on Python 3.12 a wait of 10 ms can end at once
    while time.monotonic() < until:
        await asyncio.sleep(0.01)
        if calls.session is None and calls.line is None:
            return
    raise AssertionError("The call never ended")


def saved_call(calls, plan_id):  # noqa: F811
    return calls.ctx.store.execute("SELECT status, summary, provider_call_id, started, cost FROM calls WHERE id=?",
                                   (plan_id,)).fetchone()


async def test_a_whatsapp_call_end_to_end(calls, jarvis, in_app):  # noqa: F811
    line = in_app(PretendApp())
    calls.client = ScriptedClaude([text("Is dinner at 8 fine?")],
                                  [text("Lovely, thank you, bye."), tool("end", reason="she agreed")],
                                  [text("Ana says 8 is fine.")])
    stop = pretend_line(jarvis.manager, ["Hello?", "Hi Jarvis.", "Eight is fine."])
    plan_id = await planned_in_app(calls)
    result = await calls.place_tool({"plan_id": plan_id})
    assert "on WhatsApp" in result.content and result.receipt["verified"]
    await until_over(calls)
    stop()
    assert line.done == ["prepare", "+" + ONLY_DIGITS, "hang up", "close"]
    assert not calls.dialled  # Telnyx was never asked
    status, _summary, call_id, started, cost = saved_call(calls, plan_id)
    assert call_id == f"whatsapp:{plan_id}" and started and cost == 0 and status == "partial"
    assert (await calls.place_tool({"plan_id": plan_id})).is_error


async def test_nobody_picks_up_in_the_app(calls, jarvis, in_app):  # noqa: F811
    line = in_app(PretendApp(states=("ringing", "ringing", "ended")))
    stop = waits_for_the_app(jarvis.manager)
    plan_id = await planned_in_app(calls)
    await calls.place_tool({"plan_id": plan_id})
    await until_over(calls)
    stop()
    assert saved_call(calls, plan_id)[:2] == ("failed", "Nobody answered.")
    assert line.done[-1] == "close"


async def test_a_call_that_cant_hear_jarvis_ends_and_says_why(calls, jarvis, in_app):  # noqa: F811
    line = in_app(PretendApp(hears=False))
    stop = waits_for_the_app(jarvis.manager)
    plan_id = await planned_in_app(calls)
    await calls.place_tool({"plan_id": plan_id})
    await until_over(calls)
    stop()
    assert "CABLE Output" in saved_call(calls, plan_id)[1] and "hang up" in line.done


async def test_the_wrong_chat_is_no_call_and_may_be_tried_again(calls, jarvis, in_app):  # noqa: F811
    line = in_app(PretendApp(problem=apps.CallProblem("Not the right person's chat.")))
    stop = waits_for_the_app(jarvis.manager)
    plan_id = await planned_in_app(calls)
    result = await calls.place_tool({"plan_id": plan_id})
    await until_over(calls)
    stop()
    assert result.is_error and not result.transient and "right person" in result.content
    status, _summary, call_id, started, _cost = saved_call(calls, plan_id)
    assert (status, call_id, started) == ("failed", None, None) and line.done[-1] == "close"


async def test_a_call_that_may_be_ringing_is_never_repeated(calls, jarvis, in_app):  # noqa: F811
    line = in_app(PretendApp(problem=apps.CallProblem("It may be ringing.", started=True)))
    stop = waits_for_the_app(jarvis.manager)
    plan_id = await planned_in_app(calls)
    actions, args = jarvis.manager.actions, {"plan_id": plan_id}
    key = action_key("voice", "req-7", "calls__place", args)
    for _ in range(2):
        await actions.run_once(key, "calls__place", args, lambda: calls.place_tool(args), calls.check_placed)
        await until_over(calls)
    stop()
    assert line.done.count("+" + ONLY_DIGITS) == 1
    assert saved_call(calls, plan_id)[0] == "uncertain"


async def test_too_late_means_the_button_is_not_pressed(calls, jarvis, in_app, monkeypatch):  # noqa: F811
    line = in_app(PretendApp())
    line.do = slow_steps(line)
    monkeypatch.setitem(type(calls).run_in_app.__globals__, "APP_DIAL_WAIT_SECS", 0.02)
    stop = waits_for_the_app(jarvis.manager)
    result = await calls.place_tool({"plan_id": await planned_in_app(calls)})
    await until_over(calls)
    stop()
    assert result.is_error and "+" + ONLY_DIGITS not in line.done


def slow_steps(line):
    async def do(work, *args):
        await asyncio.sleep(0.1)
        return work(*args)

    return do


async def test_no_voice_no_call(calls, jarvis, in_app):  # noqa: F811
    """The pipeline broke while it started: the app's button must not be pressed."""
    line = in_app(PretendApp())

    async def breaks(event):
        event["accepted"], event["problem"] = True, "The cable is missing."
        event["done"].set_result(event["session"])
        event["ready"].set()

    stop = jarvis.manager.bus.subscribe("call_start", breaks)
    result = await calls.place_tool({"plan_id": await planned_in_app(calls)})
    await until_over(calls)
    stop()
    assert result.content == "The cable is missing." and "+" + ONLY_DIGITS not in line.done


async def test_an_app_call_cant_go_to_the_mobile(calls):  # noqa: F811
    calls.saved["your_mobile"] = "+40 700 000 000"
    calls.session, calls.line = SimpleNamespace(handover=False), PretendApp()
    assert (await calls.transfer_tool({})).is_error and not calls.session.handover
    calls.session = calls.line = None


# The pipeline and the sound


class Hears(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


async def app_call(monkeypatch, during):
    """run_call with stand-in ends; during(call, hears) plays the app."""
    monkeypatch.setattr(call_pipeline, "GREET_AFTER_SECS", 0.1)
    monkeypatch.setattr(call_pipeline, "CHECK_EVERY_SECS", 0.05)
    hears, tts = Hears(), StandInTTS()
    monkeypatch.setattr(call_pipeline, "app_ends", lambda call: (hears, Hears(), None))
    session = CallSession(plan=app_plan(), user=USER, client=ScriptedClaude([text("Is 8 fine?")]))
    call = {"app": "whatsapp", "process_id": 1, "answered": asyncio.Event(), "gone": asyncio.Event()}
    ready = asyncio.Event()

    async def ignore(kind, data):
        pass

    running = asyncio.create_task(call_pipeline.run_call(call, session, ignore, stt=Hears(), tts=tts, ready=ready))
    await ready.wait()
    await asyncio.sleep(0.3)
    await during(call, hears)
    call["gone"].set()
    return await asyncio.wait_for(running, 20), tts


async def test_jarvis_speaks_first_when_they_pick_up_in_silence(monkeypatch):
    async def during(call, hears):
        call["answered"].set()
        await asyncio.sleep(0.6)

    session, tts = await app_call(monkeypatch, during)
    assert len(tts.said) == 1 and "an AI assistant calling on behalf of Victor" in tts.said[0]
    assert session.ended == "line dropped"


async def test_words_count_as_an_answer(monkeypatch):
    async def during(call, hears):
        await hears.push_frame(TranscriptionFrame("Hello?", "them", str(time.time())))
        await asyncio.sleep(0.4)

    _session, tts = await app_call(monkeypatch, during)
    assert len(tts.said) == 1 and "an AI assistant" in tts.said[0]


async def test_nobody_hears_jarvis_while_it_rings(monkeypatch):
    async def during(call, hears):
        await asyncio.sleep(0.4)

    session, tts = await app_call(monkeypatch, during)
    assert tts.said == [] and session.ended == "no answer"


def test_the_app_gets_its_own_microphone_back_after_a_crash(tmp_path, monkeypatch):
    file = tmp_path / "call_microphone.json"
    file.write_text(json.dumps({"C:/WhatsApp.exe": ["old mic", "", ""], "C:/Viber.exe": ["", "", ""]}), encoding="utf-8")
    running = [SimpleNamespace(pid=5, info={"exe": "C:/WhatsApp.exe"})]
    monkeypatch.setattr(app_audio.psutil, "process_iter", lambda fields: running)
    given = []
    monkeypatch.setattr(app_audio, "set_microphone", lambda *args: given.append(args))
    app_audio.put_back_leftover(file)
    assert [(process, device) for process, _role, device in given] == [(5, "old mic"), (5, ""), (5, "")]
    assert list(json.loads(file.read_text(encoding="utf-8"))) == ["C:/Viber.exe"]  # closed: next time


def test_the_call_app_stays_loud(tmp_path):
    """Jarvis listens to that app's sound, so it is not turned down like the music."""
    music, whatsapp_sound = FakeApp("music", 0.8), FakeApp("whatsapp", 0.8)
    music.ProcessId, whatsapp_sound.ProcessId = 5, 6
    duck = ducker(tmp_path, music, whatsapp_sound)
    duck.leave_alone = 6
    duck.turn_down()
    assert music.volume == pytest.approx(0.8 * QUIET) and whatsapp_sound.volume == 0.8

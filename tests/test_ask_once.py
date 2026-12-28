"""Reliability plan, phase 2: ask once, and only when the action can work. Small things that are
easy to take back run at once; the target is looked up before the question, never after the yes."""
import sys
import time
from types import SimpleNamespace

import pytest

from brain.confirm import SMALL_AT_THE_PC, SMALL_THINGS, ConfirmGate, PendingAction, is_yes
from brain.tool_bridge import make_handler
from core.plugin import ToolResult
from tests.test_brain import FakeParams
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401
from tests.test_hear_only_you import hearing, words  # noqa: F401
from tests.test_plugins_more import google, sign_in_with  # noqa: F401

NOTEPAD, WORD, FILM = (1, "list.txt - Notepad", "notepad"), (2, "Essay - Word", "winword"), (3, "Holiday film", "vlc")


@pytest.fixture
def windows(jarvis, monkeypatch):  # noqa: F811
    """Three open windows that close when they are asked to."""
    module = sys.modules[type(jarvis.manager.plugins["system"].plugin).__module__]
    desk = SimpleNamespace(open=[NOTEPAD, WORD, FILM])
    monkeypatch.setattr(module, "open_windows", lambda: list(desk.open))
    monkeypatch.setattr(module, "ask_to_close",
                        lambda handle: desk.open.__setitem__(slice(None), [w for w in desk.open if w[0] != handle]))
    jarvis.manager.plugins["system"].plugin.apps = {"notepad": ("Notepad", "x"), "spotify": ("Spotify", "y")}
    return desk


def from_the(jarvis, channel, request="r1"):  # noqa: F811
    jarvis.manager.current_request = {"request_id": request, "channel": channel}
    jarvis.gate.request_id = request


async def ask_tool(jarvis, name, args):  # noqa: F811
    """What Claude gets back for this call, and what the user was asked."""
    said, params = [], FakeParams(args)
    await make_handler(name, jarvis.manager.tools()[name][1], jarvis.manager, jarvis.gate, said.append)(params)
    return params.results[0][0], said


# Small things


def test_the_list_of_small_things_is_short_and_holds_nothing_other_people_see(jarvis):  # noqa: F811
    """A new name here needs a reason: it is easy to take back, and nobody else sees it."""
    assert SMALL_THINGS == {"system__set_volume", "system__set_mute", "system__apply_volume", "system__apply_mute",
                            "lights__switch", "money__log", "notion__save"}
    assert SMALL_AT_THE_PC == {"system__close_app", "system__close_intent", "windows__close_front",
                               "windows__close_intent", "system__lock_pc", "system__lock"}
    tools = jarvis.manager.tools()
    intents = {f"{info.name}__{intent.handler.__name__}": intent.risk for info in jarvis.manager.plugins.values()
               for intent in info.intents}
    for name in SMALL_THINGS | SMALL_AT_THE_PC:
        risk = tools[name][1].risk if name in tools else intents[name]
        assert risk == "confirm", f"{name}: background jobs and protocols must still ask"


async def test_closing_one_app_needs_no_question(jarvis, windows):  # noqa: F811
    assert await say(jarvis, "Close Notepad") == "Closed Notepad."
    assert windows.open == [WORD, FILM] and jarvis.gate.pending is None
    answer, said = await ask_tool(jarvis, "system__close_app", {"name": "Word"})
    assert answer == "Closed Word." and said == [] and windows.open == [FILM]


@pytest.mark.parametrize("sentence", ["Close everything", "Close all windows", "Close all the apps"])
async def test_closing_everything_still_asks(jarvis, windows, sentence):  # noqa: F811
    reply = await jarvis.router.answer(sentence)
    assert reply.needs_confirmation and len(windows.open) == 3
    _, said = await ask_tool(jarvis, "system__close_app", {"name": "everything"})
    assert said == [] or said[0].startswith("Close everything?")


async def test_what_is_not_open_is_said_and_never_asked(jarvis, windows):  # noqa: F811
    assert await say(jarvis, "Close Spotify") == "Spotify isn't open."
    assert await jarvis.router.answer("Close the thing from yesterday") is None, "Claude sees the windows' names"
    answer, said = await ask_tool(jarvis, "system__close_app", {"name": "Zebra"})
    assert answer == "Error: I don't see Zebra open." and said == [] and jarvis.gate.pending is None


async def test_locking_the_pc_needs_no_question(jarvis, monkeypatch):  # noqa: F811
    locked = []
    monkeypatch.setattr(sys.modules[type(jarvis.manager.plugins["system"].plugin).__module__], "lock_pc",
                        lambda: locked.append(1))
    assert await say(jarvis, "Lock the computer") == "Locked."
    assert (await ask_tool(jarvis, "system__lock_pc", {}))[1] == [] and locked == [1, 1]


async def test_the_phone_is_still_asked(jarvis, windows):  # noqa: F811
    from_the(jarvis, "phone")
    assert (await jarvis.router.answer("Close Notepad")).needs_confirmation
    from_the(jarvis, "telegram", "r2")
    _, said = await ask_tool(jarvis, "system__lock_pc", {})
    assert said == [] and jarvis.gate.voice_waiting.tool == "system__close_intent", "nor does it drop another question"
    assert len(windows.open) == 3


async def test_the_switch_brings_the_question_back(jarvis, windows):  # noqa: F811
    jarvis.manager.app_settings.set("confirm_simple", True)
    assert await say(jarvis, "Close Spotify") == "Spotify isn't open.", "still nothing to ask about"
    assert jarvis.router.route("Close Notepad") == "asks"
    assert await say(jarvis, "Close Notepad") == "Close Notepad? Say yes or no."
    assert await confirm(jarvis) == "Closed Notepad."
    jarvis.manager.app_settings.set("confirm_simple", False)
    assert jarvis.router.route("Close Word") == "instant"


@pytest.mark.parametrize("sentence", ["Close the music.", "Turn off the music", "Turn the music off", "Stop the song"])
async def test_the_music_is_paused_never_closed(jarvis, monkeypatch, sentence):  # noqa: F811
    done = []

    async def control(action):
        done.append(action)
        return "Paused."

    monkeypatch.setattr(jarvis.manager.plugins["media"].plugin, "control", control)
    assert await say(jarvis, sentence) == "Paused." and done == ["pause"]


# A yes in the words of the question


@pytest.mark.parametrize(("said", "question"), [
    ("Just close it.", "Close Notepad? Say yes or no."),
    ("Okay, just send it", "Send the email to Ana? Say yes or no."),
    ("Yes, send the email", "Send the email to Ana? Say yes or no."),
    ("I said delete it", "Delete your last note? Say yes or no."),
    ("Go ahead and close it now", "Close Notepad? Say yes or no."),
    ("Close them", "Close Obsidian and Notion? Say yes or no."),
    ("Just call her", "Call Ana on Viber? Say yes or no."),
    ("Send the email to Ana", "Send the email to Ana? Say yes or no."),
])
def test_the_words_of_the_question_are_a_yes(said, question):
    assert is_yes(said, question)
    assert not is_yes(said), "and nothing without a question"


@pytest.mark.parametrize(("said", "question"), [
    ("Send it tomorrow", "Send the email to Ana? Say yes or no."),
    ("Send it to Dana", "Send the email to Ana? Say yes or no."),
    ("Just close it", "Send the email to Ana? Say yes or no."),
    ("Send it?", "Send the email to Ana? Say yes or no."),
    ("Don't send it", "Send the email to Ana? Say yes or no."),
    ("Just don't send the email", "Send the email to Ana? Say yes or no."),
    ("Delete it but keep a copy", "Delete your last note? Say yes or no."),
    ("Cancel it", "Cancel the pasta timer? Say yes or no."),
    ("Just", "Close Notepad? Say yes or no."),
    ("Open it", "Close Notepad? Say yes or no."),
])
def test_other_words_are_no_yes(said, question):
    assert not is_yes(said, question)


@pytest.mark.parametrize(("pair", "counts"), [("Buds / Headphones (Buds)", True), ("Webcam / Speakers (Realtek)", False)])
def test_a_yes_while_jarvis_talks_counts_with_headphones(hearing, pair, counts):  # noqa: F811
    from voice.profiles import is_speaker_output

    hearing.headphones = not is_speaker_output(pair)
    hearing.approvals.add(PendingAction(prompt="Send it? Say yes or no.", run=None, from_tool=False))
    hearing.turn_opened_by, hearing.interrupted_speech = "voice", True
    said = words(hearing, "Yes.")
    assert bool(said.metadata.get("over_speech")) is not counts


# One question at a time


def waiting(tool, request, prompt="Send the email to Ana? Say yes or no."):
    return PendingAction(prompt=prompt, run=None, from_tool=True, tool=tool, request_id=request)


def test_a_new_request_replaces_the_old_question_and_says_so():
    gate = ConfirmGate()
    gate.request_id = "one"
    gate.ask(waiting("google__gmail_send", "one"))
    assert gate.make_room("calls__place") == "" and gate.pending, "two actions of the same request: the first stays"
    gate.request_id = "two"
    assert gate.make_room("calls__place") == "I left this undone: Send the email to Ana. "
    assert gate.pending is None


def test_the_same_action_with_other_words_just_replaces_it():
    gate = ConfirmGate()
    gate.ask(waiting("google__gmail_send", "one"))
    gate.request_id = "two"
    assert gate.make_room("google__gmail_send") == "" and gate.pending is None


async def test_the_dropped_question_is_never_run_by_the_next_yes(jarvis):  # noqa: F811
    ran = []

    async def send():
        ran.append("email")

    from_the(jarvis, "", "one")
    jarvis.gate.ask(PendingAction(prompt="Send the email to Ana? Say yes or no.", run=send, from_tool=True,
                                  tool="google__gmail_send", request_id="one"))
    from_the(jarvis, "", "two")
    jarvis.manager.plugins["notes"].plugin.add("buy milk")
    reply = await jarvis.router.answer("Delete my last note")
    assert reply.text == "I left this undone: Send the email to Ana. Delete your last note? Say yes or no."
    assert jarvis.gate.pending.prompt == "Delete your last note? Say yes or no."
    assert await confirm(jarvis) == "Deleted: buy milk." and ran == []


# Checked before the question


@pytest.mark.parametrize(("tool", "args", "why"), [
    ("timers__cancel", {"id": 99}, "No timer or reminder has that id."),
    ("goals__delete", {"id": 99}, "There is no such goal."),
    ("habits__delete", {"id": 99}, "There is no such habit."),
    ("projects__delete", {"name": "Zebra"}, "No project has that name."),
    ("projects__delete_item", {"id": 99}, "Nothing has that id."),
    ("memory__forget", {"id": 99}, "No fact has that id."),
    ("memory__update", {"id": 99, "fact": "I like tea"}, "No fact has that id."),
    ("mistakes__forget_lesson", {"id": 99}, "There is no such lesson."),
    ("windows__delete_layout", {"name": "zebra"}, "There is no layout with that name."),
    ("routines__unschedule", {"id": 99}, "No schedule has that number."),
    ("protocols__run", {"name": "zebra"}, "No protocol is called 'zebra'. Saved: none."),
    ("protocols__delete", {"name": "zebra"}, "No protocol is called 'zebra'. Saved: none."),
    ("protocols__schedule", {"name": "zebra", "time": "08:00"}, "No protocol is called 'zebra'. Saved: none."),
    ("protocols__save_draft", {}, "There is no draft: make one with protocols__draft first."),
    ("protocols__add_template", {"template": "zebra"}, "There is no such template."),
    ("devices__run", {"device": "zebra", "action": "info"}, "No connected device named 'zebra'."),
    ("calls__place", {"plan_id": "zebra"}, "There's no such call plan."),
    ("system__remember_name", {"name": "helper", "target": "?!"}, "'?!' is no installed app or web address."),
    ("lights__switch", {"name": "fan", "on": True}, ""),
    ("todo__delete", {"id": "1"}, ""),
])
async def test_an_action_that_cannot_work_is_never_asked_about(jarvis, monkeypatch, tool, args, why):  # noqa: F811
    monkeypatch.setattr("plugins.calls.apps.installed", lambda app: True)  # whatever this PC has
    answer, said = await ask_tool(jarvis, tool, args)
    assert answer.startswith(f"Error: {why}") and len(answer) > 20
    assert said == [] and jarvis.gate.pending is None


async def test_a_check_that_breaks_never_stops_the_question(jarvis):  # noqa: F811
    tool = jarvis.manager.tools()["goals__delete"][1]
    tool.check_first = lambda args: 1 / 0
    _, said = await ask_tool(jarvis, "goals__delete", {"id": 1})
    assert len(said) == 1


async def test_nothing_to_delete_is_said_without_a_question(jarvis):  # noqa: F811
    assert await say(jarvis, "Delete all my notes") == "You have no notes."
    assert await say(jarvis, "Cancel the timer") == "You have no running timers."
    assert await say(jarvis, "Cancel all my reminders") == "You have no reminders."


async def test_an_email_without_a_sign_in_opens_the_sign_in_and_asks_nothing(google, jarvis, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr(google, "start_sign_in", lambda: opened.append(1) or "sign_in_pending")
    monkeypatch.setattr(google, "credentials", lambda: None)
    answer, said = await ask_tool(jarvis, "google__gmail_send", {"to": "ana@example.com", "subject": "Hi", "body": "x"})
    assert answer.startswith("Error: ") and opened == [1] and said == []
    sign_in_with(google, monkeypatch, object())
    _, said = await ask_tool(jarvis, "google__gmail_send", {"to": "ana@example.com", "subject": "Hi", "body": "x"})
    assert len(said) == 1


async def test_a_background_job_and_a_protocol_do_not_ask_either(jarvis):  # noqa: F811
    from plugins.protocols.runner import CantDo, Run

    tool = jarvis.manager.tools()["goals__delete"][1]
    asked = []
    run = SimpleNamespace(values={}, test=False, name="tidy", ctx=SimpleNamespace(agent_tools=lambda: {"goals__delete": tool}),
                          target_of=Run.target_of, yes_or_stop=lambda *a: asked.append(a))
    with pytest.raises(CantDo, match="There is no such goal"):
        await Run.tool(run, {"tool": "goals__delete", "args": {"id": 99}}, "1")
    assert asked == []

    from contextlib import nullcontext

    from plugins.tasks.plugin import Worker

    worker = SimpleNamespace(as_this_job=nullcontext, approval=lambda *a: asked.append(a))
    result = await Worker.run_after_yes(worker, {"id": "1"}, tool, {"id": 99})
    assert result == ToolResult("There is no such goal.", is_error=True) and asked == []


# Exactly what the user named


async def test_cancel_the_timer_leaves_the_reminders_alone(jarvis):  # noqa: F811
    timers = jarvis.manager.plugins["timers"].plugin
    timers.start_timer(600, "pasta")
    timers.add(time.time() + 900, "reminder", "call Ana", "Reminder: call Ana.")
    assert await say(jarvis, "Cancel the timer") == "Cancel the pasta timer? Say yes or no."
    assert await confirm(jarvis) == "Cancelled the pasta timer."
    assert [row[2] for row in timers.alarms()] == ["reminder"]
    assert await say(jarvis, "Cancel my reminders") == "Cancel the reminder to call Ana? Say yes or no."
    jarvis.gate.take(state="no")
    timers.start_timer(60)
    timers.start_timer(120)
    assert await say(jarvis, "Cancel all my timers and reminders") == (
        "Cancel your 2 timers and 1 reminder? Say yes or no.")


async def test_turn_off_my_alarm_means_the_one_that_is_set(jarvis):  # noqa: F811
    """ "Alarm off." was said while the alarm would still ring in the morning."""
    timers = jarvis.manager.plugins["timers"].plugin
    assert await jarvis.router.answer("Turn off my alarm") is None, "Claude knows the wake-up alarm"
    timers.add(time.time() + 3600, "alarm", "07:00 alarm", "It's 07:00.")
    for sentence in ("Turn off my alarm", "Cancel my alarm", "Turn the alarm off"):
        assert await say(jarvis, sentence) == "Cancel the 07:00 alarm? Say yes or no."
        jarvis.gate.take(state="no")
    timers.last_fired = (time.time() - 5, "alarm", "06:00 alarm", "It's 06:00.")
    assert await say(jarvis, "Turn off my alarm") == "Alarm off.", "the one that just rang"
    assert len(timers.alarms()) == 1


# Calls


@pytest.fixture
def plan(jarvis, monkeypatch):  # noqa: F811
    from plugins.calls import apps

    here = {"whatsapp": True, "viber": True, "cable": True}
    monkeypatch.setattr(apps, "installed", lambda app: here[app])
    monkeypatch.setattr(apps, "cable_microphone", lambda: here["cable"])

    async def make(name="Ana", number="+40 21 555 0124", **more):
        result = await jarvis.manager.run_tool("calls__plan", {
            "to": {"name": name, "number": number} if number else {"name": name}, "objective": "say hello"} | more)
        return result.content.split()[1] if not result.is_error else result.content

    return SimpleNamespace(here=here, make=make, store=jarvis.manager.plugins["calls"].plugin.ctx.store)


async def test_a_call_is_one_question_with_the_name_and_the_way(jarvis, plan):  # noqa: F811
    planned = await plan.make(via="viber")
    _, said = await ask_tool(jarvis, "calls__place", {"plan_id": planned})
    assert said == ["Call Ana on Viber? Say yes or no."]


async def test_the_way_is_the_one_used_last_time(jarvis, plan):  # noqa: F811
    assert "Ask the user which" in await plan.make()
    first = await plan.make(via="viber")
    plan.store.execute("UPDATE calls SET status = 'done', started = 5 WHERE id = ?", (first,))
    again = await plan.make(number="")
    _, said = await ask_tool(jarvis, "calls__place", {"plan_id": again})
    assert said == ["Call Ana on Viber? Say yes or no."]
    plan.here["viber"] = False
    only = await plan.make(name="Dana")
    jarvis.gate.take(state="no")
    assert (await ask_tool(jarvis, "calls__place", {"plan_id": only}))[1] == ["Call Dana on WhatsApp? Say yes or no."]


async def test_no_question_for_a_call_that_cannot_be_heard(jarvis, plan):  # noqa: F811
    planned = await plan.make(via="viber")
    plan.here["cable"] = None
    answer, said = await ask_tool(jarvis, "calls__place", {"plan_id": planned})
    assert "VB-CABLE" in answer and said == []
    plan.here.update(cable=True, viber=False)
    answer, said = await ask_tool(jarvis, "calls__place", {"plan_id": planned})
    assert answer == "Error: Viber isn't installed on this PC." and said == []

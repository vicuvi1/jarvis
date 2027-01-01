"""Protocols started by other phrases and by a time of day; routines merged into protocols."""
import asyncio
import json
import sys
from datetime import datetime

import pytest

from plugins.protocols import triggers
from plugins.protocols.hands import CantDo
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_protocols import pc, settle  # noqa: F401

MONDAY_7 = datetime(2026, 12, 14, 7, 30)
VOLUME = [{"do": "tool", "tool": "notes__add_note", "args": {"text": "20"}}]  # any quick safe step


def test_triggers_are_checked():
    clean = triggers.clean_triggers([
        {"kind": "voice", "phrases": ["Start my morning!", "morning"]},
        {"kind": "schedule", "at": "7:30", "days": "mon-fri"}], "morning")
    assert clean == [{"kind": "voice", "phrases": ["morning", "start my morning"]},
                     {"kind": "schedule", "at": "07:30", "days": [0, 1, 2, 3, 4],
                      "catch_up": "run_late:180"}]
    for bad in ({"kind": "voice", "phrases": ["go"]}, {"kind": "schedule", "at": "25:00"},
                {"kind": "schedule", "at": "07:00", "catch_up": "run_late:999"},
                {"kind": "schedule", "at": "07:00", "days": ["someday"]},
                {"kind": "event", "source": "lottery"},
                {"kind": "event", "source": "email", "match": {"password": "x"}},
                {"kind": "magic"}):
        with pytest.raises(CantDo):
            triggers.clean_triggers([bad], "x")


@pytest.mark.parametrize(("now", "catch_up", "what"), [
    (MONDAY_7, "run_late:60", "run"),
    (MONDAY_7.replace(hour=8), "run_late:60", "late"),
    (MONDAY_7.replace(hour=9), "run_late:60", "skip"),
    (MONDAY_7.replace(hour=8), "skip_and_tell", "skip"),
    (MONDAY_7.replace(hour=7, minute=0), "run_late:60", "wait"),
])
def test_when_a_schedule_is_due(now, catch_up, what):
    trigger = {"kind": "schedule", "at": "07:30", "days": [0], "catch_up": catch_up}
    assert triggers.due(trigger, "2026-12-07T07:30:00", now)[0] == what


async def test_other_phrases_start_it_and_a_quick_one_answers_at_once(pc):  # noqa: F811
    pc.plugin.save("morning", VOLUME,
                   extra={"triggers": [{"kind": "voice", "phrases": ["start my day"]}]})
    assert await say(pc.jarvis, "Start my day.") == "Morning: done."
    assert await say(pc.jarvis, "morning protocol") == "Morning: done."
    assert pc.did == ["notes__add_note 20"] * 2
    assert pc.jarvis.announced == []


async def test_a_schedule_runs_it_once_late_ones_say_so(pc, monkeypatch):  # noqa: F811
    pc.plugin.save("morning", VOLUME, extra={"triggers": [
        {"kind": "schedule", "at": "07:30", "days": "mon-fri", "catch_up": "run_late:60"}]})
    await pc.plugin.run_due(MONDAY_7.replace(minute=0))
    assert pc.did == []
    await pc.plugin.run_due(MONDAY_7.replace(minute=31))
    await settle(pc)
    await pc.plugin.run_due(MONDAY_7.replace(minute=35))
    assert pc.did == ["notes__add_note 20"]
    assert pc.plugin.runs(pc.plugin.find("morning")["id"])[0]["trigger"] == "schedule"
    await pc.plugin.run_due(datetime(2026, 12, 15, 8, 15))
    await settle(pc)
    assert pc.jarvis.announced[-2] == "Late (Jarvis was asleep or closed): starting morning."
    await pc.plugin.run_due(datetime(2026, 12, 18, 12, 0))
    assert pc.jarvis.announced[-1] == ("While Jarvis was asleep or closed I skipped: morning at "
                                       "Wed 07:30, morning at Thu 07:30, morning at Fri 07:30.")
    assert len(pc.did) == 2


async def test_a_scheduled_protocol_with_clicks_asks_first(pc):  # noqa: F811
    from tests.test_protocols import click
    pc.plugin.save("work", [click("New note")], extra={"triggers": [
        {"kind": "schedule", "at": "07:30"}]})
    await pc.plugin.run_due(MONDAY_7)
    await settle(pc)
    assert pc.asked[0]["prompt"] == "It's time for the work protocol. Start it?"
    assert pc.did == []
    pc.asked[0]["declined"]()
    assert await pc.plugin.running == "cancelled"
    assert pc.did == []


async def test_a_running_protocol_makes_the_schedule_wait(pc):  # noqa: F811
    pc.plugin.save("slow", [{"do": "wait", "seconds": 60}])
    pc.plugin.save("morning", VOLUME, extra={"triggers": [{"kind": "schedule", "at": "07:30"}]})
    pc.plugin.start("slow")
    await pc.plugin.run_due(MONDAY_7)
    assert pc.did == []
    pc.plugin.running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pc.plugin.running
    await pc.plugin.run_due(MONDAY_7.replace(minute=32))
    await settle(pc)
    assert pc.did == ["notes__add_note 20"]


WORK_MODE = {"name": "Work mode", "steps": [
    {"tool": "notes__add_note", "args": {"text": "work mode on"}},
    {"tool": "system__open_app", "args": {"name": "notepad"}}]}


async def test_claude_saves_schedules_and_deletes_tool_protocols(jarvis, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr(sys.modules["jarvis_plugin_system"].os, "startfile", opened.append,
                        raising=False)
    run = jarvis.manager.run_tool
    tools = jarvis.manager.tools()
    for name in ("save", "delete", "schedule", "unschedule"):
        assert tools[f"protocols__{name}"][1].risk == "confirm"
    assert not (await run("protocols__save", WORK_MODE)).is_error
    assert await say(jarvis, "Work mode.") == "Work mode: done."
    assert await say(jarvis, "Start the work mode routine") == "Work mode: done."
    assert len(opened) == 2
    assert (await run("notes__list_notes", {})).content.count("work mode on") == 2
    for bad in ("system__lock_pc", "system__set_volume", "nothing__here", "protocols__run"):
        assert (await run("protocols__save", {"name": "bad", "steps": [{"tool": bad}]})).is_error
    saved = await run("protocols__schedule", {"name": "work mode", "time": "9:00",
                                              "days": ["mon", "tue"]})
    assert saved.content.startswith("Scheduled work mode for 09:00 on Monday, Tuesday.")
    assert "09:00 on Monday, Tuesday" in (await run("protocols__list", {})).content
    assert not (await run("protocols__unschedule", {"name": "work mode"})).is_error
    assert "09:00" not in (await run("protocols__list", {})).content
    assert not (await run("protocols__delete", {"name": "work mode"})).is_error
    assert await say(jarvis, "Work mode") is None


async def test_failures_in_a_tool_protocol_are_said_and_the_rest_runs(jarvis):  # noqa: F811
    steps = [{"tool": "system__open_app", "args": {"name": "no such app"}},
             {"tool": "notes__add_note", "args": {"text": "popcorn"}}]
    await jarvis.manager.run_tool("protocols__save", {"name": "movie night", "steps": steps})
    reply = await say(jarvis, "Movie night")
    assert reply.startswith("Movie night: done, but 1 step didn't work: Open an app (")
    assert "popcorn" in (await jarvis.manager.run_tool("notes__list_notes", {})).content


async def test_claude_cant_replace_a_protocol_made_on_the_page(pc, jarvis):  # noqa: F811
    from tests.test_protocols import click
    pc.plugin.save("work", [click("New note")])
    result = await jarvis.manager.run_tool(
        "protocols__save", {"name": "work", "steps": [{"tool": "notes__list_notes"}]})
    assert result.is_error and "protocols__draft" in result.content


async def test_old_routines_move_into_protocols(jarvis, monkeypatch):  # noqa: F811
    routines = jarvis.manager.plugins["routines"].plugin
    protocols = jarvis.manager.plugins["protocols"].plugin
    routines.ctx.store.execute("INSERT INTO routines VALUES ('focus', ?)", (json.dumps(
        [{"tool": "system__set_volume", "args": {"level": 5}}]),))
    routines.ctx.store.execute(
        "INSERT INTO schedules (kind, what, minutes, days, token) VALUES "
        "('routine', 'focus', 540, '[0]', 'a'), ('task', 'Summarize', 600, '[1]', 'b')")
    await routines.move_routines()
    focus = protocols.find("focus")
    assert focus["steps"] == [{"do": "tool", "tool": "system__set_volume", "args": {"level": 5}}]
    assert focus["on_error"] == "skip"
    assert focus["triggers"][1] == {"kind": "schedule", "at": "09:00", "days": [0],
                                    "catch_up": "run_late:180"}
    left = routines.ctx.store.execute("SELECT kind FROM schedules").fetchall()
    assert left == [("task",)]
    assert routines.ctx.store.execute("SELECT COUNT(*) FROM routines").fetchone() == (0,)
    asked = []

    async def on_ask(question):
        asked.append(question)

    jarvis.manager.bus.subscribe("ask_yes", on_ask)
    monkeypatch.setattr(sys.modules[type(protocols).__module__], "window_in_front", lambda: None)
    assert await say(jarvis, "Run the focus routine") == "Starting focus."
    while not asked and not protocols.running.done():
        await asyncio.sleep(0)
    assert "Set the volume to 5 percent" in asked[0]["prompt"]
    asked[0]["declined"]()
    await protocols.running


async def test_calendar_protocol_does_not_catch_up_after_meeting(pc):  # noqa: F811
    pc.plugin.save("meeting prep", VOLUME, extra={"triggers": [
        {"kind": "schedule", "at": "07:30"},
        {"kind": "event", "source": "calendar", "match": {}}]})
    await pc.plugin.run_due(MONDAY_7)
    await settle(pc)
    await pc.plugin.run_due(datetime(2026, 12, 15, 8, 30))
    await settle(pc)
    assert len(pc.did) == 1
    assert "skipped" in pc.jarvis.announced[-1]

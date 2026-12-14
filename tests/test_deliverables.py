# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Background jobs say what they will deliver, and our code checks each item before "done"
(roadmap phase 1, slice 5)."""
import asyncio
import time

from core.plugin import ToolResult
from core.receipts import receipt
from tests.test_first_plugins import claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401

DELIVER = {"deliverables": [
    {"id": "d1", "kind": "note_saved", "what": "Flight price noted"},
    {"id": "d2", "kind": "answer", "what": "A short answer"}]}


def tools_that(monkeypatch, plugin, proof=True, calls=None):
    async def run(name, args):
        if calls is not None:
            calls.append((name, args))
        return ToolResult("Saved.", receipt=receipt("note_saved", "7", "Note 7", proof))
    monkeypatch.setattr(plugin.ctx, "run_agent_tool", run)


async def test_every_deliverable_proven_is_done_with_a_report(jarvis, monkeypatch):
    calls = []
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("set_deliverables", DELIVER), stop_reason="tool_use"),
        claude_says(tool_call("notes__add_note", {"text": "120 euros", "deliverable": "d1"}),
                    stop_reason="tool_use"),
        claude_says(text("Noted the flight.\n---\nDetails."))])
    tools_that(monkeypatch, plugin, calls=calls)
    await plugin.start({"goal": "Note the flight"})
    await plugin.latest.running
    job = plugin.newest()
    assert job["status"] == "done"
    assert "✔ Flight price noted — Note 7" in job["result"] and "✔ A short answer" in job["result"]
    assert calls == [("notes__add_note", {"text": "120 euros"})]


async def test_an_unproven_deliverable_makes_it_partial(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("set_deliverables", DELIVER), stop_reason="tool_use"),
        claude_says(tool_call("notes__add_note", {"text": "120", "deliverable": "d1"}),
                    stop_reason="tool_use"),
        claude_says(text("Noted the flight."))])
    tools_that(monkeypatch, plugin, proof=False)
    await plugin.start({"goal": "Note the flight"})
    await plugin.latest.running
    job = plugin.newest()
    assert job["status"] == "partial"
    assert "Not done: Flight price noted" in job["result"] and "✘ Flight price noted" in job["result"]


async def test_nothing_proven_is_failed(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("set_deliverables", {"deliverables": [
            {"id": "d1", "kind": "email_sent", "what": "Email to Alex"}]}), stop_reason="tool_use"),
        claude_says(text("I sent it."))])
    await plugin.start({"goal": "Email Alex"})
    await plugin.latest.running
    assert plugin.newest()["status"] == "failed"


async def test_a_change_reaches_the_running_worker(jarvis, monkeypatch):
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("clock__now", {}), stop_reason="tool_use"),
        claude_says(text("Hotels in Cluj under 100 euros."))])
    started = asyncio.Event()
    go_on = asyncio.Event()

    async def slow(name, args):
        started.set()
        await go_on.wait()
        return ToolResult("12:00")

    monkeypatch.setattr(plugin.ctx, "run_agent_tool", slow)
    await plugin.start({"goal": "Find hotels in Brasov"})
    await started.wait()
    result = await plugin.change({"job": "hotels", "instruction": "make it Cluj, under 100 euros"})
    assert result.content == "Changed job 1: make it Cluj, under 100 euros"
    go_on.set()
    await plugin.latest.running
    last = sent[-1]["messages"][-1]["content"]
    assert any("make it Cluj" in block.get("text", "") for block in last if isinstance(block, dict))


async def test_a_queued_job_takes_the_change_into_its_goal(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    db = plugin.ctx.store
    db.execute("INSERT INTO tasks (goal,status,result,started) VALUES ('Plan the trip','queued','',?)",
               (time.time(),))
    monkeypatch.setattr(plugin, "pump", lambda: None)
    assert not (await plugin.change({"job": "trip", "instruction": "two nights"})).is_error
    assert "two nights" in db.execute("SELECT goal FROM tasks").fetchone()[0]


async def test_a_partial_prerequisite_asks_before_the_next_job(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    asked = []

    async def ask(payload):
        asked.append(payload)

    jarvis.manager.bus.subscribe("ask_yes", ask)
    db = plugin.ctx.store
    db.execute("INSERT INTO tasks (goal,status,result,started) VALUES ('Briefing','partial','',?)",
               (time.time(),))
    db.execute("INSERT INTO tasks (goal,status,result,started,parent) "
               "VALUES ('Reminder','queued','',?,'task-1')", (time.time(),))
    plugin.pump()
    await asyncio.sleep(0)
    assert [a["prompt"] for a in asked] == [
        "Job task-1 (Briefing) was only partly done. Start job 2 anyway?"]
    assert db.execute("SELECT status FROM tasks WHERE id=2").fetchone()[0] == "queued"
    asked[0]["declined"]()
    assert db.execute("SELECT status FROM tasks WHERE id=2").fetchone()[0] == "cancelled"


async def test_cancel_says_what_was_already_done(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("set_deliverables", {"deliverables": [
            {"id": "d1", "kind": "note_saved", "what": "Note saved"},
            {"id": "d2", "kind": "email_sent", "what": "Email to Alex"}]}), stop_reason="tool_use"),
        claude_says(tool_call("notes__add_note", {"text": "x", "deliverable": "d1"}),
                    stop_reason="tool_use"),
        claude_says(tool_call("clock__now", {}, "call_2"), stop_reason="tool_use")])
    blocked = asyncio.Event()

    async def run(name, args):
        if name == "clock__now":
            blocked.set()
            await asyncio.Event().wait()
        return ToolResult("Saved.", receipt=receipt("note_saved", "7", "Note 7", True))

    monkeypatch.setattr(plugin.ctx, "run_agent_tool", run)
    await plugin.start({"goal": "Note and email"})
    await blocked.wait()
    result = await plugin.cancel({"id": "task-1"})
    assert result.content == "Cancelled. I had already done: Note 7. I didn't do: Email to Alex."

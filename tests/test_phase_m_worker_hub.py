"""Phase M (v0.9.2) tests: bulletproof autonomous background worker, Pipecat-free JarvisHub,
SQL cross-channel history filter, parallel resilient briefings, thread-aware check-ins, and LLM guards."""
import asyncio
import subprocess
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from core import llm
from core.actions import STILL_GOING
from core.db import add_history, connect, cross_channel_context
from core.hub import JarvisHub
from core.paths import PLUGINS_DIR
from core.plugin import ToolResult
from core.plugin_manager import PluginManager
from core.settings import Settings
from plugins.tasks.plugin import KINDS, prune_worker_messages
from plugins.watchers.checkin import CheckIn, candidates, read_decision_checked
from tests.test_first_plugins import claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401

# ---------------------------------------------------------------------------
# M.1 — Autonomous background worker hardening (plugins/tasks/plugin.py)
# ---------------------------------------------------------------------------

def test_prune_worker_messages_keeps_recent_images_and_trims_old_outputs():
    messages = [{"role": "user", "content": "Goal: inspect 5 pages"}]
    for i in range(5):
        messages.append({"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "screen", "input": {}}]})
        messages.append({
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": f"t{i}",
                    "content": [
                        {"type": "text", "text": f"page {i} " + ("x" * 4000)},
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": f"IMG{i}"}},
                    ],
                }
            ],
        })
    prune_worker_messages(messages)

    # First 2 turns are older than KEEP_RECENT_TURNS and older than newest 2 screenshots
    for i in (0, 1):
        blocks = messages[2 * i + 2]["content"][0]["content"]
        assert all(b["type"] == "text" for b in blocks)
        assert any("omitted" in b["text"] for b in blocks)
        assert "trimmed" in blocks[0]["text"]
    # Newest 2 screenshots (turns 3 and 4) are kept
    for i in (3, 4):
        blocks = messages[2 * i + 2]["content"][0]["content"]
        assert any(b["type"] == "image" and b["source"]["data"] == f"IMG{i}" for b in blocks)


def test_change_suggested_in_deliverable_kinds():
    assert "change_suggested" in KINDS


async def test_worker_recovered_error_finishes_done_and_still_going_does_not_abort(jarvis, monkeypatch):  # noqa: F811
    # 1. Tool fails once, succeeds on next step -> finishes "done", not sticky "partial"
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__list_notes", {}), stop_reason="tool_use"),
        claude_says(tool_call("notes__list_notes", {}), stop_reason="tool_use"),
        claude_says(text("All notes checked and done.")),
    ])
    calls = {"n": 0}

    async def flaky_notes(args):
        calls["n"] += 1
        if calls["n"] == 1:
            return ToolResult("Temporary hiccup", is_error=True)
        return ToolResult("Note 1: buy milk")

    for tool in jarvis.manager.plugins["notes"].tools:
        if tool.name == "list_notes":
            monkeypatch.setattr(tool, "handler", flaky_notes)

    await plugin.start({"goal": "Check my notes"})
    await plugin.latest.running
    assert plugin.newest()["status"] == "done"

    # 2. Slow confirmed action returning STILL_GOING marks state='running' instead of raising UncertainAction
    plugin2, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("telegram__send", {"to": "Ana", "text": "Hi"}), stop_reason="tool_use"),
        claude_says(text("The message is on its way.")),
    ])
    monkeypatch.setattr(plugin2.ctx.actions, "run_once", lambda *a, **k: asyncio.sleep(
        0, result=ToolResult(STILL_GOING, transient=True)
    ))
    monkeypatch.setattr(
        sys.modules["jarvis_plugin_tasks"].Worker,
        "approval",
        lambda self, *a, **k: asyncio.sleep(0, result=True),
    )
    await plugin2.start({"goal": "Send Ana a quick hello"})
    await plugin2.latest.running
    job2 = plugin2.newest()
    assert job2["status"] != "uncertain"
    assert "on its way" in job2["result"]


async def test_tasks_change_respects_focus_queued_cancel_withdraws_and_empty_board_safe(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    mgr = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "data")
    mgr.discover()
    await mgr._load(mgr.plugins["tasks"])
    tp = mgr.plugins["tasks"].plugin
    try:
        # Empty board presentation returns safely without IndexError
        tp.spoken = lambda: asyncio.sleep(0, result=True)
        await tp.present({"title": "Empty", "cards": []})

        # Two queued jobs; focus picks the right one when 'job' is omitted in change()
        t1 = tp.ctx.store.execute(
            "INSERT INTO tasks (goal, status, started, scope, result) VALUES ('First job', 'queued', ?, '{}', '')",
            (time.time(),),
        ).lastrowid
        t2 = tp.ctx.store.execute(
            "INSERT INTO tasks (goal, status, started, scope, result) VALUES ('Second job', 'queued', ?, '{}', '')",
            (time.time(),),
        ).lastrowid
        tp.focus = f"task-{t2}"
        res = await tp.change({"instruction": "Also include pricing"})
        assert not res.is_error and f"job {t2}" in res.content

        # Cancelling a queued job withdraws its pending queued approvals
        withdrawn = []

        async def on_withdraw(cb):
            withdrawn.append(cb)

        mgr.bus.subscribe("withdraw_yes", on_withdraw)

        async def fake_run():
            return "started"

        tp.queued_approvals[t1] = [fake_run]
        c_res = await tp.cancel({"id": f"task-{t1}"})
        assert not c_res.is_error and withdrawn == [fake_run]
    finally:
        await mgr.teardown_all()


# ---------------------------------------------------------------------------
# M.2 — Pipecat-free JarvisHub, bus handlers, SQL cross-channel & --hub CLI
# ---------------------------------------------------------------------------

def test_core_hub_imports_without_pipecat():
    proc = subprocess.run(
        [sys.executable, "-c", "import sys, core.hub; assert not any(m.startswith('pipecat') for m in sys.modules)"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


async def test_hub_wires_ask_yes_withdraw_shared_picture_and_phone_control(tmp_path):
    seen_messages = []

    class FakeClient:
        class _Messages:
            async def create(self, **kwargs):
                seen_messages.append(list(kwargs["messages"]))
                return SimpleNamespace(
                    content=[SimpleNamespace(type="text", text="Looks like a receipt.")],
                    stop_reason="end_turn",
                    model="claude-haiku-5-5",
                    usage=SimpleNamespace(input_tokens=10, output_tokens=5),
                )

        messages = _Messages()
        beta = SimpleNamespace(messages=_Messages())

        async def close(self):
            pass

    hub = JarvisHub(
        db_path=tmp_path / "jarvis.db",
        plugins_dir=PLUGINS_DIR,
        data_dir=tmp_path / "plugins",
        client=FakeClient(),
    )
    await hub.start()
    try:
        # 1. ask_yes registers PendingAction in approvals, withdraw_yes cancels it
        async def approve_run():
            return "Ran!"

        await hub.manager.bus.publish("ask_yes", {
            "prompt": "Send summary email", "run": approve_run, "source": "job", "job_id": "task-1",
        })
        assert len(hub.manager.approvals.open) == 1
        await hub.manager.bus.publish("withdraw_yes", approve_run)
        assert hub.manager.approvals.open == []

        # 2. phone_control works headlessly for look & mode
        look_req = {"action": "look", "args": {}}
        await hub.manager.bus.publish("phone_control", look_req)
        assert look_req["ok"] is True and "modes" in look_req["data"]

        mode_req = {"action": "mode", "args": {"name": "work"}}
        await hub.manager.bus.publish("phone_control", mode_req)
        assert mode_req["ok"] is True and hub.settings.get("mode") == "work"

        # 3. shared_picture accepts JPEG and attaches image block on the next hub turn
        pic = {"data": b"\xff\xd8\xff\xe0FAKEJPEG", "problem": "nope"}
        await hub.manager.bus.publish("shared_picture", pic)
        assert pic["problem"] == ""

        reply = await hub.ask("What is in this photo?", channel="phone", session_id="dev1")
        assert "receipt" in reply.lower()
        last_user = seen_messages[-1][-1]["content"]
        assert isinstance(last_user, list) and last_user[0]["type"] == "image"
        assert last_user[0]["source"]["media_type"] == "image/jpeg"
    finally:
        await hub.stop()


def test_cross_channel_context_sql_filter_survives_many_local_turns(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_history(db, "user", "Remind me about the Chisinau flight", channel="telegram")
    # Flood 30 newer desktop turns so old LIMIT 18 without SQL filtering would miss Telegram
    for i in range(30):
        add_history(db, "user", f"Desktop turn {i}", channel="voice")
    note, newest_id = cross_channel_context(db, "desktop")
    assert "Chisinau flight" in note and newest_id > 0


async def test_companion_ask_passes_device_id(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    mgr = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "data")
    mgr.discover()
    await mgr._load(mgr.plugins["companion"])
    comp = mgr.plugins["companion"].plugin
    asked = []
    mgr.bus.subscribe("ask", lambda ev: asked.append(ev))
    try:
        await comp.ask({"id": 7, "name": "iPhone"}, "Hello")
        assert asked and asked[-1]["device_id"] == 7
    finally:
        await mgr.teardown_all()


# ---------------------------------------------------------------------------
# M.3 — Parallel briefing, thread-aware check-in, and core/llm guards
# ---------------------------------------------------------------------------

async def test_briefing_collect_runs_in_parallel_and_handles_tool_exception(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    mgr = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "data")
    mgr.discover()
    await mgr._load(mgr.plugins["briefing"])
    bp = mgr.plugins["briefing"].plugin
    active = 0
    max_active = 0

    async def fake_run_tool(name, args):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.03)
        active -= 1
        if name == "todo__list":
            raise RuntimeError("boom")
        return ToolResult(f"OK from {name}")

    bp.ctx.run_tool = fake_run_tool
    try:
        res = await bp.collect(
            [("Weather", "weather__forecast"), ("Todo", "todo__list"), ("Notes", "notes__list_notes")],
            {},
        )
        assert max_active >= 2, "collect() must execute section tools concurrently"
        assert "OK from weather__forecast" in res.content
        assert "OK from notes__list_notes" in res.content
    finally:
        await mgr.teardown_all()


async def test_checkin_thread_query_and_invalid_json_does_not_mark_checked(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    queries = []

    async def run_tool(name, args):
        if name == "google__gmail_search":
            queries.append(args["query"])
            if args["query"].startswith("in:sent"):
                return ToolResult("No emails found.", empty=True)
            return ToolResult(
                "[id m9] [thread th-42]\nFrom: Ana <ana@example.com>\nSubject: Contract\nDate: now\nPreview: Hi",
                untrusted=True,
            )
        return ToolResult("None", empty=True)

    assert read_decision_checked("not valid json")[0] is False
    assert candidates(
        "[id m9] [thread th-42]\nFrom: Ana <ana@example.com>\nSubject: Contract\nDate: now\nPreview: Hi"
    )[0].thread_id == "th-42"

    ci = CheckIn(db, run_tool, lambda _sys, _txt: asyncio.sleep(0, result="Sorry, broken output"))
    said = await ci.look(datetime(2026, 12, 26, 12, 0), drafts=False)
    assert said == ""
    assert any("in:sent thread:th-42" in q for q in queries)
    # Must NOT have marked email m9 as checked when Claude returned invalid JSON
    assert ci.new("email m9") is True


async def test_llm_guards_empty_choices_and_timeout():
    class EmptyChoicesClient:
        class _Completions:
            async def create(self, **kwargs):
                return SimpleNamespace(choices=[], usage=None)

        chat = SimpleNamespace(completions=_Completions())

        async def close(self):
            pass

    provider = {"name": "local", "model": "llama", "base_url": "http://localhost:11434/v1"}
    with pytest.raises(llm.LLMUnavailable):
        await llm.complete(
            [{"role": "user", "content": "hi"}],
            system="sys",
            model="llama",
            max_tokens=32,
            provider=provider,
            client=EmptyChoicesClient(),
        )

    class TimeoutClient:
        class _Messages:
            async def create(self, **kwargs):
                raise TimeoutError("timed out")

        messages = _Messages()

        async def close(self):
            pass

    with pytest.raises(llm.LLMUnavailable):
        await llm.complete(
            [{"role": "user", "content": "hi"}],
            system="sys",
            model="claude-haiku-5-5",
            max_tokens=32,
            client=TimeoutClient(),
        )

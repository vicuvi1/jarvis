# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Roadmap phase 3, slice 6: a finished job saved as a procedure, and "do it again"."""
import json
import re
import time

from tests.test_first_plugins import claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401

PLAN = {"steps": [{"text": "Collect this week's sales and costs", "done": True},
                  {"text": "Write a concise summary with a financial table", "done": True},
                  {"text": "Save it as a Word file", "done": True}]}
REPORT = "C:\\Users\\me\\Documents\\Jarvis\\Weekly report.docx"


def memory_of(jarvis):
    return jarvis.manager.plugins["memory"].plugin


def weekly_report_job():
    return [claude_says(tool_call("update_plan", PLAN), stop_reason="tool_use"),
            claude_says(text(f"The report is ready.\n---\nSaved as {REPORT}"))]


async def finish_first_job(jarvis, monkeypatch):
    plugin, _sent = tasks_with(jarvis, monkeypatch, weekly_report_job())
    await plugin.start({"goal": "Weekly business report, concise, with a financial summary"})
    await plugin.latest.running
    assert plugin.latest.progress.status == "done"
    return plugin


async def test_a_done_job_offers_to_be_remembered(jarvis, monkeypatch):
    await finish_first_job(jarvis, monkeypatch)
    assert jarvis.announced[-1].endswith("I'll do it the same way next time.")


async def test_remember_how_you_did_that_asks_then_saves(jarvis, monkeypatch):
    plugin = await finish_first_job(jarvis, monkeypatch)
    reply = await jarvis.router.answer("Remember how you did that")
    assert reply.needs_confirmation
    action = jarvis.gate.take()
    assert "1. Collect this week's sales and costs" in action.preview
    assert await action.run() == "Saved. When you ask for that again, I'll do it the same way."
    rows = plugin.ctx.store.execute("SELECT name, steps FROM procedures").fetchall()
    assert rows[0][0].startswith("Weekly business report")
    assert memory_of(jarvis).facts() == []


async def test_nothing_finished_nothing_to_remember(jarvis):
    reply = await jarvis.router.answer("Remember this procedure")
    assert reply.text == "I haven't finished a job today that I could remember."
    assert memory_of(jarvis).facts() == []


async def test_do_the_report_again_brings_the_procedure_and_last_file(jarvis, monkeypatch):
    plugin = await finish_first_job(jarvis, monkeypatch)
    await jarvis.router.answer("Remember how you did that")
    await jarvis.gate.take().run()
    week_ago = time.time() - 7 * 86400
    plugin.ctx.store.execute("UPDATE tasks SET started=?, finished=?", (week_ago, week_ago))
    plugin, sent = tasks_with(jarvis, monkeypatch, [claude_says(text("Done again."))])
    await plugin.start({"goal": "Do the report again"})
    await plugin.latest.running
    first = sent[0]["messages"][0]["content"]
    assert "Write a concise summary with a financial table" in first
    assert json.dumps(REPORT)[1:-1] in first
    assert "Say: remember how you did that" not in jarvis.announced[-1]


async def test_another_projects_procedure_is_never_used(jarvis, monkeypatch):
    plugin, sent = tasks_with(jarvis, monkeypatch, [claude_says(text("Done."))])
    plugin.ctx.store.execute(
        "INSERT INTO procedures (name, steps, task, project, created) VALUES (?, ?, ?, ?, ?)",
        ("Weekly business report", "1. Use project B's secret numbers", 99, "token-b", time.time()))
    await plugin.start({"goal": "Weekly business report"})
    await plugin.latest.running
    assert "project B" not in sent[0]["messages"][0]["content"]


async def test_an_unrelated_job_gets_no_procedure(jarvis, monkeypatch):
    plugin, sent = tasks_with(jarvis, monkeypatch, [claude_says(text("Done."))])
    plugin.ctx.store.execute(
        "INSERT INTO procedures (name, steps, task, project, created) VALUES (?, ?, ?, ?, ?)",
        ("Weekly business report", "1. Collect sales", 99, None, time.time()))
    await plugin.start({"goal": "Find a quiet monitor under 200 euros"})
    await plugin.latest.running
    assert "Collect sales" not in sent[0]["messages"][0]["content"]


def test_remember_how_is_not_a_memory_fact(jarvis):
    pattern = memory_of(jarvis).intents()[0].patterns[0]
    assert not re.fullmatch(pattern, "remember how you did that", re.IGNORECASE)

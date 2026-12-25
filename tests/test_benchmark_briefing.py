# ruff: noqa: F811  (the imported `jarvis` and `google` fixtures are used as test arguments)
"""Acceptance benchmark for roadmap phase 1: one background job with five deliverables, two
approvals open at once, a restart in the middle of a send, a cancel and a failed read-back.
Everything outside Jarvis is a stand-in: no real email is sent.

"Prepare a one-page briefing, draft a reply to Alex, send me the briefing by email and remind
me tomorrow at 9 if I haven't replied." (Reading the inbox is left out: the worker's reads
already have their own tests.)"""
import asyncio
import threading
from datetime import datetime, timedelta

import pytest

from brain.confirm import ConfirmGate, PendingAction
from tests.test_brain import router_processor
from tests.test_first_plugins import claude_says, jarvis, tasks_with, text, tool_call  # noqa: F401
from tests.test_plugins_more import sign_in_with
from tests.test_receipts import FakeGmail, google, request  # noqa: F401

# The briefing PDF is drawn with Windows' Segoe UI font.
pytestmark = pytest.mark.windows_only

TOMORROW_9 = (datetime.now() + timedelta(days=1)).replace(hour=9, minute=0, second=0,
                                                          microsecond=0)
DELIVERABLES = {"deliverables": [
    {"id": "d1", "kind": "answer", "what": "What the briefing says"},
    {"id": "d2", "kind": "file_written", "what": "One-page briefing PDF"},
    {"id": "d3", "kind": "email_drafted", "what": "Draft reply to Alex"},
    {"id": "d4", "kind": "email_sent", "what": "Briefing emailed to me", "needs_yes": True},
    {"id": "d5", "kind": "reminder_set", "what": "Reminder tomorrow at 9"}]}
PDF = {"title": "Morning briefing", "content": "Budget meeting moved. Alex needs an answer.",
       "deliverable": "d2"}
DRAFT = {"to": "alex@x.com", "subject": "Re: Budget", "body": "Thursday works.",
         "deliverable": "d3"}
SEND = {"to": "me@x.com", "subject": "Briefing", "body": "Attached below.", "deliverable": "d4"}
REMIND = {"when": f"{TOMORROW_9:%Y-%m-%dT%H:%M}", "text": "reply to Alex", "deliverable": "d5"}


class Gmail(FakeGmail):
    """Also finds sent mail by search; hold: the send waits until it is set."""

    def __init__(self, lose=False, hold=None):
        super().__init__(lose)
        self.hold = hold

    def list(self, userId, q="", maxResults=10):
        return request({"messages": [{"id": number} for number, item in self.store.items()
                                     if "SENT" in item["labelIds"]]})

    def send(self, userId, body):
        done = super().send(userId, body)
        if self.hold is None:
            return done
        return request(lambda: (self.hold.wait(5), done.execute())[1])


def steps(*calls):
    """Scripted worker replies: one tool call each, then the final answer."""
    replies = [claude_says(tool_call(name, args, f"call_{n}"), stop_reason="tool_use")
               for n, (name, args) in enumerate(calls)]
    return [*replies, claude_says(text("Your briefing is ready.\n---\nBudget meeting moved."))]


def full():
    return steps(("set_deliverables", DELIVERABLES), ("documents__make_pdf", PDF),
                 ("google__gmail_draft", DRAFT), ("google__gmail_send", SEND),
                 ("timers__set_reminder", REMIND))


def ready(jarvis, monkeypatch, tmp_path, google, gmail, replies):
    """The tasks plugin with scripted Claude, the approval inbox as the engine wires it."""
    sign_in_with(google, monkeypatch, gmail)
    documents = jarvis.manager.plugins["documents"].plugin
    monkeypatch.setattr(documents, "folder", lambda: tmp_path / "made")
    plugin, sent = tasks_with(jarvis, monkeypatch, replies)
    gate = ConfirmGate(approvals=jarvis.manager.approvals)

    async def ask_yes(question):
        gate.ask(PendingAction(
            prompt=f"{question['prompt']} Say yes or no.", run=question["run"], from_tool=False,
            declined=question.get("declined"), source=question.get("source", "job"),
            job_id=question.get("job_id"), tool=question.get("tool", ""),
            expires_in=question.get("expires_in")))

    async def withdraw(run):
        gate.approvals.cancel(lambda action: action.run is run)

    jarvis.manager.bus.subscribe("ask_yes", ask_yes)
    jarvis.manager.bus.subscribe("withdraw_yes", withdraw)
    return plugin, sent, gate


async def until(check, secs=30):  # the first PDF loads its library and fonts, slow on a busy PC
    async with asyncio.timeout(secs):
        while not check():
            await asyncio.sleep(0.01)


async def test_the_briefing_job_end_to_end(jarvis, google, monkeypatch, tmp_path):
    gmail = Gmail()
    plugin, sent, gate = ready(jarvis, monkeypatch, tmp_path, google, gmail, full())
    said = []
    processor = router_processor(jarvis.manager, gate, said)
    await plugin.start({"goal": "Prepare a briefing, draft a reply to Alex, email me the "
                                "briefing, remind me tomorrow at 9"})
    await until(lambda: gate.waiting())
    assert len(plugin.latest.deliverables) == 5
    assert sent[0]["messages"][-1]["role"] == "user"

    moved = []

    async def move():
        moved.append("files")
        return "Moved."

    gate.ask(PendingAction("Move 12 files to Archive?", move, False, source="job"))
    assert await processor.handle("yes", local=True)
    assert said[-1].startswith("Two things are waiting:")
    assert await processor.handle("yes to the email", local=True)
    assert [a.prompt for a in gate.waiting()] == ["Move 12 files to Archive?"] and not moved

    await plugin.latest.running
    job = plugin.newest()
    assert job["status"] == "done", job["result"]
    assert job["result"].count("✔") == 5 and "✘" not in job["result"]
    assert len(gmail.sent) == 1 and list(gmail.made) == ["d1"]
    assert [path.name for path in (tmp_path / "made").iterdir()] == ["Morning briefing.pdf"]
    timers = jarvis.manager.plugins["timers"].plugin
    due = timers.ctx.store.execute("SELECT due FROM alarms WHERE kind='reminder'").fetchone()[0]
    assert datetime.fromtimestamp(due) == TOMORROW_9


async def test_a_restart_in_the_middle_of_the_send_sends_once(jarvis, google, monkeypatch,
                                                               tmp_path):
    monkeypatch.setattr("jarvis_plugin_tasks.RESUME_AFTER_SECS", 0)
    hold = threading.Event()
    gmail = Gmail(hold=hold)
    replies = steps(("set_deliverables", {"deliverables": [DELIVERABLES["deliverables"][3]]}),
                    ("google__gmail_send", SEND))
    plugin, _, gate = ready(jarvis, monkeypatch, tmp_path, google, gmail, replies)
    await plugin.start({"goal": "Email me the briefing"})
    await until(lambda: gate.waiting())
    await gate.take(gate.waiting()[0]).run()
    await until(lambda: gmail.sent)

    await plugin.teardown()
    hold.set()
    await asyncio.sleep(0.2)
    await plugin.setup()
    plugin, _ = tasks_with(jarvis, monkeypatch, [claude_says(text("Sent it.\n---\nDone."))])
    await until(lambda: plugin.newest()["status"] not in ("queued", "recovering", "working"))
    assert len(gmail.sent) == 1
    assert plugin.newest()["status"] == "done", plugin.newest()["result"]
    assert "✔ Briefing emailed to me" in plugin.newest()["result"]


async def test_cancel_while_the_email_waits_sends_nothing(jarvis, google, monkeypatch, tmp_path):
    gmail = Gmail()
    plugin, _, gate = ready(jarvis, monkeypatch, tmp_path, google, gmail, full())
    said = []
    processor = router_processor(jarvis.manager, gate, said)
    await plugin.start({"goal": "Prepare the briefing and email it"})
    await until(lambda: gate.waiting())
    assert not await processor.handle("cancel the briefing job", local=True)
    result = await plugin.cancel({"id": "task-1"})
    assert not gate.waiting() and gmail.sent == []
    assert "Morning briefing.pdf" in result.content and "Re: Budget" in result.content
    assert "I didn't do: Briefing emailed to me; Reminder tomorrow at 9." in result.content
    assert plugin.newest()["status"] == "cancelled"


@pytest.mark.parametrize("lose", [True])
async def test_a_failed_read_back_is_partial_and_says_what(jarvis, google, monkeypatch,
                                                           tmp_path, lose):
    gmail = Gmail(lose=lose)
    plugin, _, gate = ready(jarvis, monkeypatch, tmp_path, google, gmail, full())
    await plugin.start({"goal": "Prepare the briefing and email it"})
    await until(lambda: gate.waiting())
    await gate.take(gate.waiting()[0]).run()
    await plugin.latest.running
    job = plugin.newest()
    assert job["status"] == "partial"
    assert "✘ Briefing emailed to me" in job["result"] and "✘ Draft reply to Alex" in job["result"]
    assert "✔ One-page briefing PDF" in job["result"]

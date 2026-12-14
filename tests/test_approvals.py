"""The approval inbox: many actions wait for a yes at once, and every one ends exactly once
(roadmap phase 1, slice 3)."""
import asyncio

from brain.confirm import ConfirmGate, PendingAction
from brain.router import Router
from core import approvals as approvals_module
from core.approvals import Approvals
from core.db import connect
from tests.test_brain import manager, router_processor  # noqa: F401


def action(prompt, source="job", run=None, ran=None, declined=None, **more):
    async def go() -> str:
        if ran is not None:
            ran.append(prompt)
        return f"Done: {prompt}"
    return PendingAction(prompt=prompt, run=run or go, from_tool=False, source=source,
                         declined=declined, **more)


def test_many_can_wait_and_each_ends_once(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    inbox = Approvals(db)
    told = []
    first = inbox.add(action("Send the email to Alex?", declined=lambda: told.append("email")))
    inbox.add(action("Move 12 files?", declined=lambda: told.append("files")))
    assert [a["summary"] for a in inbox.open_list()] == ["Send the email to Alex?", "Move 12 files?"]
    assert inbox.take(first, "yes", "window").prompt == "Send the email to Alex?"
    assert inbox.take(first, "no") is None
    assert inbox.cancel(lambda a: True) == 1
    assert told == ["files"]
    states = db.execute("SELECT summary, state, answered_via FROM approvals ORDER BY created").fetchall()
    assert [tuple(row) for row in states] == [("Send the email to Alex?", "yes", "window"),
                                              ("Move 12 files?", "cancelled", "")]


def test_expired_and_restarted_approvals_tell_the_caller(tmp_path, monkeypatch):
    db = connect(tmp_path / "jarvis.db")
    inbox = Approvals(db)
    told = []
    inbox.add(action("Delete the note?", declined=lambda: told.append("note"), expires_in=5))
    clock = approvals_module.time.monotonic() + 6
    monkeypatch.setattr(approvals_module.time, "monotonic", lambda: clock)
    assert inbox.open_list() == [] and told == ["note"]
    inbox.add(action("Left open?"))
    Approvals(db)
    assert db.execute("SELECT state FROM approvals WHERE summary='Left open?'").fetchone()[0] == "expired"


async def test_the_timer_expires_it_without_anyone_looking():
    inbox = Approvals()
    told = asyncio.Event()
    inbox.add(action("Book it?", declined=told.set, expires_in=0.01))
    await asyncio.wait_for(told.wait(), 1)


def test_words_pick_one():
    inbox = Approvals()
    inbox.add(action("Send the email to Alex with the subject Briefing?"))
    inbox.add(action("Add the dentist appointment to your calendar?"))
    assert [a.prompt[:8] for a in inbox.find("the email")] == ["Send the"]
    assert [a.prompt[:6] for a in inbox.find("dentist one")] == ["Add th"]
    assert inbox.find("the weather") == []


def test_the_gate_shows_the_newest_and_a_bare_yes_needs_one_target():
    seen = []
    gate = ConfirmGate(lambda prompt, preview: seen.append(prompt))
    gate.ask(action("Send the email?"))
    assert gate.pending.prompt == "Send the email?"
    gate.ask(action("Move the files?"))
    assert gate.pending is None and len(gate.waiting()) == 2
    gate.ask(action("Close YouTube?", source="voice"))
    assert gate.pending.prompt == "Close YouTube?"
    assert seen == ["Send the email?", "Move the files?", "Close YouTube?"]


async def test_two_wait_and_yes_to_the_email_runs_only_that_one(manager):  # noqa: F811
    gate, said, ran = ConfirmGate(), [], []
    processor = router_processor(manager, gate, said)
    processor.router = Router(manager, gate)
    gate.ask(action("Send the email to Alex?", ran=ran))
    gate.ask(action("Move 12 files to Archive?", ran=ran))
    assert await processor.handle("yes", local=True)
    assert said[-1] == ("Two things are waiting: Send the email to Alex and Move 12 files to "
                        "Archive. Which one?")
    assert await processor.handle("yes to the email", local=True)
    assert ran == ["Send the email to Alex?"] and len(gate.waiting()) == 1
    assert await processor.handle("what's waiting for me?", local=True)
    assert said[-1] == "One thing is waiting: Move 12 files to Archive."


async def test_other_words_leave_the_approvals_open(manager):  # noqa: F811
    gate, said = ConfirmGate(), []
    processor = router_processor(manager, gate, said)
    told = []
    gate.ask(action("Send the email?", declined=lambda: told.append("no")))
    assert not await processor.handle("what's the capital of France", local=True)
    assert len(gate.waiting()) == 1 and not told


async def test_cancel_the_job_is_not_a_no(manager):  # noqa: F811
    gate, said = ConfirmGate(), []
    processor = router_processor(manager, gate, said)
    told = []
    gate.ask(action("Send the briefing email?", declined=lambda: told.append("no")))
    assert not await processor.handle("cancel the briefing job", local=True)
    assert not told and len(gate.waiting()) == 1


async def test_a_no_by_name_declines_only_that_one(manager):  # noqa: F811
    gate, said = ConfirmGate(), []
    processor = router_processor(manager, gate, said)
    told = []
    gate.ask(action("Send the email?", declined=lambda: told.append("email")))
    gate.ask(action("Clean up the files?", declined=lambda: told.append("files")))
    assert await processor.handle("no to the file cleanup", local=True)
    assert told == ["files"] and len(gate.waiting()) == 1


async def test_a_yes_from_the_phone_is_never_taken(manager):  # noqa: F811
    gate, said, ran = ConfirmGate(), [], []
    processor = router_processor(manager, gate, said)
    gate.ask(action("Send the email?", ran=ran))
    assert await processor.handle("yes", local=False)
    assert not ran and "at the PC" in said[-1]


async def test_a_fresh_conversation_drops_only_its_own_questions(manager):  # noqa: F811
    gate = ConfirmGate()
    told = []
    gate.ask(action("Close YouTube?", source="voice", declined=lambda: told.append("voice")))
    gate.ask(action("Send the email?", declined=lambda: told.append("job")))
    gate.drop_conversation()
    assert told == ["voice"] and [a.prompt for a in gate.waiting()] == ["Send the email?"]


async def test_the_window_answers_one_by_id(manager):  # noqa: F811
    gate, said, ran = ConfirmGate(), [], []
    processor = router_processor(manager, gate, said)
    gate.ask(action("Send the email?", ran=ran))
    second = action("Move the files?", ran=ran)
    gate.ask(second)
    await processor.answer_by_id(second.id, True)
    assert ran == ["Move the files?"] and said[-1] == "Done: Move the files?"

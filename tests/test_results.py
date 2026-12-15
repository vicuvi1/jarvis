"""Desktop results must go through an exact, single-use approval."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from core.approvals import Approvals
from ui.results import TOOLS, review_result


def manager():
    return SimpleNamespace(private=False, approvals=Approvals(),
                           tools=lambda: dict.fromkeys(TOOLS.values()),
                           run_tool=AsyncMock(return_value=SimpleNamespace(content="Completed")))


@pytest.mark.parametrize("kind,fields,expected", [
    ("word", {"title": "Notes", "body": "New text"}, {"title": "Notes", "content": "New text"}),
    ("pdf", {"title": "PDF", "body": "Details"}, {"title": "PDF", "content": "Details"}),
    ("draft", {"to": "a@example.org", "subject": "Hello", "body": "Draft"}, None),
    ("send", {"to": "a@example.org", "subject": "Hello", "body": "Full message"}, None),
    ("event", {"title": "Review", "start": "2027-02-01T09:00", "end": "2027-02-01T10:00",
               "location": "Room A"}, None),
])
async def test_review_freezes_payload_and_waits_for_one_approval(kind, fields, expected):
    app = manager()
    expected = expected or fields.copy()
    payload = fields | {"tool": "unrelated", "reply_to_id": "unrelated", "preview": "wrong"}
    review = await review_result(app, kind, payload)
    app.run_tool.assert_not_called()
    assert review["tool"] == TOOLS[kind]
    assert all(value in review["preview"] for value in expected.values())
    assert "error" in await review_result(app, kind, fields)
    payload.update(title="Changed", body="Changed", to="changed@example.org")
    action = app.approvals.take(review["id"], via="window")
    assert app.approvals.take(review["id"]) is None
    assert await action.run() == "Completed"
    app.run_tool.assert_awaited_once_with(TOOLS[kind], expected)


async def test_private_unavailable_and_declined_results_never_run():
    app = manager()
    fields = {"title": "Record", "body": "Private"}
    app.private = True
    assert "error" in await review_result(app, "word", fields)
    app.private = False
    review = await review_result(app, "word", fields)
    app.approvals.take(review["id"], "no", "window")
    assert app.approvals.take(review["id"]) is None
    review = await review_result(app, "word", fields)
    app.private = True
    await app.approvals.take(review["id"]).run()
    app.private = False
    app.tools = lambda: {}
    assert "error" in await review_result(app, "word", fields)
    app.run_tool.assert_not_called()


@pytest.mark.parametrize("kind,fields", [
    ("google__gmail_send", {}),
    ("word", {"title": "Test", "body": " "}),
    ("send", {"to": "x@example.org\nCc: y@example.org", "subject": "Test", "body": "Body"}),
    ("event", {"title": "Test", "start": "2027-01-01T14:00", "end": "2027-01-01T13:00"}),
])
async def test_invalid_draft_opens_no_approval(kind, fields):
    app = manager()
    assert "error" in await review_result(app, kind, fields)
    assert not app.approvals.open
    app.run_tool.assert_not_called()

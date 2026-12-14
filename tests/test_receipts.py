# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Receipts with read-back: each outward tool proves its result exists (roadmap phase 1, slice 2)."""
import base64
import time
from datetime import datetime, timedelta
from email import message_from_bytes
from types import SimpleNamespace

import pytest

from core.receipts import as_receipt, receipt
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_plugins_more import FakeSecrets, sign_in_with


def request(result):
    return SimpleNamespace(execute=lambda: result() if callable(result) else result)


class HttpError(Exception):
    def __init__(self, status):
        super().__init__(status)
        self.resp = SimpleNamespace(status=status)


class FakeGmail:
    """Messages, send, drafts and get; lose=True: the read-back never finds what was made."""

    def __init__(self, lose=False):
        self.store, self.sent, self.made, self.lose = {}, [], {}, lose

    def users(self):
        return self

    def messages(self):
        return self

    def drafts(self):
        return Drafts(self)

    def send(self, userId, body):
        email = message_from_bytes(base64.urlsafe_b64decode(body["raw"]))
        self.sent.append(email)
        number = f"m{len(self.sent)}"
        if not self.lose:
            self.store[number] = {"id": number, "labelIds": ["SENT"], "payload": {"headers": [
                {"name": "To", "value": email["To"]}, {"name": "Subject", "value": email["Subject"]}]}}
        return request({"id": number})

    def get(self, userId, id, format="full", metadataHeaders=()):
        def found():
            if id not in self.store:
                raise HttpError(404)
            return self.store[id]
        return request(found)


class Drafts:
    def __init__(self, gmail):
        self.gmail = gmail

    def create(self, userId, body):
        number = f"d{len(self.gmail.made) + 1}"
        if not self.gmail.lose:
            self.gmail.made[number] = {"id": number, "message": {"id": "x" + number}}
        return request({"id": number, "message": {"id": "x" + number}})

    def get(self, userId, id, format="metadata"):
        def found():
            if id not in self.gmail.made:
                raise HttpError(404)
            return self.gmail.made[id]
        return request(found)


def gmail_with(lose=False):
    return FakeGmail(lose)


class FakeCalendar:
    def __init__(self, lose=False):
        self.items, self.lose = {}, lose

    def events(self):
        return self

    def insert(self, calendarId, body):
        number = f"e{len(self.items) + 1}"
        if not self.lose:
            self.items[number] = dict(body, id=number, status="confirmed")
        return request({"id": number})

    def patch(self, calendarId, eventId, body):
        self.items[eventId].update(body)
        return request(self.items[eventId])

    def delete(self, calendarId, eventId):
        self.items.pop(eventId)
        return request({})

    def get(self, calendarId, eventId):
        def found():
            if eventId not in self.items:
                raise HttpError(410)
            return self.items[eventId]
        return request(found)


@pytest.fixture
def google(jarvis, monkeypatch):
    plugin = jarvis.manager.plugins["google"].plugin
    monkeypatch.setattr(plugin.ctx, "settings", {"client_id": "id", "client_secret": "secret"})
    monkeypatch.setattr(plugin.ctx, "secrets", FakeSecrets())
    monkeypatch.setattr("jarvis_plugin_google.READ_BACK_PAUSE", 0)
    monkeypatch.setattr("jarvis_plugin_google.HttpError", HttpError)
    return plugin


def test_receipt_shape():
    made = receipt("file_written", "C:/a.pdf", "One page", True)
    assert set(made) == {"kind", "id", "verified", "detail", "at"}
    assert as_receipt("old text") == {"kind": "", "id": "", "verified": False,
                                      "detail": "old text", "at": ""}


async def test_a_sent_email_is_read_back(google, monkeypatch):
    gmail = gmail_with()
    sign_in_with(google, monkeypatch, gmail)
    result = await google.gmail_send({"to": "alex@x.com", "subject": "Brief", "body": "Hi"})
    assert result.content == "Sent to alex@x.com."
    assert result.receipt | {"at": ""} == {"kind": "email_sent", "id": "m1", "verified": True,
                                           "detail": "Email to alex@x.com, subject Brief", "at": ""}


async def test_an_email_google_cannot_show_is_not_verified(google, monkeypatch):
    gmail = gmail_with(lose=True)
    sign_in_with(google, monkeypatch, gmail)
    result = await google.gmail_send({"to": "alex@x.com", "subject": "Brief", "body": "Hi"})
    assert len(gmail.sent) == 1 and not result.is_error
    assert result.receipt["verified"] is False and "couldn't check" in result.content


async def test_a_draft_is_made_and_read_back(google, monkeypatch, jarvis):
    gmail = gmail_with()
    sign_in_with(google, monkeypatch, gmail)
    tool = jarvis.manager.tools()["google__gmail_draft"][1]
    assert tool.risk == "safe"
    result = await google.gmail_draft({"to": "alex@x.com", "subject": "Re: plan", "body": "Yes"})
    assert not gmail.sent and result.receipt["kind"] == "email_drafted"
    assert result.receipt["verified"] and result.receipt["id"] == "d1"


async def test_calendar_add_change_and_delete_are_read_back(google, monkeypatch):
    calendar = FakeCalendar()
    sign_in_with(google, monkeypatch, calendar)
    added = await google.calendar_add_event(
        {"title": "Dentist", "start": "2026-12-12T15:00", "end": "2026-12-12T16:00"})
    assert added.receipt["verified"] and added.receipt["kind"] == "event_created"
    changed = await google.calendar_update_event({"event_id": "e1", "title": "Dentist (moved)"})
    assert changed.receipt["verified"] and changed.receipt["kind"] == "event_changed"
    deleted = await google.calendar_delete_event({"event_id": "e1", "title": "Dentist (moved)"})
    assert deleted.receipt["verified"] and deleted.receipt["kind"] == "event_deleted"


async def test_a_lost_calendar_event_is_not_verified(google, monkeypatch):
    sign_in_with(google, monkeypatch, FakeCalendar(lose=True))
    added = await google.calendar_add_event({"title": "Gym", "start": "2026-12-12"})
    assert added.receipt["verified"] is False


@pytest.mark.windows_only
@pytest.mark.parametrize("tool,args,suffix", [
    ("make_pdf", {"title": "Morning briefing", "content": "Three emails need you."}, ".pdf"),
    ("make_word", {"title": "Morning briefing", "content": "Text"}, ".docx"),
    ("make_excel", {"title": "Costs", "sheets": [{"name": "A", "rows": [["x", 1]]}]}, ".xlsx"),
    ("make_slides", {"title": "Plan", "slides": [{"title": "One", "points": ["a"]}]}, ".pptx"),
    ("make_chart", {"title": "Sales", "kind": "bar", "labels": ["a"],
                    "series": [{"values": [1]}]}, ".png"),
    ("make_drawing", {"title": "Logo", "svg": '<svg viewBox="0 0 10 10"><circle r="4"/></svg>'},
     ".svg"),
])
async def test_documents_are_reopened_before_they_count(jarvis, tmp_path, monkeypatch, tool, args, suffix):
    plugin = jarvis.manager.plugins["documents"].plugin
    folder = tmp_path / "made"
    monkeypatch.setattr(plugin, "folder", lambda: folder)
    result = await getattr(plugin, tool)(args)
    assert not result.is_error, result.content
    assert result.receipt["verified"] and result.receipt["kind"] == "file_written"
    assert result.receipt["id"].endswith(suffix)
    assert [str(path) for path in folder.iterdir()] == [result.receipt["id"]]


async def test_a_file_that_fails_its_check_is_removed(jarvis, tmp_path, monkeypatch):
    plugin = jarvis.manager.plugins["documents"].plugin
    folder = tmp_path / "made"
    monkeypatch.setattr(plugin, "folder", lambda: folder)
    monkeypatch.setattr("jarvis_plugin_documents.check_file",
                        lambda path, title: "the title is missing")
    result = await plugin.make_pdf({"title": "Briefing", "content": "x"})
    assert result.is_error and "the title is missing" in result.content
    assert not list(folder.iterdir())


async def test_timers_reminders_and_alarms_are_read_back(jarvis):
    timers = jarvis.manager.plugins["timers"].plugin
    timer = await timers.set_timer_tool({"seconds": 300})
    assert timer.receipt["kind"] == "timer_set" and timer.receipt["verified"]
    when = (datetime.now() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    reminder = await timers.set_reminder_tool({"when": when.isoformat(timespec="minutes"),
                                               "text": "follow up"})
    assert reminder.receipt["kind"] == "reminder_set" and reminder.receipt["verified"]
    assert "09:00" in reminder.receipt["detail"]
    alarm = await timers.set_alarm_tool({"time": "07:30"})
    assert alarm.receipt["kind"] == "alarm_set" and "07:30" in alarm.receipt["detail"]
    assert time.time() < float(timers.ctx.store.execute("SELECT max(due) FROM alarms").fetchone()[0])


async def test_a_note_is_read_back(jarvis):
    notes = jarvis.manager.plugins["notes"].plugin
    saved = await notes.add_tool({"text": "Flight 120 euros"})
    assert saved.content == "Saved."
    assert saved.receipt["kind"] == "note_saved" and saved.receipt["verified"]


async def test_a_todo_is_read_back(jarvis, monkeypatch):
    todo = jarvis.manager.plugins["todo"].plugin
    calls = []

    async def call(method, path, **options):
        calls.append((method, path))
        if path == "tasks/quick":
            return {"id": "t1", "content": "Call the bank"}
        return {"id": "t1", "content": "Call the bank", "checked": False}

    monkeypatch.setattr(todo, "call", call)
    added = await todo.add_tool({"task": "Call the bank"})
    assert calls == [("POST", "tasks/quick"), ("GET", "tasks/t1")]
    assert added.receipt["kind"] == "todo_added" and added.receipt["verified"]

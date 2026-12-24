"""Receipts: proof that a tool's outward effect really exists.

A tool returns one in ToolResult.receipt. verified=True means our code read the thing back from
its source (the Gmail message by id, the calendar event, the reopened file, the reminder row).
Old plugins may still return a plain string; it counts as not verified.
"""
from datetime import datetime

KINDS = ("email_sent", "email_drafted", "event_created", "event_changed", "event_deleted",
         "file_written", "change_suggested", "reminder_set", "timer_set", "alarm_set", "todo_added", "note_saved",
         "call_placed", "answer")


def receipt(kind: str, id: str, detail: str, verified: bool) -> dict:
    """One receipt in the shared shape (documentation/00-overview.md, 4.2)."""
    return {"kind": kind, "id": str(id), "verified": bool(verified), "detail": detail,
            "at": datetime.now().astimezone().isoformat(timespec="seconds")}


def as_receipt(value) -> dict | None:
    """A receipt in the shared shape, whatever a tool returned; None when it returned none."""
    if not value:
        return None
    if isinstance(value, dict):
        return value
    return {"kind": "", "id": "", "verified": False, "detail": str(value), "at": ""}


def detail(value) -> str:
    """The one human line of a receipt, also for old string receipts."""
    found = as_receipt(value)
    return found["detail"] if found else ""

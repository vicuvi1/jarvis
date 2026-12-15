"""Prepare a reviewed action from a desktop draft. Only a claimed approval can run it."""
import re
from datetime import datetime

from core.approvals import PendingAction

TOOLS = {
    "word": "documents__make_word",
    "pdf": "documents__make_pdf",
    "draft": "google__gmail_draft",
    "send": "google__gmail_send",
    "event": "google__calendar_add_event",
}


def prepare(kind: str, fields: dict) -> tuple[str, str, dict]:
    """Reconstruct a fresh payload. Never accept a tool name, prompt or preview from JS."""
    def field(key, limit=200, *, optional=False, multiline=False):
        value = fields.get(key, "")
        if not isinstance(value, str) or (not optional and not value.strip()):
            raise ValueError(f"Enter a valid {key}.")
        if len(value) > limit or "\x00" in value or (not multiline and len(value.splitlines()) > 1):
            raise ValueError(f"Check {key}. Maximum length is {limit} characters.")
        return value if multiline else value.strip()

    if kind in ("word", "pdf"):
        title, body = field("title"), field("body", 200_000, multiline=True)
        label = "Word" if kind == "word" else "PDF"
        return (f"Save a new {label} document?", f"Title: {title}\n\n{body}",
                {"title": title, "content": body})
    if kind in ("draft", "send"):
        to, subject = field("to", 254), field("subject", 300)
        if not re.fullmatch(r"[^\s@,;<>:]+@[^\s@,;<>:]+", to):
            raise ValueError("Enter one email address.")
        body = field("body", 200_000, multiline=True)
        prompt = f"Send this email to {to}?" if kind == "send" else "Save a Gmail draft without sending?"
        return (prompt, f"To: {to}\nSubject: {subject}\n\n{body}",
                {"to": to, "subject": subject, "body": body})
    if kind == "event":
        title, location = field("title"), field("location", 500, optional=True)
        start, end = field("start", 16), field("end", 16)
        try:
            times = [datetime.strptime(value, "%Y-%m-%dT%H:%M") for value in (start, end)]
        except ValueError:
            raise ValueError("Choose valid local start and end times.") from None
        if times[1] <= times[0]:
            raise ValueError("End time must be after start time.")
        preview = f"{title}\nStarts: {start}\nEnds: {end}\nLocal time"
        if location:
            preview += f"\nLocation: {location}"
        return ("Add this event to Google Calendar?", preview,
                {"title": title, "start": start, "end": end, "location": location})
    raise ValueError("Unknown result format.")


async def review_result(manager, kind, fields):
    if manager.private:
        return {"error": "Leave private chat before creating a saved approval."}
    if not isinstance(fields, dict) or not isinstance(kind, str) or kind not in TOOLS:
        return {"error": "Unknown result format."}
    try:
        prompt, preview, args = prepare(kind, fields)
    except ValueError as error:
        return {"error": str(error)}
    tool = TOOLS[kind]
    if tool not in manager.tools():
        return {"error": "Enable the Documents plugin." if kind in ("word", "pdf")
                else "Enable the Google plugin."}
    if manager.approvals.newest("workspace"):
        return {"error": "Finish the previous workspace review first."}

    async def run():
        if manager.private:
            return "Private chat is active. No action taken."
        result = await manager.run_tool(tool, args)
        return result.content

    action = PendingAction(prompt=prompt, preview=preview, tool=tool, from_tool=False,
                           source="workspace", run=run, expires_in=300)
    manager.approvals.add(action)
    return action.view()

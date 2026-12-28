"""Google Calendar and Gmail through Google's official API client.

The first time a tool runs, Jarvis opens Google's sign-in page in the browser. The login
token is kept in Windows Credential Manager and renewed automatically after that.

Failures (Phase 07) get a stable code from core/failures.py, found from Google's structured
error data (HTTP status, error reason), never from its message text. A request the user made can
open the sign-in once; checks in the background never do, and after a sign-in that didn't finish
only the Connect button starts another. Jarvis never deletes or changes the saved login by
itself. Reads are retried within READ_DEADLINE when the failure is temporary; anything that
writes (events, email, drafts) is sent once and never repeated.
"""
import asyncio
import base64
import io
import json
import re
import threading
import time
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from core.failures import ACCOUNT_REASONS, REASONS, failure
from core.plugin import BasePlugin, Tool, ToolResult
from core.receipts import receipt

COMPOSE = "https://www.googleapis.com/auth/gmail.compose"
DRIVE = "https://www.googleapis.com/auth/drive.readonly"
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    COMPOSE,
    DRIVE,
]
NEEDS_COMPOSE = ("Drafts need one more Google permission. Open Jarvis settings, google plugin, "
                 "and press Connect again.")
NEEDS_DRIVE = ("Google Drive search needs one more Google permission. Open Jarvis settings, "
               "google plugin, and press Connect again.")
SIGN_IN_AGAIN = "Google needs you to sign in again. Press Connect in Jarvis."
READ_BACK_TRIES = 3
READ_BACK_PAUSE = 1.0
UNCHECKED = " Google didn't show it back yet, so I couldn't check it."
NO_CLIENT = ("Google isn't set up yet. Add the OAuth client ID and secret in Jarvis settings, "
             "under the google plugin.")
CLIENT_FILES = "client_secret*.json"
NO_CLIENT_FILE = "I can't find the file in your Downloads folder. Its name starts with client_secret."
NOT_SIGNED_IN = "Not signed in to Google."
MAX_EMAILS = 10
MAX_EMAIL_CHARS = 4000
MAX_DRIVE_FILES = 8
MAX_DRIVE_CHARS = 8000
GOOGLE_EXPORTS = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}
SERVICE_NAMES = {"calendar": "Google Calendar", "gmail": "Gmail", "drive": "Google Drive"}
# A read and its retries end within READ_DEADLINE seconds (the tool timeout is 25 s).
READ_DEADLINE = 12.0
READ_TRIES = 3
RETRY_DELAYS = (0.5, 1.5)
# Google's error reasons (error.errors[].reason, error.status, details[].reason).
RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded", "quotaExceeded",
                "RATE_LIMIT_EXCEEDED", "RESOURCE_EXHAUSTED"}
SETUP_REASONS = {"accessNotConfigured", "SERVICE_DISABLED"}
REFRESH_REASONS = {"invalid_client": "not_set_up", "unauthorized_client": "not_set_up",
                   "deleted_client": "not_set_up", "invalid_scope": "permission_denied"}
pause = asyncio.sleep


class GoogleFailure(Exception):
    """Stops a call with a code from core/failures.py."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Refused(GoogleFailure):
    """Google answered a write with a 4xx error: nothing was made or sent."""


class Unsure(Exception):
    """A write failed in a way that doesn't say whether Google did it."""


def error_reasons(error: HttpError) -> set[str]:
    """The reasons in Google's JSON error body."""
    try:
        body = json.loads(getattr(error, "content", b"") or b"{}")["error"]
    except (ValueError, KeyError, TypeError):
        return set()
    if not isinstance(body, dict):
        return set()
    items = (body.get("errors") or []) + (body.get("details") or [])
    reasons = {str(item.get("reason", "")) for item in items if isinstance(item, dict)}
    return (reasons | {str(body.get("status") or "")}) - {""}


def google_reason(error: BaseException) -> str | None:
    """The failure code for an error from Google's client, or None for any other error."""
    if isinstance(error, HttpError):
        status, reasons = error.resp.status, error_reasons(error)
        if status == 401:
            return "sign_in_needed"
        if status == 429 or reasons & RATE_REASONS:
            return "rate_limited"
        if reasons & SETUP_REASONS:
            return "not_set_up"
        if status == 403:
            return "permission_denied"
        if status in (404, 410):
            return "not_found"
        if status == 408:
            return "timeout"
        return "service_down" if status >= 500 else "refused"
    if isinstance(error, RefreshError):
        if getattr(error, "retryable", False):
            return "service_down"
        data = error.args[1] if len(error.args) > 1 and isinstance(error.args[1], dict) else {}
        return REFRESH_REASONS.get(data.get("error"), "sign_in_needed")
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, (TransportError, httplib2.HttpLib2Error, OSError)):
        return "offline"
    return None


def retry_after(error: BaseException) -> float | None:
    """Seconds Google asked us to wait (Retry-After), when it said so."""
    if not isinstance(error, HttpError):
        return None
    try:
        return float(error.resp.get("retry-after", ""))
    except (TypeError, ValueError):
        return None


def write(request):
    """Run one request that makes, changes or sends something, exactly once."""
    try:
        return request.execute()
    except HttpError as error:
        if 400 <= error.resp.status < 500 and error.resp.status != 408:
            raise Refused(google_reason(error)) from None
        raise Unsure from None
    except Exception:  # noqa: BLE001 - it may have reached Google: never repeat it
        raise Unsure from None


def event_line(event: dict) -> str:
    start = event["start"].get("dateTime") or event["start"].get("date")
    when = "all day" if "date" in event["start"] else datetime.fromisoformat(start).strftime("%H:%M")
    where = f" at {event['location']}" if event.get("location") else ""
    ident = f" [id {event['id']}]" if event.get("id") else ""
    return f"{when}: {event.get('summary', '(no title)')}{where}{ident}"


def days_of(event: dict, start: datetime, end: datetime) -> list[str]:
    """The days an event is listed under: an all-day one under each of its days between start
    and end (Google's end date is the day after the last one)."""
    first, last = event["start"], event.get("end") or {}
    if "date" not in first or "date" not in last:
        return [(first.get("dateTime") or first["date"])[:10]]
    day = max(first["date"], start.date().isoformat())
    days = []
    while day < min(last["date"], end.date().isoformat()):
        days.append(day)
        day = next_day(day)
    return days or [first["date"]]


def end_field(end: str) -> dict:
    """The end as Google wants it: for an all-day event the day after its last day."""
    return when_field(end if "T" in end else next_day(end))


def moved_end(event: dict, start: str) -> dict:
    """The end of an event that moves to start and keeps its length. An all-day event that
    gets a time lasts an hour; one at a time that becomes all-day lasts that day."""
    was_all_day, all_day = "date" in event["start"], "T" not in start
    if was_all_day != all_day:
        return end_field(start) if all_day else when_field(
            (datetime.fromisoformat(start) + timedelta(hours=1)).isoformat())
    key = "date" if all_day else "dateTime"
    length = (datetime.fromisoformat(event["end"][key])
              - datetime.fromisoformat(event["start"][key]))
    new = datetime.fromisoformat(start) + length
    return when_field(new.date().isoformat() if all_day else new.isoformat())


def when_field(value: str) -> dict:
    """"2026-12-12" is an all-day date; "2026-12-12T15:00" a local time."""
    if "T" not in value:
        return {"date": value}
    return {"dateTime": datetime.fromisoformat(value).astimezone().isoformat()}


MOST_EVENTS_AT_ONCE = 60


def repeated(event: dict, zone: str) -> dict:
    """start, end and, for a weekly one, the rule. A repeating event needs the name of its time zone."""
    if not event.get("weekly_until"):
        return {"start": when_field(event["start"]), "end": end_field(event["end"])}
    if "T" not in event["start"]:
        raise ValueError("A repeating event needs a time.")
    until = datetime.fromisoformat(event["weekly_until"]).date()
    at = {key: {"dateTime": datetime.fromisoformat(event[key]).isoformat(), "timeZone": zone} for key in ("start", "end")}
    return at | {"recurrence": [f"RRULE:FREQ=WEEKLY;INTERVAL={event.get('every_weeks') or 1};UNTIL={until:%Y%m%d}T235959Z"]}


def planned_line(event: dict) -> str:
    """One line of the yes card: "Algorithms: Mon 09:00-10:30, each week until 2027-06-04"."""
    if "T" not in event["start"]:
        return f"{event['title']}: {event['start']}"
    start = datetime.fromisoformat(event["start"])
    line = f"{event['title']}: {start:%a %d %b %H:%M}-{event['end'].split('T')[-1][:5]}"
    often = "each week" if event.get("every_weeks", 1) == 1 else "every second week"
    return line + (f", {often} until {event['weekly_until']}" if event.get("weekly_until") else "")


def next_day(date: str) -> str:
    return (datetime.fromisoformat(date) + timedelta(days=1)).date().isoformat()


def plain_text(payload: dict) -> str:
    """The text/plain body of an email, searching its parts."""
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []):
        text = plain_text(part)
        if text:
            return text
    return ""


def header(message: dict, name: str) -> str:
    for item in message["payload"].get("headers", []):
        if item["name"].lower() == name.lower():
            return item["value"]
    return ""


def client_in(folder: Path) -> dict | None:
    """The OAuth client from the newest client_secret file Google let the user download."""
    files = sorted(folder.glob(CLIENT_FILES), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in files:
        try:
            client = json.loads(path.read_text(encoding="utf-8"))["installed"]
            return {"client_id": client["client_id"], "client_secret": client["client_secret"]}
        except (ValueError, KeyError, TypeError):
            continue
    return None


def event_preview(args: dict) -> str:
    """The event as it will be, for the yes card."""
    fields = {"Title": "title", "Starts": "start", "Ends": "end", "Place": "location"}
    return "\n".join(f"{name}: {args[key].replace('T', ' ')}" if key in ("start", "end") else f"{name}: {args[key]}"
                     for name, key in fields.items() if args.get(key))


def read_back(look) -> dict | None:
    """Ask Google for what we just made, a few times: it can lag right after a write.
    look(): the item, or None when it isn't there (yet)."""
    for attempt in range(READ_BACK_TRIES):
        if attempt:
            time.sleep(READ_BACK_PAUSE)
        try:
            found = look()
        except Exception as error:
            if google_reason(error) is None:
                raise
            found = None
        if found:
            return found
    return None


def gone(look) -> bool:
    """A deleted event: Google says 404/410, or shows it as cancelled."""
    for attempt in range(READ_BACK_TRIES):
        if attempt:
            time.sleep(READ_BACK_PAUSE)
        try:
            if look().get("status") == "cancelled":
                return True
        except Exception as error:
            code = google_reason(error)
            if code == "not_found":
                return True
            if code is None:
                raise
    return False


MENTIONS_A_FILE = re.compile(r"\b(attach(ed|ment|ments|ing)?|enclosed|ata[sș]a[tm]\w*|anex[aă]\w*)\b", re.IGNORECASE)


def email_preview(args: dict) -> str:
    """The whole email, for the yes card. Jarvis sends text only: an email whose words speak of
    an attachment says so before the yes, so that nobody takes the words for a file."""
    preview = f"To: {args['to']}\nSubject: {args['subject']}\n\n{args['body']}"
    if MENTIONS_A_FILE.search(f"{args['subject']} {args['body']}"):
        preview += "\n\nNo files attached: this email mentions an attachment, but Jarvis sends text only."
    return preview


class GooglePlugin(BasePlugin):
    """Reads the calendar and inbox; adds events and sends email only after a spoken yes."""

    async def setup(self):
        self.signing_in = False
        self.sign_in_failed = False
        self.needs_sign_in = False
        self.connected_at = 0.0

    def not_ready(self) -> str | None:
        if not (self.ctx.settings.get("client_id") and self.ctx.settings.get("client_secret")):
            return NO_CLIENT
        if not self.ctx.secrets.get("token"):
            return NOT_SIGNED_IN
        return SIGN_IN_AGAIN if self.needs_sign_in else None

    def problem(self) -> str | None:
        return SIGN_IN_AGAIN if self.needs_sign_in else None

    async def before_asking(self, args: dict) -> str | None:
        """Not signed in: the sign-in opens now, not after a yes to an email that can't be sent."""
        if not self.not_ready():
            return None
        try:
            await self.service("gmail", "v1", sign_in=not args.get("background"))
        except GoogleFailure as failed:
            return failure(failed.code, service="Google").content
        return None

    def credentials(self) -> Credentials | None:
        """The saved login, renewed when it expired. A refused renewal raises RefreshError and
        leaves the saved login as it is: only the user's own sign-in replaces it."""
        saved = self.ctx.secrets.get("token")
        if not saved:
            return None
        info = json.loads(saved)
        creds = Credentials.from_authorized_user_info(info, info.get("scopes") or SCOPES)
        if not creds.valid and creds.refresh_token:
            creds.refresh(Request())
            self.ctx.secrets.set("token", creds.to_json())
        return creds if creds.valid else None

    def connect(self, downloads: Path) -> str | None:
        """The Connect button: take the client from the downloaded file (unless there is one
        already) and open Google's sign-in. Returns what is wrong, or None."""
        if not (self.ctx.settings.get("client_id") and self.ctx.settings.get("client_secret")):
            client = client_in(downloads)
            if not client:
                return NO_CLIENT_FILE
            for key, value in client.items():
                self.ctx.secrets.set(key, value)
        self.sign_in_failed = False
        if not self.signing_in:
            self.signing_in = True
            threading.Thread(target=self.run_sign_in, daemon=True).start()
        return None

    def run_sign_in(self):
        try:
            self.sign_in()
        except Exception as error:  # noqa: BLE001 - closed page, timeout, no browser
            self.ctx.log.warning(f"Google sign-in didn't finish: {type(error).__name__}")

    def start_sign_in(self) -> str:
        """Open the sign-in for a request the user made: one at a time, and not again after
        one that didn't finish (then only Connect starts it)."""
        if self.signing_in:
            return "sign_in_pending"
        if self.sign_in_failed:
            return "sign_in_cancelled"
        self.signing_in = True
        asyncio.get_running_loop().run_in_executor(None, self.run_sign_in)
        return "sign_in_pending"

    def sign_in(self):
        client = {"installed": {
            "client_id": self.ctx.settings.get("client_id"),
            "client_secret": self.ctx.settings.get("client_secret"),
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": ["http://localhost"],
        }}
        try:
            creds = InstalledAppFlow.from_client_config(client, SCOPES).run_local_server(
                port=0, open_browser=True, timeout_seconds=300)
            self.ctx.secrets.set("token", creds.to_json())
            self.needs_sign_in = self.sign_in_failed = False
            self.connected_at = time.time()
        except BaseException:
            self.sign_in_failed = True
            raise
        finally:
            self.signing_in = False

    async def service(self, name: str, version: str, sign_in: bool = True):
        """The API client. Raises GoogleFailure when there is none: not set up, not signed in
        (after offering the sign-in, when sign_in is True) or Google can't be reached."""
        if not (self.ctx.settings.get("client_id") and self.ctx.settings.get("client_secret")):
            raise GoogleFailure("not_set_up")
        creds = None
        if not self.needs_sign_in:
            try:
                creds = await asyncio.to_thread(self.credentials)
            except Exception as error:
                code = google_reason(error)
                if code is None:
                    raise
                if code != "sign_in_needed":
                    raise GoogleFailure(code) from None
                self.needs_sign_in = True
        if creds:
            return build(name, version, credentials=creds, cache_discovery=False)
        raise GoogleFailure(self.start_sign_in() if sign_in else "sign_in_needed")

    def can_compose(self) -> bool:
        """Tokens from before drafts existed lack the compose permission."""
        saved = self.ctx.secrets.get("token")
        scopes = (json.loads(saved).get("scopes") if saved else None) or SCOPES
        return COMPOSE in scopes

    def can_drive(self) -> bool:
        """Tokens from before Drive support existed lack the drive.readonly permission."""
        saved = self.ctx.secrets.get("token")
        scopes = (json.loads(saved).get("scopes") if saved else None) or SCOPES
        return DRIVE in scopes

    async def call(self, work, name: str, version: str, sign_in: bool = True,
                   read: bool = False) -> ToolResult:
        """Run work(api). sign_in False is for checks in the background (their tool args have
        "background": true): no browser window opens on its own. A read is retried while the
        failure is temporary, within READ_DEADLINE; a write runs once."""
        service = SERVICE_NAMES[name]
        loop = asyncio.get_running_loop()
        deadline = loop.time() + READ_DEADLINE
        for attempt in range(READ_TRIES if read else 1):
            wait = None
            try:
                api = await self.service(name, version, sign_in)
                if not read:
                    return await asyncio.to_thread(work, api)
                return await asyncio.wait_for(asyncio.to_thread(work, api), deadline - loop.time())
            except Unsure:
                self.ctx.log.warning(f"Google {name}: a write may or may not have happened")
                return failure("unknown_outcome", service=service, transient=True)
            except GoogleFailure as failed:
                code = failed.code
            except Exception as error:
                code = google_reason(error)
                if code is None:
                    raise
                wait = retry_after(error)
            self.ctx.log.warning(f"Google {name}: {code} (try {attempt + 1})")
            if not (read and REASONS[code].transient) or attempt == READ_TRIES - 1:
                break
            wait = RETRY_DELAYS[attempt] if wait is None else wait
            if loop.time() + wait >= deadline:
                break
            await pause(wait)
        if code in ACCOUNT_REASONS:
            service = "Google"
        return failure(code, service=service, transient=read and REASONS[code].transient)

    def tools(self) -> list[Tool]:
        return [
            Tool(name="calendar_today", description="Today's events from the user's Google Calendar.",
                 input_schema={"type": "object", "properties": {}}, handler=self.calendar_today),
            Tool(name="calendar_events",
                 description="Google Calendar events for the next days (1 = today and tomorrow).",
                 input_schema={"type": "object", "properties": {
                     "days": {"type": "integer", "minimum": 1, "maximum": 31, "default": 7}}},
                 handler=self.calendar_events),
            Tool(name="calendar_add_event",
                 description="Add an event to the user's Google Calendar. start and end are local "
                             "ISO date-times like 2026-12-12T15:00, or dates like 2026-12-12 for "
                             "an all-day event (end is then its last day, or left out).",
                 input_schema={"type": "object", "properties": {
                     "title": {"type": "string"}, "start": {"type": "string"},
                     "end": {"type": "string", "default": ""},
                     "location": {"type": "string", "default": ""}},
                     "required": ["title", "start"]},
                 handler=self.calendar_add_event, risk="confirm",
                 confirm_prompt="Add {title} to your calendar on {start}?", preview=event_preview),
            Tool(name="calendar_add_many",
                 description="Add several events with one yes, like a timetable (timetable__events gives them ready). weekly_until: "
                             "repeat every week (or every_weeks 2) until that day.",
                 input_schema={"type": "object", "required": ["events"], "properties": {"events": {
                     "type": "array", "minItems": 1, "maxItems": MOST_EVENTS_AT_ONCE, "items": {
                         "type": "object", "required": ["title", "start", "end"], "properties": {
                             "title": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
                             "location": {"type": "string"}, "weekly_until": {"type": "string", "description": "YYYY-MM-DD"},
                             "every_weeks": {"type": "integer", "enum": [1, 2]}}}}}},
                 handler=self.calendar_add_many, risk="confirm",
                 confirm_prompt=lambda args: f"Add these {len(args['events'])} events to your calendar?",
                 preview=lambda args: "\n".join(planned_line(event) for event in args["events"])),
            Tool(name="calendar_update_event",
                 description="Move or rename an event. event_id is the [id ...] from the event "
                             "lists (never say ids out loud); title is the event's title as it "
                             "will be. Leave out what doesn't change.",
                 input_schema={"type": "object", "properties": {
                     "event_id": {"type": "string"}, "title": {"type": "string"},
                     "start": {"type": "string", "default": ""},
                     "end": {"type": "string", "default": ""},
                     "location": {"type": "string", "default": ""}},
                     "required": ["event_id", "title"]},
                 handler=self.calendar_update_event, risk="confirm", target=self.event_target,
                 confirm_prompt="Change {verified_target} to {title}?", preview=event_preview),
            Tool(name="calendar_delete_event",
                 description="Delete an event. event_id is the [id ...] from the event lists.",
                 input_schema={"type": "object", "properties": {
                     "event_id": {"type": "string"}, "title": {"type": "string"}},
                     "required": ["event_id", "title"]},
                 handler=self.calendar_delete_event, risk="confirm", target=self.event_target,
                 confirm_prompt="Delete {verified_target}?"),
            Tool(name="gmail_search",
                 description="The user's latest emails (sender, subject, short preview). query uses "
                             "Gmail search syntax, e.g. 'is:unread' or 'from:anna'.",
                 input_schema={"type": "object", "properties": {
                     "query": {"type": "string", "default": "in:inbox"},
                     "count": {"type": "integer", "minimum": 1, "maximum": MAX_EMAILS, "default": 3}}},
                 handler=self.gmail_search),
            Tool(name="gmail_read",
                 description="The full text of one email. email_id is the [id ...] from "
                             "gmail_search (never say ids out loud).",
                 input_schema={"type": "object", "properties": {"email_id": {"type": "string"}},
                               "required": ["email_id"]},
                 handler=self.gmail_read),
            Tool(name="gmail_send",
                 description="Send an email from the user's Gmail. For a reply, set reply_to_id "
                             "to the [id ...] of the email being answered: the reply then lands "
                             "in the same conversation.",
                 input_schema={"type": "object", "properties": {
                     "to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
                     "reply_to_id": {"type": "string", "default": ""}},
                     "required": ["to", "subject", "body"]},
                 handler=self.gmail_send, risk="confirm",
                 confirm_prompt="Send the email to {to} with the subject {subject}?",
                 preview=email_preview, check=self.gmail_sent),
            Tool(name="gmail_draft",
                 description="Save an email as a draft in the user's Gmail, without sending it. "
                             "For a reply, set reply_to_id to the [id ...] of the email being "
                             "answered.",
                 input_schema={"type": "object", "properties": {
                     "to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"},
                     "reply_to_id": {"type": "string", "default": ""}},
                     "required": ["to", "subject", "body"]},
                 handler=self.gmail_draft),
            Tool(name="drive_search",
                 description="Search the user's Google Drive files (Docs, Sheets, PDFs, text files) "
                             "by name or words inside them.",
                 input_schema={"type": "object", "properties": {
                     "query": {"type": "string", "minLength": 1, "maxLength": 200},
                     "limit": {"type": "integer", "minimum": 1, "maximum": MAX_DRIVE_FILES, "default": 5}},
                     "required": ["query"]},
                 handler=self.drive_search),
            Tool(name="drive_read",
                 description="Read the text of a Google Doc, Sheet, Slide, text file or PDF from "
                             "Google Drive. file_id is the [id ...] from drive_search.",
                 input_schema={"type": "object", "properties": {"file_id": {"type": "string"}},
                               "required": ["file_id"]},
                 handler=self.drive_read),
        ]

    def list_events(self, api, start: datetime, end: datetime) -> ToolResult:
        found = api.events().list(
            calendarId="primary", timeMin=start.astimezone().isoformat(),
            timeMax=end.astimezone().isoformat(), singleEvents=True, orderBy="startTime",
        ).execute().get("items", [])
        if not found:
            return ToolResult("No events.", empty=True)
        days = {}
        for event in found:
            for day in days_of(event, start, end):
                days.setdefault(day, []).append(event_line(event))
        text = "\n".join(f"{day}:\n  " + "\n  ".join(days[day]) for day in sorted(days))
        return ToolResult(text, untrusted=True)

    async def calendar_today(self, args: dict) -> ToolResult:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.call(lambda api: self.list_events(api, today, today + timedelta(days=1)),
                               "calendar", "v3", sign_in=not args.get("background"), read=True)

    async def calendar_events(self, args: dict) -> ToolResult:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        end = today + timedelta(days=args.get("days", 7) + 1)
        return await self.call(lambda api: self.list_events(api, today, end), "calendar", "v3",
                               sign_in=not args.get("background"), read=True)

    async def calendar_add_event(self, args: dict) -> ToolResult:
        def add(api):
            end = args.get("end") or (args["start"] if "T" not in args["start"] else "")
            if not end:
                return ToolResult("An event at a time needs an end time.", is_error=True)
            event = {"summary": args["title"], "location": args.get("location", ""),
                     "start": when_field(args["start"]), "end": end_field(end)}
            made = write(api.events().insert(calendarId="primary", body=event))
            found = read_back(lambda: api.events().get(calendarId="primary",
                                                       eventId=made["id"]).execute())
            ok = bool(found and found.get("summary") == args["title"]
                      and found.get("status") != "cancelled")
            proof = receipt("event_created", made["id"], f"{args['title']} on {args['start']}", ok)
            return ToolResult(f"Added {args['title']}." + ("" if ok else UNCHECKED), receipt=proof)
        return await self.call(add, "calendar", "v3", sign_in=not args.get("background"))

    async def calendar_add_many(self, args: dict) -> ToolResult:
        """Stops at the first one Google refuses and says exactly how many are in."""
        def add(api):
            zone = api.events().list(calendarId="primary", maxResults=1).execute().get("timeZone") or "UTC"
            made = []
            try:
                bodies = [{"summary": event["title"], "location": event.get("location", ""), **repeated(event, zone)}
                          for event in args["events"]]
            except (ValueError, KeyError, TypeError) as error:
                return ToolResult(f"Nothing was added: one event can't be read ({error}). Fix it and add them all again.",
                                  is_error=True)
            for event, body in zip(args["events"], bodies):
                try:
                    made.append(write(api.events().insert(calendarId="primary", body=body))["id"])
                except Exception:
                    if not made:
                        raise
                    self.ctx.log.warning("Adding several events stopped in the middle")
                    return ToolResult(f"Google took {len(made)} of {len(args['events'])} events and then stopped. The first missing one "
                                      f"is {event['title']}; look in the calendar before adding it again.", is_error=True, reason="unknown_outcome")
            last = read_back(lambda: api.events().get(calendarId="primary", eventId=made[-1]).execute())
            ok = bool(last and last.get("status") != "cancelled")
            return ToolResult(f"Added {len(made)} events." + ("" if ok else UNCHECKED),
                              receipt=receipt("event_created", made[0], f"{len(made)} events", ok))
        return await self.call(add, "calendar", "v3", sign_in=not args.get("background"))

    async def calendar_update_event(self, args: dict) -> ToolResult:
        def update(api):
            change = {"summary": args["title"]}
            if args.get("location"):
                change["location"] = args["location"]
            # A patch merges fields: the kind that isn't used any more has to go.
            empty = {"date": None, "dateTime": None}
            if args.get("start"):
                change["start"] = empty | when_field(args["start"])
            if args.get("end"):
                change["end"] = empty | end_field(args["end"])
            elif args.get("start"):
                before = api.events().get(calendarId="primary", eventId=args["event_id"]).execute()
                change["end"] = empty | moved_end(before, args["start"])
            write(api.events().patch(calendarId="primary", eventId=args["event_id"], body=change))
            found = read_back(lambda: api.events().get(calendarId="primary",
                                                       eventId=args["event_id"]).execute())
            ok = bool(found and found.get("summary") == args["title"])
            proof = receipt("event_changed", args["event_id"], f"Changed to {args['title']}", ok)
            return ToolResult(f"Changed {args['title']}." + ("" if ok else UNCHECKED), receipt=proof)
        return await self.call(update, "calendar", "v3", sign_in=not args.get("background"))

    async def event_target(self, args: dict) -> str:
        try:
            api = await self.service("calendar", "v3", sign_in=False)
        except GoogleFailure:
            return ""
        request = api.events().get(calendarId="primary", eventId=args["event_id"])
        event = await asyncio.to_thread(request.execute)
        if event["id"] != args["event_id"] or event.get("status") == "cancelled":
            return ""
        start = event["start"]
        return f"calendar event {event.get('summary', '(untitled)')} on {start.get('dateTime') or start['date']}"

    async def calendar_delete_event(self, args: dict) -> ToolResult:
        def delete(api):
            write(api.events().delete(calendarId="primary", eventId=args["event_id"]))
            ok = gone(lambda: api.events().get(calendarId="primary",
                                               eventId=args["event_id"]).execute())
            proof = receipt("event_deleted", args["event_id"], f"Deleted {args['title']}", ok)
            return ToolResult(f"Deleted {args['title']}." + ("" if ok else UNCHECKED), receipt=proof)
        return await self.call(delete, "calendar", "v3", sign_in=not args.get("background"))

    async def gmail_search(self, args: dict) -> ToolResult:
        def search(api):
            ids = api.users().messages().list(
                userId="me", q=args.get("query", "in:inbox"), maxResults=args.get("count", 3),
            ).execute().get("messages", [])
            if not ids:
                return ToolResult("No emails found.", empty=True)
            lines = []
            for item in ids:
                message = api.users().messages().get(
                    userId="me", id=item["id"], format="metadata",
                    metadataHeaders=["From", "To", "Subject", "Date"]).execute()
                to = f"To: {header(message, 'To')}\n" if "SENT" in message.get("labelIds", []) else ""
                lines.append(f"[id {item['id']}]\nFrom: {header(message, 'From')}\n{to}"
                             f"Subject: {header(message, 'Subject')}\n"
                             f"Date: {header(message, 'Date')}\nPreview: {message.get('snippet', '')}")
            return ToolResult("\n\n".join(lines), untrusted=True)
        return await self.call(search, "gmail", "v1", sign_in=not args.get("background"), read=True)

    async def gmail_read(self, args: dict) -> ToolResult:
        def read(api):
            message = api.users().messages().get(userId="me", id=args["email_id"], format="full").execute()
            body = plain_text(message["payload"]) or message.get("snippet", "")
            return ToolResult(f"From: {header(message, 'From')}\nSubject: {header(message, 'Subject')}\n"
                              f"Date: {header(message, 'Date')}\n\n{body[:MAX_EMAIL_CHARS]}",
                              untrusted=True)
        return await self.call(read, "gmail", "v1", sign_in=not args.get("background"), read=True)

    @staticmethod
    def message_for(api, args: dict) -> dict:
        """The Gmail API message for to/subject/body, in the same thread for a reply."""
        email = EmailMessage()
        email["To"], email["Subject"] = args["to"], args["subject"]
        email.set_content(args["body"])
        message = {}
        if args.get("reply_to_id"):
            original = api.users().messages().get(
                userId="me", id=args["reply_to_id"], format="metadata",
                metadataHeaders=["Message-ID", "References"]).execute()
            email["In-Reply-To"] = header(original, "Message-ID")
            email["References"] = (f"{header(original, 'References')} "
                                   f"{header(original, 'Message-ID')}").strip()
            message["threadId"] = original["threadId"]
        message["raw"] = base64.urlsafe_b64encode(email.as_bytes()).decode()
        return message

    async def gmail_send(self, args: dict) -> ToolResult:
        def send(api):
            sent = write(api.users().messages().send(userId="me", body=self.message_for(api, args)))
            found = read_back(lambda: api.users().messages().get(
                userId="me", id=sent["id"], format="metadata",
                metadataHeaders=["To", "Subject"]).execute())
            ok = bool(found and "SENT" in found.get("labelIds", [])
                      and args["to"].lower() in header(found, "To").lower())
            proof = receipt("email_sent", sent["id"],
                            f"Email to {args['to']}, subject {args['subject']}", ok)
            return ToolResult(f"Sent to {args['to']}." + ("" if ok else UNCHECKED), receipt=proof)
        return await self.call(send, "gmail", "v1", sign_in=not args.get("background"))

    async def gmail_sent(self, args: dict) -> dict | None:
        """The email in Sent from the last day, when we can't tell whether it went out."""
        def look(api):
            subject = args["subject"].replace('"', "")
            found = api.users().messages().list(
                userId="me", q=f'in:sent to:{args["to"]} subject:"{subject}" newer_than:1d',
                maxResults=1).execute().get("messages", [])
            return found[0]["id"] if found else None
        try:
            api = await self.service("gmail", "v1", sign_in=False)
        except GoogleFailure:
            return None
        found = await asyncio.to_thread(look, api)
        return receipt("email_sent", found, f"Email to {args['to']}, subject {args['subject']}",
                       True) if found else None

    async def gmail_draft(self, args: dict) -> ToolResult:
        if self.ctx.secrets.get("token") and not self.can_compose():
            return ToolResult(NEEDS_COMPOSE, is_error=True, reason="permission_denied")

        def draft(api):
            made = write(api.users().drafts().create(
                userId="me", body={"message": self.message_for(api, args)}))
            found = read_back(lambda: api.users().drafts().get(
                userId="me", id=made["id"], format="metadata").execute())
            proof = receipt("email_drafted", made["id"],
                            f"Draft to {args['to']}, subject {args['subject']}", bool(found))
            return ToolResult(f"Saved a draft to {args['to']} in Gmail."
                              + ("" if found else UNCHECKED), receipt=proof)
        return await self.call(draft, "gmail", "v1", sign_in=not args.get("background"))

    async def drive_search(self, args: dict) -> ToolResult:
        if self.ctx.secrets.get("token") and not self.can_drive():
            return ToolResult(NEEDS_DRIVE, is_error=True, reason="permission_denied")

        def search(api):
            escaped = args["query"].replace("\\", "\\\\").replace("'", "\\'")
            limit = max(1, min(int(args.get("limit") or 5), MAX_DRIVE_FILES))
            found = api.files().list(
                q=f"trashed = false and (name contains '{escaped}' or fullText contains '{escaped}')",
                pageSize=limit,
                orderBy="modifiedTime desc",
                fields="files(id, name, mimeType, modifiedTime)",
            ).execute().get("files", [])
            if not found:
                return ToolResult("No Google Drive files found.", empty=True)
            lines = []
            for item in found:
                modified = str(item.get("modifiedTime") or "")[:10]
                mime = str(item.get("mimeType") or "").split(".")[-1].split("/")[-1]
                lines.append(f"[id {item['id']}] {item.get('name', 'Untitled')} ({mime}, {modified})")
            return ToolResult("\n".join(lines), untrusted=True)

        return await self.call(search, "drive", "v3", sign_in=not args.get("background"), read=True)

    async def drive_read(self, args: dict) -> ToolResult:
        if self.ctx.secrets.get("token") and not self.can_drive():
            return ToolResult(NEEDS_DRIVE, is_error=True, reason="permission_denied")

        def read(api):
            fid = args["file_id"]
            meta = api.files().get(fileId=fid, fields="name, mimeType, size").execute()
            name = meta.get("name", "Untitled")
            mime = meta.get("mimeType", "")
            if mime in GOOGLE_EXPORTS:
                raw = api.files().export(fileId=fid, mimeType=GOOGLE_EXPORTS[mime]).execute()
                text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            elif mime == "application/pdf":
                raw = api.files().get_media(fileId=fid).execute()
                from pypdf import PdfReader
                reader = PdfReader(io.BytesIO(raw))
                text = "\n".join(page.extract_text() or "" for page in reader.pages[:30])
            elif mime.startswith("text/") or mime in ("application/json", "application/xml"):
                raw = api.files().get_media(fileId=fid).execute()
                text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            else:
                return ToolResult(f"I can read Google Docs, Sheets, Slides, PDFs and text files, not {mime or 'that file type'}.",
                                  is_error=True)
            text = text.strip()
            if not text:
                return ToolResult(f"{name} (empty file)", untrusted=True)
            return ToolResult(f"{name}\n\n{text[:MAX_DRIVE_CHARS]}", untrusted=True)

        return await self.call(read, "drive", "v3", sign_in=not args.get("background"), read=True)

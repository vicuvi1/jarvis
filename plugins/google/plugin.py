"""Google Calendar and Gmail through Google's official API client.

The first time a tool runs, Jarvis opens Google's sign-in page in the browser. The login
token is kept in Windows Credential Manager and renewed automatically after that.
"""
import asyncio
import base64
import json
import threading
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from core.plugin import BasePlugin, Tool, ToolResult

SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]
NO_CLIENT = ("Google isn't set up yet. Add the OAuth client ID and secret in Jarvis settings, "
             "under the google plugin.")
CLIENT_FILES = "client_secret*.json"
NO_CLIENT_FILE = "I can't find the file in your Downloads folder. Its name starts with client_secret."
SIGN_IN_STARTED = "I opened Google sign-in in your browser. Finish it there, then ask me again."
NOT_SIGNED_IN = "Not signed in to Google."
MAX_EMAILS = 10
MAX_EMAIL_CHARS = 4000


def event_line(event: dict) -> str:
    start = event["start"].get("dateTime") or event["start"].get("date")
    when = "all day" if "date" in event["start"] else datetime.fromisoformat(start).strftime("%H:%M")
    where = f" at {event['location']}" if event.get("location") else ""
    ident = f" [id {event['id']}]" if event.get("id") else ""
    return f"{when}: {event.get('summary', '(no title)')}{where}{ident}"


def when_field(value: str) -> dict:
    """"2026-12-12" is an all-day date; "2026-12-12T15:00" a local time."""
    if "T" not in value:
        return {"date": value}
    return {"dateTime": datetime.fromisoformat(value).astimezone().isoformat()}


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


def email_preview(args: dict) -> str:
    """The whole email, for the yes card."""
    return f"To: {args['to']}\nSubject: {args['subject']}\n\n{args['body']}"


class GooglePlugin(BasePlugin):
    """Reads the calendar and inbox; adds events and sends email only after a spoken yes."""

    async def setup(self):
        self.signing_in = False

    def not_ready(self) -> str | None:
        if not (self.ctx.settings.get("client_id") and self.ctx.settings.get("client_secret")):
            return NO_CLIENT
        return None if self.ctx.secrets.get("token") else NOT_SIGNED_IN

    def credentials(self) -> Credentials | None:
        saved = self.ctx.secrets.get("token")
        if not saved:
            return None
        creds = Credentials.from_authorized_user_info(json.loads(saved), SCOPES)
        if not creds.valid and creds.refresh_token:
            try:
                creds.refresh(Request())
            except RefreshError:
                self.ctx.secrets.delete("token")
                return None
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
        if not self.signing_in:
            self.signing_in = True
            threading.Thread(target=self.sign_in, daemon=True).start()
        return None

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
        finally:
            self.signing_in = False

    async def service(self, name: str, version: str, sign_in: bool = True):
        """The API client, or None when not signed in (after starting the browser sign-in,
        unless sign_in is False)."""
        if not (self.ctx.settings.get("client_id") and self.ctx.settings.get("client_secret")):
            raise PermissionError(NO_CLIENT)
        creds = await asyncio.to_thread(self.credentials)
        if creds:
            return build(name, version, credentials=creds, cache_discovery=False)
        if sign_in and not self.signing_in:
            self.signing_in = True
            asyncio.get_running_loop().run_in_executor(None, self.sign_in)
        return None

    async def call(self, work, name: str, version: str, sign_in: bool = True) -> ToolResult:
        """Run work(api). sign_in False is for plugins checking in the background (their
        tool args have "background": true): no browser window opens on its own."""
        try:
            api = await self.service(name, version, sign_in)
            if api is None:
                return ToolResult(SIGN_IN_STARTED if sign_in else NOT_SIGNED_IN,
                                  is_error=not sign_in)
            return await asyncio.to_thread(work, api)
        except PermissionError as error:
            return ToolResult(str(error), is_error=True)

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
                             "an all-day event (end may then be left out).",
                 input_schema={"type": "object", "properties": {
                     "title": {"type": "string"}, "start": {"type": "string"},
                     "end": {"type": "string", "default": ""},
                     "location": {"type": "string", "default": ""}},
                     "required": ["title", "start"]},
                 handler=self.calendar_add_event, risk="confirm",
                 confirm_prompt="Add {title} to your calendar on {start}?", preview=event_preview),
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
                 preview=email_preview),
        ]

    def list_events(self, api, start: datetime, end: datetime) -> ToolResult:
        found = api.events().list(
            calendarId="primary", timeMin=start.astimezone().isoformat(),
            timeMax=end.astimezone().isoformat(), singleEvents=True, orderBy="startTime",
        ).execute().get("items", [])
        if not found:
            return ToolResult("No events.")
        days = {}
        for event in found:
            day = (event["start"].get("dateTime") or event["start"]["date"])[:10]
            days.setdefault(day, []).append(event_line(event))
        text = "\n".join(f"{day}:\n  " + "\n  ".join(lines) for day, lines in days.items())
        return ToolResult(text, untrusted=True)

    async def calendar_today(self, args: dict) -> ToolResult:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        return await self.call(lambda api: self.list_events(api, today, today + timedelta(days=1)),
                               "calendar", "v3", sign_in=not args.get("background"))

    async def calendar_events(self, args: dict) -> ToolResult:
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        end = today + timedelta(days=args.get("days", 7) + 1)
        return await self.call(lambda api: self.list_events(api, today, end), "calendar", "v3",
                               sign_in=not args.get("background"))

    async def calendar_add_event(self, args: dict) -> ToolResult:
        def add(api):
            end = args.get("end") or (next_day(args["start"]) if "T" not in args["start"] else "")
            if not end:
                return ToolResult("An event at a time needs an end time.", is_error=True)
            event = {"summary": args["title"], "location": args.get("location", ""),
                     "start": when_field(args["start"]), "end": when_field(end)}
            api.events().insert(calendarId="primary", body=event).execute()
            return ToolResult(f"Added {args['title']}.")
        return await self.call(add, "calendar", "v3")

    async def calendar_update_event(self, args: dict) -> ToolResult:
        def update(api):
            change = {"summary": args["title"]}
            if args.get("location"):
                change["location"] = args["location"]
            if args.get("start"):
                change["start"] = when_field(args["start"])
            if args.get("end"):
                change["end"] = when_field(args["end"])
            api.events().patch(calendarId="primary", eventId=args["event_id"], body=change).execute()
            return ToolResult(f"Changed {args['title']}.")
        return await self.call(update, "calendar", "v3")

    async def event_target(self, args: dict) -> str:
        api = await self.service("calendar", "v3", sign_in=False)
        if not api:
            return ""
        request = api.events().get(calendarId="primary", eventId=args["event_id"])
        event = await asyncio.to_thread(request.execute)
        if event["id"] != args["event_id"] or event.get("status") == "cancelled":
            return ""
        start = event["start"]
        return f"calendar event {event.get('summary', '(untitled)')} on {start.get('dateTime') or start['date']}"

    async def calendar_delete_event(self, args: dict) -> ToolResult:
        def delete(api):
            api.events().delete(calendarId="primary", eventId=args["event_id"]).execute()
            return ToolResult(f"Deleted {args['title']}.")
        return await self.call(delete, "calendar", "v3")

    async def gmail_search(self, args: dict) -> ToolResult:
        def search(api):
            ids = api.users().messages().list(
                userId="me", q=args.get("query", "in:inbox"), maxResults=args.get("count", 3),
            ).execute().get("messages", [])
            if not ids:
                return ToolResult("No emails found.")
            lines = []
            for item in ids:
                message = api.users().messages().get(
                    userId="me", id=item["id"], format="metadata",
                    metadataHeaders=["From", "Subject", "Date"]).execute()
                lines.append(f"[id {item['id']}]\nFrom: {header(message, 'From')}\n"
                             f"Subject: {header(message, 'Subject')}\n"
                             f"Date: {header(message, 'Date')}\nPreview: {message.get('snippet', '')}")
            return ToolResult("\n\n".join(lines), untrusted=True)
        return await self.call(search, "gmail", "v1", sign_in=not args.get("background"))

    async def gmail_read(self, args: dict) -> ToolResult:
        def read(api):
            message = api.users().messages().get(userId="me", id=args["email_id"], format="full").execute()
            body = plain_text(message["payload"]) or message.get("snippet", "")
            return ToolResult(f"From: {header(message, 'From')}\nSubject: {header(message, 'Subject')}\n"
                              f"Date: {header(message, 'Date')}\n\n{body[:MAX_EMAIL_CHARS]}",
                              untrusted=True)
        return await self.call(read, "gmail", "v1", sign_in=not args.get("background"))

    async def gmail_send(self, args: dict) -> ToolResult:
        def send(api):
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
            api.users().messages().send(userId="me", body=message).execute()
            return ToolResult(f"Sent to {args['to']}.")
        return await self.call(send, "gmail", "v1")

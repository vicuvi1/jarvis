"""Telegram messages through the user's own bot (the official Bot API).

A bot can only write to people who started a chat with it. Jarvis writes only to the contacts
the user listed in settings (name=chat id), so a stranger who messages the bot and calls
himself "Ana" never becomes "Ana". Incoming messages are data from outside: always untrusted.

Talking to Jarvis from the phone: when the user enters their own chat id, what that one chat
writes to the bot is a question to Jarvis (bus topic "ask"), and the answer (bus topic "reply")
is sent back to it. Telegram tells the bot who wrote, so nobody else can ask. A "yes" is never
taken from Telegram: actions that need one are confirmed at the PC (or in the companion app).
Every question gets its own request id; only the reply with that id goes back to the chat, so
a question asked at the PC meanwhile never ends up on the phone. A picture or video Jarvis
makes (bus topic "show_media") goes to the chat only when the phone asked for it. Voice notes
are transcribed on the PC. /tasks and /waiting list jobs and approvals. Telegram is not
end-to-end encrypted.
"""
import asyncio
import hmac
import html
import io
import os
import re
import time
from pathlib import Path, PureWindowsPath

import httpx

from brain.confirm import is_yes
from core.approvals import new_id, phone_may_answer
from core.late import LATE_SECS, only_asks
from core.loops import spawn
from core.plugin import BasePlugin, Tool, ToolResult, as_data
from core.replies import split_reply
from voice.phone_tts import speak_ogg_opus
from voice.voice_note import words

API = "https://api.telegram.org"
POLL_SECS = 300
KEEP_MESSAGES = 200
MAX_TEXT = 1000
OWNER_MAX_TEXT = 4000
TYPING_REFRESH_SECS = 4.0
NO_TOKEN = "Telegram isn't set up: enter the bot token in Jarvis settings."
NO_OWNER = "Set your chat id in Telegram settings first so Jarvis knows which chat is yours."
WAIT_FOR_MESSAGES_SECS = 25
WAIT_FOR_REPLY_SECS = 120
RETRY_SECS = 15
TELEGRAM_LIMIT = 4000
NO_REPLY = "Jarvis didn't answer."
STILL_WORKING = "Jarvis is still busy with it; the answer will come here when it's ready."
YES_AT_PC = "A yes only counts at the PC (or in the companion app): say it or press Yes there."
PRIVATE_CHAT = "Private chat is on at the PC, so Telegram commands are paused."
TOO_LATE = ("I was off when you sent this ({when}), so I haven't done it: “{text}”\n"
            "Send it again if you still want it.")
ABOUT_THE_FILE = "Summarize or help with the attached file."
# These only show something; the others open, send or approve.
SHOWS = frozenset({"/help", "/pc", "/phone", "/tasks", "/waiting"})
KEEP_ASKED_SECS = 30 * 60
REFUSED_TIMES = 3
TOKEN_REFUSED = ("Telegram refused the bot token three times in a row. Check it in Jarvis "
                 "settings (from @BotFather), then turn the plugin off and on.")
VOICE_LIMIT = 10_000_000
NOT_HEARD = "I couldn't make out any words in that voice message."
PHOTO_LIMIT = 10_000_000
DOC_LIMIT = 10_000_000
DOC_MAX_CHARS = 6000
UPLOAD_LIMIT = 50_000_000
UPLOAD_SECS = 180
MAX_WRONG_PINS = 5
PIN_LOCKOUT_SECS = 15 * 60
VALID_PIN = re.compile(r"^\d{4,6}$")
PIN_COMMANDS = frozenset({"/approve", "/deny", "/screen"})
HOME_FOLDERS = ("Documents", "Downloads", "Desktop")
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
DOC_TEXT_EXTS = {
    ".txt", ".md", ".csv", ".json", ".log", ".py", ".js", ".ts", ".tsx", ".jsx",
    ".html", ".htm", ".xml", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sh", ".sql",
}
SEND_FILE_KINDS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".bmp",
    ".pdf", ".txt", ".md", ".csv", ".docx", ".doc", ".xlsx", ".xls",
    ".pptx", ".ppt", ".odt", ".epub", ".rtf",
    ".mp3", ".m4a", ".wav", ".ogg", ".flac",
    ".mp4", ".mov", ".webm", ".mkv", ".zip",
}
HELP_TEXT = (
    "Jarvis Telegram commands:\n"
    "• /call — open a live hands-free voice call with Jarvis\n"
    "• /voice [on|off|auto] — voice-note replies in Jarvis's voice\n"
    "• /pc — live PC health (CPU, RAM, disk, battery, top apps)\n"
    "• /phone — live phone status (battery, charging, network, place)\n"
    "• /screen <pin> — screenshot of your PC (requires Approval PIN)\n"
    "• /file [<pin>] <name> — find and send a file from Documents/Downloads/Desktop\n"
    "• /tasks — list background jobs\n"
    "• /waiting — list pending approvals with their IDs\n"
    "• /approve <id> <pin> — approve a safe background action\n"
    "• /deny <id> <pin> — decline a pending action"
)

_CODE_FENCE = re.compile(r"```(?:[a-zA-Z0-9_+-]+)?\n?(.*?)```", re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_MD_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)")
_MD_BOLD = re.compile(r"\*\*([^\n*]+?)\*\*|__([^\n_]+?)__")
_MD_ITALIC = re.compile(r"(?<!\w)\*([^\n*]+?)\*(?!\w)")


def markdown_to_telegram_html(text: str) -> tuple[str, bool]:
    """Convert common Markdown to Telegram HTML safely. Returns (output, has_markup).
    When no Markdown constructs are present, returns (original_text, False) unchanged."""
    if not text:
        return text, False
    slots: list[str] = []
    has_markup = False

    def stash(snippet: str) -> str:
        nonlocal has_markup
        has_markup = True
        idx = len(slots)
        slots.append(snippet)
        return f"\x00TGSLOT{idx}\x00"

    work = _CODE_FENCE.sub(lambda m: stash(f"<pre>{html.escape(m.group(1).strip(), quote=False)}</pre>"), text)
    work = _INLINE_CODE.sub(lambda m: stash(f"<code>{html.escape(m.group(1), quote=False)}</code>"), work)
    work = _MD_LINK.sub(
        lambda m: stash(f'<a href="{html.escape(m.group(2), quote=True)}">{html.escape(m.group(1), quote=False)}</a>'),
        work,
    )
    escaped = html.escape(work, quote=False)
    bolded = _MD_BOLD.sub(lambda m: f"<b>{m.group(1) or m.group(2)}</b>", escaped)
    if bolded != escaped:
        has_markup = True
    italicized = _MD_ITALIC.sub(r"<i>\1</i>", bolded)
    if italicized != bolded:
        has_markup = True
    if not has_markup:
        return text, False
    for idx, snippet in enumerate(slots):
        italicized = italicized.replace(f"\x00TGSLOT{idx}\x00", snippet)
    return italicized, True


def _extract_document_text(filename: str, data: bytes) -> str:
    """Extract readable text from an uploaded PDF or plain-text/code document."""
    ext = Path(filename or "").suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        parts: list[str] = []
        total = 0
        for page in reader.pages[:20]:
            chunk = (page.extract_text() or "").strip()
            if chunk:
                parts.append(chunk)
                total += len(chunk)
                if total >= DOC_MAX_CHARS:
                    break
        return "\n\n".join(parts)[:DOC_MAX_CHARS]
    if ext in DOC_TEXT_EXTS:
        return data.decode("utf-8", errors="replace")[:DOC_MAX_CHARS]
    return ""


def is_photo(document: dict | None) -> bool:
    return Path(str((document or {}).get("file_name") or "")).suffix.lower() in PHOTO_EXTS


def _quoted_reply(message: dict) -> str:
    """Short snippet of the Telegram message being replied to, if any."""
    replied = message.get("reply_to_message")
    if not isinstance(replied, dict):
        return ""
    body = (replied.get("text") or replied.get("caption") or "").strip()
    if not body:
        return ""
    return " ".join(body.split())[:400]


def checked(response: httpx.Response) -> dict:
    answer = response.json()
    if not answer.get("ok"):
        raise RuntimeError(f"Telegram said: {answer.get('description', response.status_code)}")
    return answer


def first_words(text: str, count: int = 6) -> str:
    said = text.split()
    return " ".join(said[:count]) + ("…" if len(said) > count else "")


def too_late(text: str, sent: float) -> str:
    """What the user hears about a command that arrived long after it was sent. A slash command can hold
    the PIN, so only its name is repeated."""
    text = text.split()[0] if text.startswith("/") else text
    then = time.localtime(sent)
    when = time.strftime("%H:%M" if then[:3] == time.localtime()[:3] else "%d.%m. %H:%M", then)
    return TOO_LATE.format(when=when, text=text if len(text) <= 200 else text[:199].rstrip() + "…")


def refused(error: Exception) -> bool:
    """The token is wrong or revoked (not a network problem)."""
    text = str(error)
    return "Unauthorized" in text or "Not Found" in text


def parse_chat_id(text) -> int | None:
    text = str(text or "").strip()
    return int(text) if text.lstrip("-").isdigit() else None


def for_the_chat(reply: str) -> str:
    """The spoken and the written part together, without the --- line between them."""
    spoken, written = split_reply(reply)
    return "\n\n".join(part.strip() for part in (spoken, written or "") if part.strip())


def pieces(text: str) -> list[str]:
    """Telegram takes at most 4096 characters per message."""
    return [text[i:i + TELEGRAM_LIMIT] for i in range(0, len(text), TELEGRAM_LIMIT)] or [""]


def parse_contacts(text: str) -> dict[str, int]:
    """ "Ana=123, Mom=456" -> {"ana": 123, "mom": 456}. Entries that aren't name=number are
    left out."""
    contacts = {}
    for entry in text.split(","):
        name, _, chat_id = entry.partition("=")
        name, chat_id = name.strip().lower(), chat_id.strip()
        if name and chat_id.lstrip("-").isdigit():
            contacts[name] = int(chat_id)
    return contacts


def allowed_pc_folders() -> list[Path]:
    """Documents, Downloads, and Desktop (including OneDrive copies if present)."""
    bases = [Path.home()]
    if os.environ.get("OneDrive"):
        bases.append(Path(os.environ["OneDrive"]))
    return [base / name for base in bases for name in HOME_FOLDERS if (base / name).is_dir()]


def allowed_owner_file(raw_path: str, folders: list[Path] | None = None) -> Path | None:
    """Verify a path is a non-hidden safe document/media file inside the user's PC folders."""
    try:
        real = Path(raw_path).expanduser().resolve()
    except OSError:
        return None
    if not real.is_file() or real.suffix.lower() not in SEND_FILE_KINDS:
        return None
    roots = folders if folders is not None else allowed_pc_folders()
    for folder in roots:
        try:
            rel = real.relative_to(folder.resolve())
        except (ValueError, OSError):
            continue
        if any(part.startswith(".") for part in rel.parts):
            return None
        return real
    return None


def file_preview(args: dict) -> str:
    """The yes card shows the whole path: two files can have the same name."""
    return "\n".join(part for part in (args.get("path"), args.get("caption")) if part)


class TelegramPlugin(BasePlugin):
    """Sends a message to a listed contact (after a yes), reads what people wrote, and lets
    the user talk to Jarvis from their own Telegram (by text or voice) with live PC access."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS messages (update_id INTEGER PRIMARY KEY, "
            "chat_id INTEGER, sender TEXT, text TEXT, ts REAL, unread INTEGER DEFAULT 1)")
        if self.owner() is not None:
            # The owner's own words were kept here once, "/approve <id> <pin>" among them.
            self.ctx.store.execute("PRAGMA secure_delete = ON")
            self.ctx.store.execute("UPDATE messages SET text = '' WHERE chat_id = ? AND unread = 0 "
                                   "AND text != ''", (self.owner(),))
        # request id -> {"question", "future", "at", "late", "voice"}: questions this chat asked.
        self.questions: dict[str, dict] = {}
        self.approvals: list[dict] = []
        self.refused = ""
        self.voice_mode: str | None = None
        self.wrong_pins = 0
        self.pin_locked_until = 0.0
        self._voice_tasks: set[asyncio.Task] = set()
        self.unsubscribe = [
            self.ctx.bus.subscribe("reply", self.on_reply, background=True),
            self.ctx.bus.subscribe("phone", self.to_my_phone, background=True),
            self.ctx.bus.subscribe("phone_rings", self.on_ring),
            self.ctx.bus.subscribe("show_media", self.media_to_my_phone, background=True),
            self.ctx.bus.subscribe("approvals", self.on_approvals),
        ]
        self.task = asyncio.create_task(self.poll()) if self.token() else None

    async def teardown(self):
        for unsubscribe in self.unsubscribe:
            unsubscribe()
        if self.task:
            self.task.cancel()
        for task in list(self._voice_tasks):
            task.cancel()
        self._voice_tasks.clear()

    def not_ready(self) -> str | None:
        return self.refused or (None if self.token() else NO_TOKEN)

    def problem(self) -> str | None:
        return self.refused or None

    async def on_approvals(self, approvals: list[dict]):
        self.approvals = approvals

    async def on_settings_changed(self, key: str, value):
        if key == "bot_token" or (key == "owner_chat_id" and self.task):
            self.refused = ""
            if self.task:
                self.task.cancel()
            self.task = asyncio.create_task(self.poll()) if self.token() else None
        elif key == "approval_pin":
            self.wrong_pins = 0
            self.pin_locked_until = 0.0

    def owner(self) -> int | None:
        return parse_chat_id(self.ctx.settings.get("owner_chat_id"))

    def token(self) -> str:
        return (self.ctx.settings.get("bot_token") or "").strip()

    def approval_pin(self) -> str:
        pin = (self.ctx.settings.get("approval_pin") or "").strip()
        return pin if VALID_PIN.match(pin) else ""

    def contacts(self) -> dict[str, int]:
        return parse_contacts(self.ctx.settings.get("contacts") or "")

    def wants_voice_reply(self, from_voice: bool) -> bool:
        mode = self.voice_mode or str(self.ctx.settings.get("voice_replies") or "auto").lower()
        if mode == "always":
            return True
        if mode == "off":
            return False
        return from_voice

    def tools(self) -> list[Tool]:
        if not self.token():
            return []
        return [
            Tool(name="send",
                 description="Send a Telegram message to one of the user's contacts, by the "
                             "contact's name (\"tell Ana I'm ten minutes late\"). The user "
                             "hears the recipient and the whole text and must say yes.",
                 input_schema={"type": "object",
                               "properties": {"to": {"type": "string"},
                                              "text": {"type": "string"}},
                               "required": ["to", "text"]},
                 handler=self.send, risk="confirm", check_first=self.cannot_send,
                 confirm_prompt="Send this to {to} on Telegram: {text}?"),
            Tool(name="read",
                 description="Read the Telegram messages people sent to the user's bot since "
                             "the last time this was called.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.read),
            Tool(name="send_file_to_me",
                 description="Send a document or photo from the user's PC (Documents, Downloads, "
                             "or Desktop) directly to the user's own Telegram chat (\"send me my "
                             "tax PDF on Telegram\"). Only ever sends to the owner's own chat, "
                             "never to contacts. Find the path with files__find first. The user "
                             "hears the file's name and must say yes.",
                 input_schema={"type": "object",
                               "properties": {
                                   "path": {"type": "string",
                                            "description": "Full path from files__find"},
                                   "caption": {"type": "string",
                                               "description": "Optional short note"}},
                               "required": ["path"]},
                 handler=self.send_file_to_me, risk="confirm", check_first=self.cannot_send_file,
                 confirm_prompt=lambda args: f"Send {PureWindowsPath(args['path']).name} to your Telegram?",
                 preview=file_preview),
        ]

    async def call(self, method: str, body: dict) -> dict:
        """One Bot API call. The token is part of the address, so errors raised here never
        include the address (they end up in the log and in Claude's context)."""
        async with httpx.AsyncClient(timeout=15 + body.get("timeout", 0)) as client:
            try:
                response = await client.post(f"{API}/bot{self.token()}/{method}", json=body)
            except httpx.TransportError as error:
                raise httpx.TransportError(type(error).__name__) from None
        return checked(response)

    async def test_connection(self) -> str | None:
        problem = self.not_ready() or self.problem()
        if not problem:
            await self.call("getMe", {})
        return problem

    async def upload(self, method: str, field: str, path: Path, body: dict) -> dict:
        """One Bot API call that sends a file. Errors never include the address (see call)."""
        async with httpx.AsyncClient(timeout=UPLOAD_SECS) as client:
            try:
                with path.open("rb") as file:
                    response = await client.post(f"{API}/bot{self.token()}/{method}",
                                                 data=body, files={field: (path.name, file)})
            except httpx.TransportError as error:
                raise httpx.TransportError(type(error).__name__) from None
        return checked(response)

    async def upload_bytes(self, method: str, field: str, filename: str, data: bytes,
                           body: dict, content_type: str = "application/octet-stream") -> dict:
        """One Bot API call that uploads in-memory bytes (voice note or screenshot). Token-safe."""
        async with httpx.AsyncClient(timeout=UPLOAD_SECS) as client:
            try:
                response = await client.post(
                    f"{API}/bot{self.token()}/{method}",
                    data=body,
                    files={field: (filename, data, content_type)},
                )
            except httpx.TransportError as error:
                raise httpx.TransportError(type(error).__name__) from None
        return checked(response)

    def cannot_send(self, args: dict) -> str | None:
        """Before the question and again before sending: the bot, the contact and the text."""
        if not self.token():
            return NO_TOKEN
        contacts = self.contacts()
        if contacts.get(args["to"].strip().lower()) is None:
            known = ", ".join(contacts) or "none yet"
            return (f"Not sent: {args['to']!r} is not in the Telegram contacts in "
                    f"Jarvis settings. Contacts: {known}.")
        if not 0 < len(args["text"].strip()) <= MAX_TEXT:
            return f"Not sent: the text must be 1 to {MAX_TEXT} characters."
        return None

    async def send(self, args: dict) -> ToolResult:
        if problem := self.cannot_send(args):
            return ToolResult(problem, is_error=True)
        chat_id = self.contacts()[args["to"].strip().lower()]
        text = args["text"].strip()
        try:
            await self.call("sendMessage", {"chat_id": chat_id, "text": text})
        except RuntimeError as error:
            return ToolResult(f"Not sent. {error}", is_error=True)
        return ToolResult(f"Telegram accepted the message to {args['to']}.")

    def cannot_send_file(self, args: dict) -> str | None:
        """Before the question and again before sending: the bot, whose chat, and the file."""
        if not self.token():
            return NO_TOKEN
        if self.owner() is None:
            return NO_OWNER
        if self.ctx.is_private():
            return PRIVATE_CHAT
        if not allowed_owner_file(args.get("path") or ""):
            return ("File not sent: only non-hidden documents and media inside Documents, "
                    "Downloads, or Desktop can be sent to your Telegram.")
        return None

    async def send_file_to_me(self, args: dict) -> ToolResult:
        """Send an allowed PC document/media file directly to the owner's own Telegram chat."""
        if problem := self.cannot_send_file(args):
            return ToolResult(problem, is_error=True)
        owner, path = self.owner(), allowed_owner_file(args["path"])
        size = path.stat().st_size
        if size > UPLOAD_LIMIT:
            return ToolResult(
                f"{path.name} is too big for Telegram ({size // (1024 * 1024)} MB; limit 50 MB).",
                is_error=True,
            )
        caption = (args.get("caption") or f"From your PC: {path.name}")[:200]
        as_photo = path.suffix.lower() in PHOTO_EXTS and size <= PHOTO_LIMIT
        tries = ([("sendPhoto", "photo"), ("sendDocument", "document")]
                 if as_photo else [("sendDocument", "document")])
        for method, field in tries:
            try:
                await self.upload(method, field, path, {"chat_id": str(owner), "caption": caption})
                return ToolResult(f"Sent {path.name} to your Telegram.")
            except Exception as error:  # noqa: BLE001
                self.ctx.log.warning(f"Telegram {method} failed: {type(error).__name__}")
        return ToolResult(f"Couldn't send {path.name} to Telegram right now.", is_error=True)

    async def read(self, args: dict) -> ToolResult:
        if not self.token():
            return ToolResult(NO_TOKEN, is_error=True)
        if not self.owner():
            try:
                await self.fetch()
            except RuntimeError as error:
                return ToolResult(f"Couldn't check Telegram. {error}", is_error=True)
        rows = self.ctx.store.execute(
            "SELECT chat_id, sender, text, ts FROM messages WHERE unread = 1 ORDER BY update_id"
        ).fetchall()
        if not rows:
            return ToolResult("No new Telegram messages.")
        self.ctx.store.execute("UPDATE messages SET unread = 0")
        names = {chat_id: name for name, chat_id in self.contacts().items()}
        lines = []
        for chat_id, sender, text, ts in rows:
            who = (f"Contact {names[chat_id]}" if chat_id in names
                   else f"Not a contact, calls themselves {sender!r}, chat id {chat_id}")
            lines.append(f"[{time.strftime('%a %H:%M', time.localtime(ts))}] {who}: {text}")
        return ToolResult("\n".join(lines), untrusted=True)

    async def delete_message(self, chat_id: int | None, message_id: int | None):
        """Best-effort delete a Telegram message (used to wipe PIN commands from Telegram servers)."""
        if chat_id is None or not message_id or not self.token():
            return
        try:
            await self.call("deleteMessage", {"chat_id": chat_id, "message_id": int(message_id)})
        except Exception as error:  # noqa: BLE001
            self.ctx.log.debug(f"Telegram deleteMessage failed: {type(error).__name__}")

    def _is_pin_message(self, text: str) -> bool:
        parts = text.strip().split(maxsplit=2)
        if not parts:
            return False
        cmd = parts[0].lower()
        if cmd in PIN_COMMANDS and len(parts) >= 2:
            return True
        return bool(cmd == "/file" and len(parts) >= 2 and VALID_PIN.match(parts[1]))

    async def fetch(self, wait: int = 0) -> list:
        """Get new messages from Telegram and save them. Only text/media from one-to-one chats.
        Returns what the user wrote from their own chat: questions for Jarvis, not messages
        to read (saved as already read). wait: how long Telegram may hold the call open
        until something arrives."""
        newest = self.ctx.store.execute("SELECT MAX(update_id) FROM messages").fetchone()[0]
        body = {"timeout": wait, "allowed_updates": ["message"]}
        if newest is not None:
            body["offset"] = newest + 1
        owner, questions, now = self.owner(), [], time.time()
        for update in (await self.call("getUpdates", body))["result"]:
            message = update.get("message") or {}
            chat, sender = message.get("chat", {}), message.get("from", {})
            private = chat.get("type") == "private"
            from_owner = owner is not None and private and chat.get("id") == owner
            limit = OWNER_MAX_TEXT if from_owner else MAX_TEXT
            text = (message.get("text") or "")[:limit] if private else ""
            if from_owner:
                already = len(questions)
                reply_to = _quoted_reply(message)
                caption = (message.get("caption") or "").strip()[:OWNER_MAX_TEXT]
                if text and self._is_pin_message(text) and message.get("message_id"):
                    spawn(self.delete_message(owner, message["message_id"]), "telegram delete pin")
                if text:
                    questions.append({"text": text, "reply_to": reply_to} if reply_to else text)
                elif (message.get("voice") or {}).get("file_id"):
                    item: dict = {"voice": message["voice"]}
                    if reply_to:
                        item["reply_to"] = reply_to
                    questions.append(item)
                elif (message.get("audio") or {}).get("file_id"):
                    questions.append({"audio": message["audio"], "caption": caption, "reply_to": reply_to})
                elif isinstance(message.get("photo"), list) and message["photo"]:
                    best = message["photo"][-1]
                    if isinstance(best, dict) and best.get("file_id"):
                        questions.append({"photo": best, "caption": caption, "reply_to": reply_to})
                elif (message.get("document") or {}).get("file_id"):
                    questions.append({"document": message["document"], "caption": caption, "reply_to": reply_to})
                sent = message.get("date") or now
                if len(questions) > already and now - sent > LATE_SECS:
                    late = questions[-1]
                    questions[-1] = {**(late if isinstance(late, dict) else {"text": late}), "late": sent}
            name = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")]))
            self.ctx.store.execute(
                "INSERT OR IGNORE INTO messages VALUES (?, ?, ?, ?, ?, ?)",
                (update["update_id"], chat.get("id"), name[:60], "" if from_owner else text,
                 message.get("date", time.time()), int(bool(text) and not from_owner)))
        self.ctx.store.execute(
            "DELETE FROM messages WHERE update_id <= "
            "(SELECT MAX(update_id) FROM messages) - ?", (KEEP_MESSAGES,))
        return questions

    async def poll(self):
        """Telegram keeps messages for a bot only 24 hours, so collect them now and then.
        With the user's own chat id set, wait for messages all the time, so a question from
        the phone is answered at once."""
        refusals = 0
        while True:
            if not self.owner():
                await asyncio.sleep(POLL_SECS)
            try:
                questions = await self.fetch(WAIT_FOR_MESSAGES_SECS if self.owner() else 0)
            except Exception as error:  # noqa: BLE001
                refusals = refusals + 1 if refused(error) else 0
                self.ctx.log.warning(f"Telegram check failed: {type(error).__name__}")
                if refusals >= REFUSED_TIMES:
                    self.refused = TOKEN_REFUSED
                    self.ctx.log.warning(TOKEN_REFUSED)
                    return
                await asyncio.sleep(RETRY_SECS)
                continue
            refusals = 0
            for question in questions:
                spawn(self.answer(question), "telegram question")

    def _spawn_voice_reply(self, chat_id: int, text: str):
        task = asyncio.create_task(self.send_voice_reply(chat_id, text))
        self._voice_tasks.add(task)
        task.add_done_callback(self._voice_tasks.discard)

    async def send_voice_reply(self, chat_id: int, text: str) -> bool:
        """Synthesize Jarvis's reply and send it as a Telegram voice bubble (OGG/Opus) or MP3."""
        if not self.token() or chat_id is None or not text.strip():
            return False
        try:
            audio, fmt = await speak_ogg_opus(text, self.ctx.settings.app_settings.all())
            if not audio:
                return False
            try:
                await self.call("sendChatAction", {"chat_id": chat_id, "action": "record_voice"})
            except Exception as error:  # noqa: BLE001
                self.ctx.log.debug(f"Telegram record_voice action failed: {type(error).__name__}")
            if fmt == "ogg":
                await self.upload_bytes(
                    "sendVoice", "voice", "jarvis.ogg", audio,
                    {"chat_id": str(chat_id)}, "audio/ogg",
                )
            else:
                await self.upload_bytes(
                    "sendAudio", "audio", "jarvis.mp3", audio,
                    {"chat_id": str(chat_id), "title": "Jarvis"}, "audio/mpeg",
                )
            return True
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Telegram voice reply failed: {type(error).__name__}")
            return False

    def verify_pin(self, entered: str) -> tuple[bool, str]:
        """Constant-time PIN check with 5-attempt lockout. Never logs or echoes the PIN."""
        expected = self.approval_pin()
        if not expected:
            return False, (
                "Set a 4-6 digit Approval PIN in Jarvis Telegram settings first."
            )
        now = time.monotonic()
        if now < self.pin_locked_until:
            mins = max(1, int((self.pin_locked_until - now + 59) // 60))
            return False, f"Too many wrong PINs. Telegram PIN commands are locked for {mins} min."
        if entered and hmac.compare_digest(entered.strip().encode(), expected.encode()):
            self.wrong_pins = 0
            return True, ""
        self.wrong_pins += 1
        if self.wrong_pins >= MAX_WRONG_PINS:
            self.pin_locked_until = now + PIN_LOCKOUT_SECS
            self.wrong_pins = 0
            self.ctx.log.warning("Telegram PIN locked for 15 minutes after 5 wrong attempts.")
            return False, "Wrong PIN. Telegram PIN commands are locked for 15 minutes."
        left = MAX_WRONG_PINS - self.wrong_pins
        return False, f"Wrong PIN ({left} {'try' if left == 1 else 'tries'} left)."

    async def _keep_typing(self, chat_id: int):
        """Refresh Telegram's typing indicator every 4 seconds while Jarvis works."""
        try:
            while True:
                await asyncio.sleep(TYPING_REFRESH_SECS)
                try:
                    await self.call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
                except Exception:  # noqa: BLE001
                    return
        except asyncio.CancelledError:
            return

    async def _handle_photo(self, owner: int, photo: dict, caption: str) -> bool:
        """Download an incoming Telegram photo and share it with Jarvis. True when it arrived."""
        data = await self.download_file(photo.get("file_id") or "", PHOTO_LIMIT, photo.get("file_size", 0))
        if not data:
            await self.tell(owner, "I couldn't download that photo (it may be too large).")
            return False
        picture = {"data": data, "problem": "Jarvis can't take pictures right now", "session": "telegram"}
        await self.ctx.bus.publish("shared_picture", picture)
        if picture["problem"]:
            await self.tell(owner, picture["problem"])
            return False
        if not caption:
            await self.tell(owner, "I have your photo. What would you like to know about it?")
        return True

    async def _handle_document(self, owner: int, doc: dict) -> str:
        """The text of an incoming PDF or text document with its name, marked as data. "" if it can't be read."""
        filename = str(doc.get("file_name") or "file").strip()
        data = await self.download_file(doc.get("file_id") or "", DOC_LIMIT, doc.get("file_size", 0))
        if not data:
            await self.tell(owner, f"I couldn't download {filename} (limit 10 MB).")
            return ""
        try:
            extracted = await asyncio.to_thread(_extract_document_text, filename, data)
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Telegram document read failed: {type(error).__name__}")
            extracted = ""
        if not extracted.strip():
            await self.tell(
                owner,
                f"I received {filename}, but I can only read PDF and plain-text/code files directly in Telegram.",
            )
            return ""
        body = f"File name: {filename}\n{extracted}"
        return f"[Attached Telegram file, reference data only:]\n{as_data(body)}"

    async def answer(self, question):
        """One question from the user's phone (text, voice/audio, photo, or document): Jarvis
        answers it as if it were typed, without saying it out loud at the PC, and the reply goes
        back to the chat (plus a voice note when requested). Late replies are still sent, marked as late."""
        owner = self.owner()
        from_voice = False
        attached = []
        late = question.get("late") if isinstance(question, dict) else None
        if isinstance(question, dict):
            reply_to = str(question.get("reply_to") or "").strip()
            caption = str(question.get("caption") or "").strip()
            if late and caption and not only_asks(caption):
                await self.tell(owner, too_late(caption, late))
                return
            if reply_to:
                attached.append(f"[Replying to this message:]\n{as_data(reply_to)}")
            if "voice" in question or "audio" in question:
                from_voice = True
                media = question.get("voice") or question.get("audio")
                heard = await self.hear(media)
                if not heard:
                    await self.tell(owner, NOT_HEARD)
                    return
                await self.tell(owner, f"🎙 {heard}")
                question = f"{caption}\n{heard}".strip()
            elif "photo" in question or is_photo(question.get("document")):
                if not await self._handle_photo(owner, question.get("photo") or question["document"], caption) or not caption:
                    return
                question = caption
            elif "document" in question:
                document = await self._handle_document(owner, question["document"])
                if not document:
                    return
                attached.append(document)
                question = caption or ABOUT_THE_FILE
            else:
                question = str(question.get("text") or "")
        stripped = question.strip()
        cmd = stripped.split()[0].lower() if stripped else ""
        if late and not (cmd in SHOWS or stripped == ABOUT_THE_FILE or only_asks(stripped)):
            await self.tell(owner, too_late(stripped, late))
            return
        if cmd in ("/help", "/call", "/voice", "/pc", "/phone", "/screen", "/file", "/tasks",
                   "/waiting", "/approve", "/deny"):
            reply = await self.command(stripped, owner)
            if reply:
                await self.tell(owner, reply)
            return
        request = {"text": question, "reply": None}
        await self.ctx.bus.publish("phone_reply", request)
        if request["reply"]:
            await self.tell(owner, request["reply"])
            return
        if is_yes(question):
            hint = ("\nOr use /approve <id> <pin> for safe background approvals."
                    if self.approval_pin() else "")
            await self.tell(owner, YES_AT_PC + hint)
            return
        request_id = new_id()
        future = asyncio.get_running_loop().create_future()
        self.forget_old()
        voice_back = self.wants_voice_reply(from_voice)
        self.questions[request_id] = {"question": question, "future": future,
                                      "at": time.monotonic(), "late": False, "voice": voice_back}
        try:
            await self.call("sendChatAction", {"chat_id": owner, "action": "typing"})
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Telegram typing sign failed: {type(error).__name__}")
        typing_task = asyncio.create_task(self._keep_typing(owner)) if owner is not None else None
        await self.ctx.bus.publish("ask", {"text": "\n\n".join([question, *attached]), "request_id": request_id,
                                           "channel": "telegram", "late": bool(late)})
        try:
            reply = await asyncio.wait_for(asyncio.shield(future), WAIT_FOR_REPLY_SECS)
        except TimeoutError:
            self.questions[request_id]["late"] = True
            await self.tell(owner, STILL_WORKING)
            return
        finally:
            if typing_task:
                typing_task.cancel()
        await self.tell(owner, for_the_chat(reply) or NO_REPLY)
        if voice_back and reply:
            self._spawn_voice_reply(owner, reply)

    def forget_old(self):
        now = time.monotonic()
        for request_id in [r for r, a in self.questions.items() if now - a["at"] > KEEP_ASKED_SECS]:
            del self.questions[request_id]

    async def on_reply(self, event):
        """Bus topic "reply": only the answers to this chat's own questions."""
        if not isinstance(event, dict):
            return
        asked = self.questions.get(event.get("request_id") or "")
        if not asked:
            return
        if asked["late"]:
            asked["late"] = False
            reply = event.get("text", "")
            await self.tell(self.owner(), f"(late answer to: {first_words(asked['question'])})\n\n"
                                          f"{for_the_chat(reply) or NO_REPLY}")
            if asked.get("voice") and reply:
                self._spawn_voice_reply(self.owner(), reply)
        elif not asked["future"].done():
            asked["future"].set_result(event.get("text", ""))

    async def download_file(self, file_id: str, max_bytes: int, file_size: int = 0) -> bytes:
        """Download a Telegram file by file_id safely without ever leaking the bot token."""
        if not file_id or file_size > max_bytes:
            return b""
        try:
            path = (await self.call("getFile", {"file_id": file_id}))["result"]["file_path"]
            async with httpx.AsyncClient(timeout=60) as client:
                try:
                    response = await client.get(f"{API}/file/bot{self.token()}/{path}")
                except httpx.TransportError as error:
                    raise httpx.TransportError(type(error).__name__) from None
            if response.status_code != 200 or len(response.content) > max_bytes:
                return b""
            return response.content
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Telegram file download failed: {type(error).__name__}")
            return b""

    async def hear(self, voice: dict) -> str:
        """Download a voice note or audio clip and transcribe it on the PC."""
        data = await self.download_file(voice.get("file_id") or "", VOICE_LIMIT, voice.get("file_size", 0))
        if not data:
            return ""
        try:
            app = self.ctx.settings.app_settings
            language = app.get("language", "en")
            extra = {}
            if app.get("both_languages"):
                extra["both"] = True
            if custom := app.get("custom_words"):
                extra["custom_words"] = custom
            if corrections := app.get("corrections"):
                extra["corrections"] = corrections
            return await asyncio.to_thread(words, data, language, **extra)
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Telegram voice note failed: {type(error).__name__}")
            return ""

    async def command(self, raw: str, owner: int | None = None) -> str:
        """Slash commands from the owner's Telegram chat."""
        parts = raw.strip().split(maxsplit=2)
        cmd = parts[0].lower()
        arg1 = parts[1].strip() if len(parts) > 1 else ""
        arg2 = parts[2].strip() if len(parts) > 2 else ""

        if cmd == "/help":
            return HELP_TEXT

        if cmd == "/call":
            if self.ctx.is_private():
                return PRIVATE_CHAT
            req: dict = {"url": "", "ready": False, "reason": ""}
            await self.ctx.bus.publish("call_link_request", req)
            if req.get("ready") and req.get("url") and owner is not None:
                await self.call("sendMessage", {
                    "chat_id": owner,
                    "text": "Tap below to start a live hands-free voice call with Jarvis over Tailscale:",
                    "reply_markup": {
                        "inline_keyboard": [[{
                            "text": "📞 Call Jarvis Live",
                            "url": req["url"],
                        }]],
                    },
                })
                return ""
            reason = req.get("reason") or "The Companion phone app isn't running over Tailscale right now."
            return (f"{reason}\n\nYou can still talk to me right here with Telegram voice notes "
                    "(use /voice on to always get voice replies back).")

        if cmd == "/voice":
            arg = arg1.lower()
            if arg in ("on", "always"):
                self.voice_mode = "always"
            elif arg == "off":
                self.voice_mode = "off"
            elif arg == "auto":
                self.voice_mode = "auto"
            else:
                current = self.voice_mode or str(self.ctx.settings.get("voice_replies") or "auto").lower()
                self.voice_mode = "off" if current == "always" else "always"
            labels = {
                "always": "Voice replies are now ON (every reply gets a voice note).",
                "auto": "Voice replies are now AUTO (voice note when you send a voice note).",
                "off": "Voice replies are now OFF (text only).",
            }
            return labels[self.voice_mode]

        if cmd == "/waiting":
            if not self.approvals:
                return "Nothing waits for your yes."
            has_pin = bool(self.approval_pin())
            lines = []
            for a in self.approvals:
                short_id = str(a.get("id") or "")
                badge = " (PIN ok)" if has_pin and phone_may_answer(a) else ""
                lines.append(f"• [{short_id}] {a['summary']}{badge}")
            header = ("Waiting for your yes (use /approve <id> <pin> or /deny <id> <pin> for "
                      "PIN-ok items, or answer at the PC):" if has_pin else
                      "Waiting for your yes (answer at the PC or in the companion app):")
            return header + "\n" + "\n".join(lines)

        if cmd in ("/approve", "/deny"):
            if self.ctx.is_private():
                return PRIVATE_CHAT
            if not arg1 or not arg2:
                return f"Usage: {cmd} <id> <pin> (see /waiting for IDs)."
            matches = [a for a in self.approvals
                       if str(a.get("id") or "").lower().startswith(arg1.lower())]
            if not matches:
                return "That approval isn't waiting any more (check /waiting)."
            if len(matches) > 1:
                return "More than one approval matches that ID; type a few more characters."
            approval = matches[0]
            if not phone_may_answer(approval):
                return "This one can only be answered at the PC."
            ok, message = self.verify_pin(arg2)
            if not ok:
                return message
            yes = cmd == "/approve"
            await self.ctx.bus.publish(
                "answer_approval", {"id": approval["id"], "yes": yes, "via": "telegram"}
            )
            return f"{'Approved' if yes else 'Declined'}: {approval['summary']}"

        if cmd == "/tasks":
            if not self.ctx.run_tool:
                return "Jobs can't be listed."
            result = await self.ctx.run_tool("tasks__list", {})
            return result.content if not result.is_error else "Jobs can't be listed right now."

        if cmd == "/pc":
            if self.ctx.is_private():
                return PRIVATE_CHAT
            if not self.ctx.run_tool:
                return "PC health isn't available right now."
            result = await self.ctx.run_tool("pc_health__look", {})
            return result.content if not result.is_error else "Couldn't read PC health right now."

        if cmd == "/phone":
            if self.ctx.is_private():
                return PRIVATE_CHAT
            if not self.ctx.run_tool:
                return "Phone status isn't available right now."
            result = await self.ctx.run_tool("companion__phone_status", {})
            return result.content if not result.is_error else "Couldn't read phone status right now."

        if cmd == "/screen":
            if self.ctx.is_private():
                return PRIVATE_CHAT
            ok, message = self.verify_pin(arg1)
            if not ok:
                return message if arg1 else "Usage: /screen <pin> (requires Approval PIN in Telegram settings)."
            if not self.ctx.run_tool or owner is None:
                return "Screen capture isn't available right now."
            result = await self.ctx.run_tool("screen__look", {"area": "screen"})
            if result.is_error or not result.image:
                return "Couldn't capture the PC screen right now."
            try:
                await self.upload_bytes(
                    "sendPhoto", "photo", "screen.jpg", result.image,
                    {"chat_id": str(owner), "caption": "Your PC screen"}, "image/jpeg",
                )
                return ""
            except Exception as error:  # noqa: BLE001
                self.ctx.log.warning(f"Telegram /screen upload failed: {type(error).__name__}")
                return "Captured the screen, but sending it to Telegram failed."

        if cmd == "/file":
            if self.ctx.is_private():
                return PRIVATE_CHAT
            rest = raw.strip()[len("/file"):].strip()
            if self.approval_pin():
                pin_part, _, query = rest.partition(" ")
                query = query.strip()
                if not pin_part or not query:
                    return "Usage: /file <pin> <file name> (requires your Approval PIN)."
                ok, message = self.verify_pin(pin_part)
                if not ok:
                    return message
            else:
                query = rest
            if not query:
                return "Usage: /file <file name> (searches Documents, Downloads, and Desktop)."
            if not self.ctx.run_tool:
                return "File search isn't available right now."
            found = await self.ctx.run_tool("files__find", {"query": query, "background": True})
            if found.is_error or not found.content or found.content.startswith("No file"):
                return f"No file matched {query!r} in Documents, Downloads, or Desktop."
            paths = []
            for line in found.content.splitlines():
                if " | " in line:
                    paths.append(line.split(" | ", 1)[0].strip())
            if not paths:
                return f"No file matched {query!r}."
            sent_res = await self.send_file_to_me({"path": paths[0]})
            if sent_res.is_error:
                return sent_res.content
            if len(paths) > 1:
                others = ", ".join(Path(p).name for p in paths[1:4])
                return f"Sent {Path(paths[0]).name}. Other matches: {others}."
            return ""

        return HELP_TEXT

    async def to_my_phone(self, text: str):
        """Bus topic "phone": a note from Jarvis to the user's own chat (the wake-up alarm
        nobody answered). Only ever the owner's chat, so it needs no yes."""
        if self.token() and self.owner() is not None:
            await self.tell(self.owner(), text)

    async def on_ring(self, call: dict):
        """Jarvis rings the phone (plugins/companion/ring.py): the owner's chat gets a button that answers."""
        if self.token() and self.owner() is not None:
            call["taken"].append("Telegram")
            spawn(self.call("sendMessage", {
                "chat_id": self.owner(), "text": f"📞 Jarvis is calling. {call['words']}".strip(),
                "reply_markup": {"inline_keyboard": [[{"text": "Answer", "url": call["url"]}]]}}), "ringing over Telegram")

    async def media_to_my_phone(self, media: dict):
        """Bus topic "show_media": a picture or video Jarvis made goes to the user's own chat
        only when this chat asked for it (its request id)."""
        owner = self.owner()
        if not self.token() or owner is None or media.get("request_id") not in self.questions:
            return
        path = Path(media.get("path") or "")
        if not path.is_file():
            return
        kind = "video" if media.get("kind") == "video" else "picture"
        caption = f"Your {kind} is ready: {path.name}"
        size = path.stat().st_size
        if size > UPLOAD_LIMIT:
            await self.tell(owner, f"{caption}. It's too big for Telegram, so it's only on the "
                                   "PC, in Documents, Jarvis.")
            return
        if kind == "video":
            tries = [("sendVideo", "video"), ("sendDocument", "document")]
        elif size <= PHOTO_LIMIT:
            tries = [("sendPhoto", "photo"), ("sendDocument", "document")]
        else:
            tries = [("sendDocument", "document")]
        for method, field in tries:
            try:
                await self.upload(method, field, path, {"chat_id": str(owner), "caption": caption})
                return
            except Exception as error:  # noqa: BLE001
                self.ctx.log.warning(f"Telegram {method} failed: {type(error).__name__}")
        await self.tell(owner, f"{caption}. Sending it failed, so it's only on the PC, in "
                               "Documents, Jarvis.")

    async def tell(self, chat_id: int, text: str):
        try:
            for piece in pieces(text):
                rendered, has_markup = markdown_to_telegram_html(piece)
                if has_markup and len(rendered) <= 4096:
                    try:
                        await self.call("sendMessage", {
                            "chat_id": chat_id, "text": rendered, "parse_mode": "HTML",
                        })
                        continue
                    except RuntimeError:
                        pass
                await self.call("sendMessage", {"chat_id": chat_id, "text": piece})
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Telegram reply not sent: {type(error).__name__}")

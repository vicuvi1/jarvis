"""Telegram messages through the user's own bot (the official Bot API).

A bot can only write to people who started a chat with it. Jarvis writes only to the contacts
the user listed in settings (name=chat id), so a stranger who messages the bot and calls
himself "Ana" never becomes "Ana". Incoming messages are data from outside: always untrusted.

Talking to Jarvis from the phone: when the user enters their own chat id, what that one chat
writes to the bot is a question to Jarvis (bus topic "ask"), and the answer (bus topic "reply")
is sent back to it. Telegram tells the bot who wrote, so nobody else can ask. A "yes" is never
taken from the phone: actions that need one are still confirmed at the PC.
A picture or video Jarvis makes (bus topic "show_media") goes to the same chat when the user
asked from the phone shortly before.
"""
import asyncio
import time
from pathlib import Path

import httpx

from brain.confirm import is_yes
from core.plugin import BasePlugin, Tool, ToolResult
from core.replies import split_reply

API = "https://api.telegram.org"
POLL_SECS = 300
KEEP_MESSAGES = 200
MAX_TEXT = 1000
NO_TOKEN = "Telegram isn't set up: enter the bot token in Jarvis settings."
WAIT_FOR_MESSAGES_SECS = 25
WAIT_FOR_REPLY_SECS = 120
RETRY_SECS = 15
TELEGRAM_LIMIT = 4000
NO_REPLY = "Jarvis didn't answer in time. Is it running and not busy?"
YES_AT_PC = "A yes only counts at the PC: say it or press Yes there."
MEDIA_AFTER_PHONE_SECS = 30 * 60
PHOTO_LIMIT = 10_000_000
UPLOAD_LIMIT = 50_000_000
UPLOAD_SECS = 180


def checked(response: httpx.Response) -> dict:
    answer = response.json()
    if not answer.get("ok"):
        raise RuntimeError(f"Telegram said: {answer.get('description', response.status_code)}")
    return answer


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


class TelegramPlugin(BasePlugin):
    """Sends a message to a listed contact (after a yes), reads what people wrote, and lets
    the user talk to Jarvis from their own Telegram."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS messages (update_id INTEGER PRIMARY KEY, "
            "chat_id INTEGER, sender TEXT, text TEXT, ts REAL, unread INTEGER DEFAULT 1)")
        self.waiting: asyncio.Future | None = None
        self.unsubscribe = self.ctx.bus.subscribe("reply", self.on_reply)
        self.unsubscribe_phone = self.ctx.bus.subscribe("phone", self.to_my_phone)
        self.unsubscribe_media = self.ctx.bus.subscribe("show_media", self.media_to_my_phone)
        self.phone_asked = None
        self.task = asyncio.create_task(self.poll()) if self.token() else None

    async def teardown(self):
        self.unsubscribe()
        self.unsubscribe_phone()
        self.unsubscribe_media()
        if self.task:
            self.task.cancel()

    async def on_settings_changed(self, key: str, value):
        if key == "owner_chat_id" and self.task:
            self.task.cancel()
            self.task = asyncio.create_task(self.poll())

    def owner(self) -> int | None:
        return parse_chat_id(self.ctx.settings.get("owner_chat_id"))

    def token(self) -> str:
        return (self.ctx.settings.get("bot_token") or "").strip()

    def contacts(self) -> dict[str, int]:
        return parse_contacts(self.ctx.settings.get("contacts") or "")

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
                 handler=self.send, risk="confirm",
                 confirm_prompt="Send this to {to} on Telegram: {text}?"),
            Tool(name="read",
                 description="Read the Telegram messages people sent to the user's bot since "
                             "the last time this was called.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.read),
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

    async def send(self, args: dict) -> ToolResult:
        if not self.token():
            return ToolResult(NO_TOKEN, is_error=True)
        contacts = self.contacts()
        chat_id = contacts.get(args["to"].strip().lower())
        if chat_id is None:
            known = ", ".join(contacts) or "none yet"
            return ToolResult(f"Not sent: {args['to']!r} is not in the Telegram contacts in "
                              f"Jarvis settings. Contacts: {known}.", is_error=True)
        text = args["text"].strip()
        if not text or len(text) > MAX_TEXT:
            return ToolResult(f"Not sent: the text must be 1 to {MAX_TEXT} characters.",
                              is_error=True)
        try:
            await self.call("sendMessage", {"chat_id": chat_id, "text": text})
        except RuntimeError as error:
            return ToolResult(f"Not sent. {error}", is_error=True)
        return ToolResult(f"Telegram accepted the message to {args['to']}.")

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

    async def fetch(self, wait: int = 0) -> list[str]:
        """Get new messages from Telegram and save them. Only text from one-to-one chats.
        Returns what the user wrote from their own chat: questions for Jarvis, not messages
        to read (saved as already read). wait: how long Telegram may hold the call open
        until something arrives."""
        newest = self.ctx.store.execute("SELECT MAX(update_id) FROM messages").fetchone()[0]
        body = {"timeout": wait, "allowed_updates": ["message"]}
        if newest is not None:
            body["offset"] = newest + 1
        owner, questions = self.owner(), []
        for update in (await self.call("getUpdates", body))["result"]:
            message = update.get("message") or {}
            chat, sender = message.get("chat", {}), message.get("from", {})
            private = chat.get("type") == "private"
            text = (message.get("text") or "")[:MAX_TEXT] if private else ""
            from_owner = owner is not None and private and chat.get("id") == owner
            if from_owner and text:
                questions.append(text)
            name = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")]))
            self.ctx.store.execute(
                "INSERT OR IGNORE INTO messages VALUES (?, ?, ?, ?, ?, ?)",
                (update["update_id"], chat.get("id"), name[:60], text,
                 message.get("date", time.time()), int(bool(text) and not from_owner)))
        self.ctx.store.execute(
            "DELETE FROM messages WHERE update_id <= "
            "(SELECT MAX(update_id) FROM messages) - ?", (KEEP_MESSAGES,))
        return questions

    async def poll(self):
        """Telegram keeps messages for a bot only 24 hours, so collect them now and then.
        With the user's own chat id set, wait for messages all the time, so a question from
        the phone is answered at once."""
        while True:
            if not self.owner():
                await asyncio.sleep(POLL_SECS)
            try:
                questions = await self.fetch(WAIT_FOR_MESSAGES_SECS if self.owner() else 0)
            except Exception as error:  # noqa: BLE001
                self.ctx.log.warning(f"Telegram check failed: {type(error).__name__}")
                await asyncio.sleep(RETRY_SECS)
                continue
            for question in questions:
                await self.answer(question)

    async def answer(self, question: str):
        """One question from the user's phone: Jarvis answers it as if it were typed, and the
        reply goes back to the chat."""
        owner = self.owner()
        self.phone_asked = time.monotonic()
        request = {"text": question, "reply": None}
        await self.ctx.bus.publish("phone_reply", request)
        if request["reply"]:
            await self.tell(owner, request["reply"])
            return
        if is_yes(question):
            await self.tell(owner, YES_AT_PC)
            return
        self.waiting = asyncio.get_running_loop().create_future()
        try:
            await self.call("sendChatAction", {"chat_id": owner, "action": "typing"})
            await self.ctx.bus.publish("ask", question)
            reply = await asyncio.wait_for(self.waiting, WAIT_FOR_REPLY_SECS)
        except TimeoutError:
            reply = NO_REPLY
        except RuntimeError as error:
            self.ctx.log.warning(f"Telegram question failed: {error}")
            return
        finally:
            self.waiting = None
        await self.tell(owner, for_the_chat(reply) or NO_REPLY)

    async def on_reply(self, text: str):
        if self.waiting and not self.waiting.done():
            self.waiting.set_result(text)

    async def to_my_phone(self, text: str):
        """Bus topic "phone": a note from Jarvis to the user's own chat (the wake-up alarm
        nobody answered). Only ever the owner's chat, so it needs no yes."""
        if self.token() and self.owner() is not None:
            await self.tell(self.owner(), text)

    async def media_to_my_phone(self, media: dict):
        """Bus topic "show_media": a picture or video Jarvis made goes to the user's own chat
        when they asked from the phone in the last half hour."""
        owner = self.owner()
        if not self.token() or owner is None or self.phone_asked is None:
            return
        if time.monotonic() - self.phone_asked > MEDIA_AFTER_PHONE_SECS:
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
                await self.call("sendMessage", {"chat_id": chat_id, "text": piece})
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Telegram reply not sent: {type(error).__name__}")

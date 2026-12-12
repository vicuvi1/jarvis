"""Telegram messages through the user's own bot (the official Bot API).

A bot can only write to people who started a chat with it. Jarvis writes only to the contacts
the user listed in settings (name=chat id), so a stranger who messages the bot and calls
himself "Ana" never becomes "Ana". Incoming messages are data from outside: always untrusted.
"""
import asyncio
import time

import httpx

from core.plugin import BasePlugin, Tool, ToolResult

API = "https://api.telegram.org"
POLL_SECS = 300
KEEP_MESSAGES = 200
MAX_TEXT = 1000
NO_TOKEN = "Telegram isn't set up: enter the bot token in Jarvis settings."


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
    """Sends a message to a listed contact (after a yes) and reads what people wrote."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS messages (update_id INTEGER PRIMARY KEY, "
            "chat_id INTEGER, sender TEXT, text TEXT, ts REAL, unread INTEGER DEFAULT 1)")
        self.task = asyncio.create_task(self.poll()) if self.token() else None

    async def teardown(self):
        if self.task:
            self.task.cancel()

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
        async with httpx.AsyncClient(timeout=15) as client:
            try:
                response = await client.post(f"{API}/bot{self.token()}/{method}", json=body)
            except httpx.TransportError as error:
                raise httpx.TransportError(type(error).__name__) from None
        answer = response.json()
        if not answer.get("ok"):
            raise RuntimeError(f"Telegram said: {answer.get('description', response.status_code)}")
        return answer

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

    async def fetch(self):
        """Get new messages from Telegram and save them. Only text from one-to-one chats."""
        newest = self.ctx.store.execute("SELECT MAX(update_id) FROM messages").fetchone()[0]
        body = {"timeout": 0, "allowed_updates": ["message"]}
        if newest is not None:
            body["offset"] = newest + 1
        for update in (await self.call("getUpdates", body))["result"]:
            message = update.get("message") or {}
            chat, sender = message.get("chat", {}), message.get("from", {})
            private = chat.get("type") == "private"
            name = " ".join(filter(None, [sender.get("first_name"), sender.get("last_name")]))
            self.ctx.store.execute(
                "INSERT OR IGNORE INTO messages VALUES (?, ?, ?, ?, ?, ?)",
                (update["update_id"], chat.get("id"), name[:60],
                 (message.get("text") or "")[:MAX_TEXT] if private else "",
                 message.get("date", time.time()), int(private and bool(message.get("text")))))
        self.ctx.store.execute(
            "DELETE FROM messages WHERE update_id <= "
            "(SELECT MAX(update_id) FROM messages) - ?", (KEEP_MESSAGES,))

    async def poll(self):
        """Telegram keeps messages for a bot only 24 hours, so collect them now and then."""
        while True:
            await asyncio.sleep(POLL_SECS)
            try:
                await self.fetch()
            except Exception as error:  # noqa: BLE001
                self.ctx.log.warning(f"Telegram check failed: {type(error).__name__}")

"""Push notifications to the user's phone through ntfy.sh (free app, no account).

Anyone who knows the topic can read it, so the phone gets the full text only for the
categories the user ticked (settings, Notifications); the others get one line that names
only the kind ("a new email arrived"). The topic never goes into the log or to Claude.
Private mode sends nothing."""
import re

import httpx

from core.alerts import Alert, for_phone
from core.idle import seconds_since_input
from core.plugin import BasePlugin, Tool, ToolResult

SERVER = "https://ntfy.sh"
AWAY_AFTER_SECS = 120
TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NO_TOPIC = ("The phone isn't set up yet: install the ntfy app, subscribe to a topic, and enter "
            "the same topic in Jarvis settings under the phone plugin.")
NOT_SENT = "Sending to the phone didn't work (ntfy said no or couldn't be reached)."
WAITING_SOURCES = ("job", "protocol", "schedule")


class PushFailed(Exception):
    """ntfy didn't take the message. The text never contains the topic."""


class PhonePlugin(BasePlugin):
    """Forwards Jarvis's announcements when the user is away, and sends text on request."""

    async def setup(self):
        self.seen_approvals: set[str] = set()
        self.unsubscribe = self.ctx.bus.subscribe("announce", self.forward, background=True)
        self.unsubscribe_approvals = self.ctx.bus.subscribe("approvals", self.on_approvals,
                                                            background=True)

    async def teardown(self):
        self.unsubscribe()
        self.unsubscribe_approvals()

    def topic(self) -> str:
        topic = (self.ctx.settings.get("topic") or "").strip()
        return topic if TOPIC.match(topic) else ""

    def not_ready(self) -> str | None:
        return None if self.topic() else NO_TOPIC

    async def push(self, text: str):
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(f"{SERVER}/{self.topic()}", content=text.encode(),
                                             headers={"Title": "Jarvis"})
        except httpx.HTTPError as error:
            raise PushFailed(f"ntfy failed ({type(error).__name__})") from None
        if response.status_code >= 400:
            raise PushFailed(f"ntfy failed (status {response.status_code})")

    async def forward(self, text: str):
        if self.ctx.is_private() or not (self.topic() and self.ctx.settings.get("push_announcements")):
            return
        if self.ctx.settings.get("only_when_away") and seconds_since_input() < AWAY_AFTER_SECS:
            return
        message = for_phone(self.ctx.settings.app_settings, text)
        if not message:
            return
        try:
            await self.push(message)
        except PushFailed as error:
            self.ctx.log.warning(str(error))

    async def on_approvals(self, approvals: list[dict]):
        """A background job, protocol or schedule waits for a yes: tell the phone once."""
        new = [a for a in approvals
               if a["id"] not in self.seen_approvals and a.get("source") in WAITING_SOURCES]
        self.seen_approvals = {a["id"] for a in approvals}
        for approval in new:
            await self.forward(Alert(f"Waiting for your yes: {approval['summary']}", "approval"))

    def tools(self) -> list[Tool]:
        return [
            Tool(name="send",
                 description="Send a short text to the user's phone as a notification "
                             "(\"send this to my phone\", \"text me the address\").",
                 input_schema={"type": "object", "properties": {"text": {"type": "string"}},
                               "required": ["text"]},
                 handler=self.send, risk="confirm",
                 confirm_prompt="Send this to your phone: {text}?"),
        ]

    async def test_connection(self) -> str | None:
        """Sends one fixed notification: the user pressed Test and looks at the phone."""
        if not self.topic():
            return NO_TOPIC
        try:
            await self.push("Jarvis: this is a test.")
        except PushFailed:
            return NOT_SENT
        return None

    async def send(self, args: dict) -> ToolResult:
        if not self.topic():
            return ToolResult(NO_TOPIC, is_error=True)
        try:
            await self.push(args["text"])
        except PushFailed as error:
            self.ctx.log.warning(str(error))
            return ToolResult(NOT_SENT, is_error=True)
        return ToolResult("Sent to your phone.")

"""Push notifications to the user's phone through ntfy.sh (free app, no account)."""
import re

import httpx

from core.alerts import allowed
from core.idle import seconds_since_input
from core.plugin import BasePlugin, Tool, ToolResult

SERVER = "https://ntfy.sh"
AWAY_AFTER_SECS = 120
TOPIC = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
NO_TOPIC = ("The phone isn't set up yet: install the ntfy app, subscribe to a topic, and enter "
            "the same topic in Jarvis settings under the phone plugin.")


class PhonePlugin(BasePlugin):
    """Forwards Jarvis's announcements when the user is away, and sends text on request."""

    async def setup(self):
        self.unsubscribe = self.ctx.bus.subscribe("announce", self.forward)

    async def teardown(self):
        self.unsubscribe()

    def topic(self) -> str:
        topic = (self.ctx.settings.get("topic") or "").strip()
        return topic if TOPIC.match(topic) else ""

    def not_ready(self) -> str | None:
        return None if self.topic() else NO_TOPIC

    async def push(self, text: str):
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(f"{SERVER}/{self.topic()}", content=text.encode(),
                                         headers={"Title": "Jarvis"})
            response.raise_for_status()

    async def forward(self, text: str):
        if not allowed(self.ctx.settings.app_settings, "alerts_phone", text):
            return
        if not (self.topic() and self.ctx.settings.get("push_announcements")):
            return
        if self.ctx.settings.get("only_when_away") and seconds_since_input() < AWAY_AFTER_SECS:
            return
        await self.push(text)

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

    async def send(self, args: dict) -> ToolResult:
        if not self.topic():
            return ToolResult(NO_TOPIC, is_error=True)
        await self.push(args["text"])
        return ToolResult("Sent to your phone.")

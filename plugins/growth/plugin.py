"""Desktop Growth room. No model tools, outbound access or code execution."""
import asyncio

from core.loops import keep_running
from core.plugin import BasePlugin, Intent
from plugins.growth.watcher import INTERVAL, Watcher


class GrowthPlugin(BasePlugin):
    async def setup(self):
        self.watcher = Watcher(self.ctx)
        self.task = asyncio.create_task(keep_running("Growth", self.tick, INTERVAL))
        self.unsubscribe = self.ctx.bus.subscribe("phone_feedback", self.on_phone_feedback)

    async def on_phone_feedback(self, event):
        if isinstance(event, dict):
            self.watcher.phone_feedback(event)

    async def tick(self):
        await asyncio.to_thread(self.watcher.check)

    async def teardown(self):
        if hasattr(self, "unsubscribe"):
            self.unsubscribe()
        if hasattr(self, "task"):
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            with self.watcher.lock:
                self.watcher.closed = True

    def intents(self):
        return [Intent([r"(?:open|show) (?:the )?growth(?: room)?", r"how are you growing"],
                       self.open_room, examples=["Open Growth"], priority=10),
                Intent([r"stop growing"], self.stop, examples=["Stop growing"])]

    def local(self):
        return not self.ctx.is_private() and self.ctx.current_request().get("channel") not in (
            "telegram", "phone")

    async def open_room(self, match):
        if not self.local():
            return "Growth is available on the desktop outside private chat."
        await self.ctx.bus.publish("open_growth")
        return "Here's Growth."

    async def stop(self, match):
        if not self.local():
            return "Use the Growth switch on the desktop."
        await asyncio.to_thread(self.watcher.page, "toggle", False)
        await self.ctx.bus.publish("growth_stopped")
        return "Growth is off."

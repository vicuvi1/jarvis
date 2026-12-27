"""Desktop Growth room. No model tools, outbound access or code execution."""
import asyncio
import time
from datetime import datetime

import psutil

from core.loops import keep_running
from core.plugin import BasePlugin, Intent
from plugins.growth.watcher import INTERVAL, Watcher

# What the voice engine says it is doing (bus topic "engine"), as a reason to leave a review for later
SPEECH = {"listening": "you are talking", "thinking": "Jarvis is answering", "speaking": "Jarvis is speaking",
          "loading": "the voice is starting"}
CALL_SECS = 10 * 60  # a phone's live line counts as a call this long, or until it says it ended
BUSY_CPU = 80  # percent, over the last minute
LOW_BATTERY = 20  # percent, and not on the charger


class GrowthPlugin(BasePlugin):
    async def setup(self):
        self.watcher = Watcher(self.ctx)
        self.engine, self.call_until, self.cut_off, self.pc = "idle", 0.0, "", ""
        loop = asyncio.get_running_loop()
        self.watcher.busy = self.busy_with
        self.watcher.wake = lambda: asyncio.run_coroutine_threadsafe(self.tick(), loop)
        self.task = asyncio.create_task(keep_running("Growth", self.tick, INTERVAL))
        self.heard = [self.ctx.bus.subscribe("phone_feedback", self.on_phone_feedback),
                      self.ctx.bus.subscribe("engine", self.on_engine),
                      self.ctx.bus.subscribe("live_call", self.on_live_call),
                      self.ctx.bus.subscribe("live_call_end", self.on_live_call_end)]

    async def on_phone_feedback(self, event):
        if isinstance(event, dict):
            self.watcher.phone_feedback(event)

    async def on_engine(self, event):
        if isinstance(event, dict) and event.get("type") == "status":
            self.engine = event.get("value") or "idle"

    async def on_live_call(self, event):
        self.call_until = time.time() + CALL_SECS

    async def on_live_call_end(self, event):
        self.call_until = 0.0

    def busy_with(self, manual=False) -> str:
        """What comes before a review right now, in a few words; "" when nothing does. Speech and calls
        always count, also in the middle of a review. The quiet hours, heavy work and a low battery only
        hold back the reviews Jarvis starts by itself (manual: the owner pressed "Review now")."""
        if self.engine in SPEECH:
            return SPEECH[self.engine]
        if time.time() < self.call_until:
            return "a call"
        if self.cut_off:
            return self.cut_off
        if manual:
            return ""
        quiet_from, quiet_until = self.ctx.settings.get("review_quiet_from"), self.ctx.settings.get("review_quiet_until")
        hour = datetime.now().hour
        if quiet_from != quiet_until and (quiet_from <= hour < quiet_until if quiet_from < quiet_until
                                          else hour >= quiet_from or hour < quiet_until):
            return "quiet hours"
        return self.pc

    async def look_around(self):
        """Once a minute: what a restart would cut off (bus topic "may_close": a phone call, a protocol, a job
        on the screen) and how the PC is. Asked here, never in the middle of a review."""
        event = {"busy": []}
        await self.ctx.bus.publish("may_close", event)
        self.cut_off = str(event["busy"][0])[:80] if event["busy"] else ""
        battery = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
        low = battery is not None and not battery.power_plugged and battery.percent < LOW_BATTERY
        self.pc = "a low battery" if low else "heavy work" if psutil.cpu_percent(None) > BUSY_CPU else ""

    async def tick(self):
        await asyncio.to_thread(self.watcher.check)
        await self.look_around()
        await asyncio.to_thread(self.watcher.review)

    def unsubscribe(self):
        """Growth no longer hears the bus (it was switched off or is closing)."""
        for stop in getattr(self, "heard", []):
            stop()
        self.heard = []

    async def teardown(self):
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

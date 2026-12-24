"""Modes by voice ("study mode", "normal mode"), and the night voice.

What a mode changes is in core/modes.py. This plugin only says which one is wanted (bus topic
"mode"): the app writes the settings and does the rest (ui/app.py on_mode). The night voice tells the
engine how loud to speak (bus topic "night_voice") and Claude to answer shortly.
"""
import asyncio
from datetime import datetime, time
from time import time as wall_clock

from core.loops import keep_running
from core.modes import FIRST, NORMAL
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

NAMES = [*FIRST, NORMAL]
WORDS = "|".join(NAMES)
LOOK_EVERY_SECS = 30
KEEP_STARTS_SECS = 60 * 86400
SHORT = ("The user wants short answers now: say one short sentence out loud, no extra remarks. What needs more "
         "goes into the written part.")


def clock(text: str) -> time | None:
    try:
        return datetime.strptime(text.strip(), "%H:%M").time()
    except ValueError:
        return None


def between(now: time, start: time, end: time) -> bool:
    """Also over midnight: 22:30 to 07:00."""
    return start <= now < end if start <= end else now >= start or now < end


class ModesPlugin(BasePlugin):
    async def setup(self):
        self.told: int | None = None
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS starts (ts REAL, name TEXT)")
        self.watching = asyncio.create_task(keep_running("night voice", self.look, LOOK_EVERY_SECS))

    async def teardown(self):
        self.watching.cancel()

    def started(self, name: str):
        """Kept for "You usually start Study now" on the start page (core/usual.py)."""
        if name != NORMAL:
            self.ctx.store.execute("INSERT INTO starts VALUES (?, ?)", (wall_clock(), name))
            self.ctx.store.execute("DELETE FROM starts WHERE ts < ?", (wall_clock() - KEEP_STARTS_SECS,))

    def starts(self) -> list[tuple]:
        return self.ctx.store.execute("SELECT ts, 'mode', name FROM starts").fetchall()

    def is_night(self, now: datetime | None = None) -> bool:
        start, end = clock(self.ctx.settings.get("night_from")), clock(self.ctx.settings.get("night_until"))
        return bool(self.ctx.settings.get("night_voice") and start and end
                    and between((now or datetime.now()).time(), start, end))

    async def look(self):
        """Tell the engine when the night voice begins, changes or ends."""
        volume = self.ctx.settings.get("night_volume") if self.is_night() else None
        if volume != self.told:
            self.told = volume
            await self.ctx.bus.publish("night_voice", {"volume": volume})

    async def on_settings_changed(self, key: str, value):
        await self.look()

    def prompt_context(self) -> str:
        return SHORT if self.is_night() or self.ctx.settings.app_settings.get("short_answers") else ""

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[rf"(?:please )?(?:switch to |go (?:in)?to |turn on |set )(?:the )?(?P<mode>{WORDS}) mode(?: please)?",
                             rf"(?P<mode>{WORDS}) mode on(?: please)?",
                             rf"(?:turn off|stop|end|leave) (?:the )?(?P<off>{WORDS}) mode(?: please)?"],
                   handler=self.switch_intent, examples=["Switch to study mode", "Turn off study mode"]),
            Intent(patterns=[rf"(?P<mode>{WORDS}) mode(?: please)?"], handler=self.switch_intent, last=True,
                   examples=["Night mode", "Normal mode"]),
            Intent(patterns=[r"(?:what|which) mode (?:are you|am i|is it) in", r"what(?:'s| is) the mode"],
                   handler=self.which_intent, examples=["What mode are you in?"]),
        ]

    def tools(self) -> list[Tool]:
        return [Tool(name="switch",
                     description="Switch Jarvis to a mode the user names: work, study, night or normal. A mode only "
                                 "changes Jarvis itself: do not disturb, announcements, how loud and how short it speaks.",
                     input_schema={"type": "object", "required": ["mode"],
                                   "properties": {"mode": {"type": "string", "enum": NAMES}}},
                     handler=self.switch_tool)]

    async def switch(self, name: str) -> str | None:
        """None when nobody was there to do it (the app fills in "done")."""
        event = {"name": name, "done": False}
        await self.ctx.bus.publish("mode", event)
        if not event["done"]:
            return None
        return "Back to normal." if name == NORMAL else f"{name.capitalize()} mode is on."

    async def switch_intent(self, match: IntentMatch) -> str | None:
        return await self.switch(NORMAL if match.groups.get("off") else match.groups["mode"].lower())

    async def switch_tool(self, args: dict) -> ToolResult:
        name = str(args.get("mode", "")).lower()
        if name not in NAMES:
            return ToolResult(f"There is no such mode. Choose from {', '.join(NAMES)}.", is_error=True)
        said = await self.switch(name)
        return ToolResult(said) if said else ToolResult("Jarvis's window isn't there to do that.", is_error=True)

    async def which_intent(self, match: IntentMatch) -> str:
        name = self.ctx.settings.app_settings.get("mode") or NORMAL
        return "Everything is normal." if name == NORMAL else f"{name.capitalize()} mode is on."

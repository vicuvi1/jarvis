"""Daily briefing: collects what other plugins know about today in one tool call, so Claude
can say it in a few natural sentences without four separate tool round trips.

Morning greeting: once a day, between greeting_hour and noon, the first time the user is at
the PC (a key press or mouse move in the last minute), the plugin asks Jarvis for the
briefing, as if the user had said "Good morning".
"""
import asyncio
import ctypes
from datetime import date, datetime

from core.plugin import BasePlugin, Tool, ToolResult

SECTIONS = [
    ("Weather", "weather__forecast"),
    ("Calendar today", "google__calendar_today"),
    ("Timers and reminders", "timers__list"),
    ("Notes", "notes__list_notes"),
]


CHECK_EVERY_SECS = 60
ACTIVE_WITHIN_SECS = 60
GREETING = "Good morning! (Automatic morning briefing.)"


class LastInput(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("time", ctypes.c_uint)]


def seconds_since_input() -> float:
    """How long ago the user last pressed a key or moved the mouse (Windows)."""
    info = LastInput(ctypes.sizeof(LastInput), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.time) / 1000


def greeting_due(now: datetime, last_greeted: str | None, hour: int, idle_secs: float) -> bool:
    return (hour <= now.hour < 12 and last_greeted != now.date().isoformat()
            and idle_secs < ACTIVE_WITHIN_SECS)


class BriefingPlugin(BasePlugin):
    """One tool that gathers today's weather, calendar, timers and notes, plus the
    optional morning greeting."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS greeted (day TEXT)")
        self.task = asyncio.create_task(self.watch_mornings())

    async def teardown(self):
        self.task.cancel()

    def last_greeted(self) -> str | None:
        row = self.ctx.store.execute("SELECT max(day) FROM greeted").fetchone()
        return row[0]

    async def watch_mornings(self):
        while True:
            await asyncio.sleep(CHECK_EVERY_SECS)
            if self.ctx.settings.get("morning_greeting") and greeting_due(
                    datetime.now(), self.last_greeted(), self.ctx.settings.get("greeting_hour"),
                    seconds_since_input()):
                self.ctx.store.execute("INSERT INTO greeted VALUES (?)", (date.today().isoformat(),))
                await self.ctx.bus.publish("ask", GREETING)

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="today",
                description=(
                    "Everything about today in one call: weather, calendar events, timers and "
                    "reminders, and notes. Call it when the user says good morning or asks for a "
                    "briefing or how their day looks, then summarize it in three or four short "
                    "spoken sentences: weather first, then what is due today."
                ),
                input_schema={"type": "object", "properties": {}},
                handler=self.today,
            ),
        ]

    async def today(self, args: dict) -> ToolResult:
        parts = [f"Now: {datetime.now():%A %d %B %Y, %H:%M}"]
        for title, tool in SECTIONS:
            result = await self.ctx.run_tool(tool, {})
            if not result.is_error:
                parts.append(f"{title}:\n{result.content}")
        return ToolResult("\n\n".join(parts), untrusted=True)

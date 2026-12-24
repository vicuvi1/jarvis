"""Daily briefing: collects what other plugins know about today in one tool call, so Claude
can say it in a few natural sentences without four separate tool round trips.

Morning greeting: once a day, between greeting_hour and noon, the first time the user is at
the PC (a key press or mouse move in the last minute), the plugin asks Jarvis for the
briefing, as if the user had said "Good morning".
"""
import asyncio
from datetime import date, datetime

from core.failures import REASONS
from core.idle import seconds_since_input
from core.plugin import BasePlugin, Tool, ToolResult

SECTIONS = [
    ("Weather", "weather__forecast"),
    ("Calendar today", "google__calendar_today"),
    ("To-do today", "todo__list"),
    ("Timers and reminders", "timers__list"),
    ("Notes", "notes__list_notes"),
    ("Flashcards to review today", "study__decks"),
    ("Noticed while Jarvis was quiet (night, do not disturb)", "watchers__missed"),
]
TOOL_ARGS = {"todo__list": {"today": True}, "study__decks": {"due": True}}
ONLY_IF_ANY = ("study__decks",)
NOT_SET_UP = ("not_set_up", "no_location")

CHECK_EVERY_SECS = 60
ACTIVE_WITHIN_SECS = 60
GREETING = "Good morning! (Automatic morning briefing.)"


def greeting_due(now: datetime, last_greeted: str | None, hour: int, idle_secs: float) -> bool:
    return (hour <= now.hour < 12 and last_greeted != now.date().isoformat()
            and idle_secs < ACTIVE_WITHIN_SECS)


class BriefingPlugin(BasePlugin):
    """One tool that gathers today's weather, calendar, timers and notes, plus the
    optional morning greeting."""

    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS greeted (day TEXT)")
        self.task = asyncio.create_task(self.watch_mornings())
        self.unsubscribe = self.ctx.bus.subscribe("greeted", self.on_greeted)

    async def teardown(self):
        self.task.cancel()
        self.unsubscribe()

    async def on_greeted(self, day: str):
        """The wake-up alarm already gave today's briefing."""
        self.ctx.store.execute("INSERT INTO greeted VALUES (?)", (day,))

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
                    "Everything about today in one call: weather, calendar events, to-dos, timers and "
                    "reminders, notes, flashcards to review, and what Jarvis noticed while it was quiet. Call it when "
                    "the user says good morning or asks for a briefing or how their day looks, "
                    "then summarize it in three or four short "
                    "spoken sentences: weather first, then what is due today, then "
                    "anything noticed while Jarvis was quiet."
                ),
                input_schema={"type": "object", "properties": {}},
                handler=self.today,
            ),
        ]

    async def today(self, args: dict) -> ToolResult:
        """What isn't set up yet (no city, no Google client) is left out. A part that failed
        is named with its reason, so an unreadable calendar never sounds like a free day."""
        parts = [f"Now: {datetime.now():%A %d %B %Y, %H:%M}"]
        for title, tool in SECTIONS:
            result = await self.ctx.run_tool(tool, {"background": True, **TOOL_ARGS.get(tool, {})})
            if result.empty and tool in ONLY_IF_ANY:
                continue
            if not result.is_error:
                parts.append(f"{title}:\n{result.content}")
            elif result.reason in REASONS and result.reason not in NOT_SET_UP:
                parts.append(f"{title}: couldn't be read right now ({result.content}) "
                             "Don't say it is empty.")
        return ToolResult("\n\n".join(parts), untrusted=True)

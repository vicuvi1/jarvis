"""Daily briefing: collects what other plugins know about today in one tool call, so Claude
can say it in a few natural sentences without four separate tool round trips.

Morning greeting: once a day, between greeting_hour and noon, the first time the user is at
the PC (a key press or mouse move in the last minute), the plugin asks Jarvis for the
briefing, as if the user had said "Good morning".
"""
import asyncio
from datetime import date, datetime, timedelta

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
EVENING = [
    ("Background jobs", "tasks__list"),
    ("Still open for today", "todo__list"),
    ("Promises", "memory__commitments"),
    ("Goals", "goals__list"),
    ("Habits", "habits__list"),
    ("Calendar, today and tomorrow", "google__calendar_events"),
]
WEEK = [
    ("Background jobs", "tasks__list"),
    ("Goals", "goals__list"),
    ("Habits", "habits__list"),
    ("Promises", "memory__commitments"),
    ("Calendar, the coming week", "google__calendar_events"),
]
EVENING_REVIEW = "Do my evening review. (Automatic, at the time I set.)"
WEEKLY_REVIEW = "Do my weekly review. (Automatic, on Sunday at the time I set.)"
SUNDAY = 6
BOARD_LINES = 8
TOOL_ARGS = {"todo__list": {"today": True}, "study__decks": {"due": True}}
ONLY_IF_ANY = ("study__decks",)
NOT_SET_UP = ("not_set_up", "no_location")

CHECK_EVERY_SECS = 60
REVIEW_WITHIN = timedelta(hours=2)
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
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS reviewed (day TEXT)")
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

    async def review_when_due(self):
        """The evening review each day and the weekly one on Sunday, at the times the user set."""
        await self.start_review("evening_review", EVENING_REVIEW)
        if datetime.now().weekday() == SUNDAY:
            await self.start_review("weekly_review", WEEKLY_REVIEW)

    async def start_review(self, setting: str, question: str):
        """Once that day, within two hours of the time, while the user is at the PC."""
        now = datetime.now()
        try:
            at = datetime.strptime(self.ctx.settings.get(setting).strip(), "%H:%M")
        except ValueError:
            return
        start = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
        done = f"{now.date().isoformat()} {setting}"
        if (not start <= now < start + REVIEW_WITHIN or seconds_since_input() > ACTIVE_WITHIN_SECS
                or self.ctx.is_private()
                or self.ctx.store.execute("SELECT 1 FROM reviewed WHERE day = ?", (done,)).fetchone()):
            return
        self.ctx.store.execute("INSERT INTO reviewed VALUES (?)", (done,))
        await self.ctx.bus.publish("ask", question)

    async def watch_mornings(self):
        while True:
            await asyncio.sleep(CHECK_EVERY_SECS)
            try:
                await self.review_when_due()
                if (
                    not self.ctx.is_private()
                    and self.ctx.settings.get("morning_greeting")
                    and greeting_due(
                        datetime.now(), self.last_greeted(), self.ctx.settings.get("greeting_hour"),
                        seconds_since_input(),
                    )
                ):
                    self.ctx.store.execute("INSERT INTO greeted VALUES (?)", (date.today().isoformat(),))
                    await self.ctx.bus.publish("ask", GREETING)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - keep daily watcher alive
                self.ctx.log.warning(f"Briefing loop tick failed: {type(error).__name__}")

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
            Tool(name="evening", handler=self.evening, input_schema={"type": "object", "properties": {}},
                 description=(
                     "Everything for an evening review in one call: jobs, what is still open today, promises, goals, "
                     "habits and tomorrow's calendar. Call it when the user asks for their evening or daily review. Say "
                     "in three short sentences what got done, what is still open and what comes first tomorrow, then ask one "
                     "question: whether to move an open thing to tomorrow.")),
            Tool(name="week", handler=self.week, input_schema={"type": "object", "properties": {}},
                 description=(
                     "Everything for a weekly review in one call: jobs, goals, habits, promises, what the AI cost, and the "
                     "calendar of the coming week. Call it for a weekly review. Say the two things that matter most out "
                     "loud, and write the rest as a table per topic: what went well, what is behind, what comes.")),
        ]

    async def evening(self, args: dict) -> ToolResult:
        return await self.collect(EVENING, {"todo__list": {"today": True}, "google__calendar_events": {"days": 1}})

    async def week(self, args: dict) -> ToolResult:
        """Also puts what it found on the report board, a card per topic."""
        cards = []
        result = await self.collect(WEEK, {"google__calendar_events": {"days": 7}},
                                    [self.cost_line(datetime.now() - timedelta(days=7))], cards)
        if cards:
            await self.ctx.bus.publish("board", {"title": "Your week", "cards": cards, "sources": []})
        return result

    async def today(self, args: dict) -> ToolResult:
        return await self.collect(SECTIONS, TOOL_ARGS)

    def cost_line(self, since: datetime) -> str:
        spent = sum(row[1] or 0 for row in self.ctx.spend(since.timestamp()))
        return f"What the AI cost in this time: ${spent:.2f}"

    async def collect(self, sections: list, tool_args: dict, more: list = (),
                      cards: list | None = None) -> ToolResult:
        """What isn't set up yet (no city, no Google client) is left out. A part that failed
        is named with its reason, so an unreadable calendar never sounds like a free day."""
        parts = [f"Now: {datetime.now():%A %d %B %Y, %H:%M}", *more]
        outcomes = await asyncio.gather(
            *(self.ctx.run_tool(tool, {"background": True, **tool_args.get(tool, {})})
              for _, tool in sections),
            return_exceptions=True,
        )
        for (title, tool), result in zip(sections, outcomes, strict=True):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                self.ctx.log.warning(f"Briefing section {tool} failed: {type(result).__name__}")
                continue
            if result.empty and tool in ONLY_IF_ANY:
                continue
            if not result.is_error:
                parts.append(f"{title}:\n{result.content}")
                if cards is not None and not result.empty:
                    lines = [line.strip("-• ") for line in result.content.splitlines() if line.strip()]
                    cards.append({"kind": "list", "title": title, "points": [line[:160] for line in lines[:BOARD_LINES]]})
            elif result.reason in REASONS and result.reason not in NOT_SET_UP:
                parts.append(f"{title}: couldn't be read right now ({result.content}) "
                             "Don't say it is empty.")
        return ToolResult("\n\n".join(parts), untrusted=True)

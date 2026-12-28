"""Habits: which days the user did what, with streaks. A habit is daily, or some times a week."""
import asyncio
import re
import time
from datetime import date, datetime, timedelta

from core.alerts import Alert
from core.idle import seconds_since_input
from core.loops import keep_running
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

LOOK_EVERY_SECS = 120
ACTIVE_WITHIN_SECS = 300
REMIND_FOR_HOURS = 3
MOST_CHARS = 80
SMALL = {"the", "and", "for", "today", "did", "went", "yesterday", "have", "just", "done", "with"}


def words(text: str) -> set[str]:
    return {word for word in re.findall(r"\w+", text.lower()) if len(word) > 2 and word not in SMALL}


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def streak(days: set[date], per_week: int, today: date) -> int:
    """Days in a row for a daily habit (per_week 7), else weeks in a row that reached per_week.
    Today, or this week, counts once it is done and never breaks the streak while it is open."""
    count = 0
    if per_week >= 7:
        day = today if today in days else today - timedelta(days=1)
        while day in days:
            count, day = count + 1, day - timedelta(days=1)
        return count
    week = monday(today)
    if sum(monday(day) == week for day in days) < per_week:
        week -= timedelta(days=7)
    while sum(monday(day) == week for day in days) >= per_week:
        count, week = count + 1, week - timedelta(days=7)
    return count


class HabitsPlugin(BasePlugin):
    async def setup(self):
        db = self.ctx.store
        db.execute("CREATE TABLE IF NOT EXISTS habits (id INTEGER PRIMARY KEY, name TEXT, per_week INTEGER, created REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS days (habit INTEGER, day TEXT, PRIMARY KEY (habit, day))")
        self.reminded = ""
        self.watching = asyncio.create_task(keep_running("habits", self.look, LOOK_EVERY_SECS))

    async def teardown(self):
        self.watching.cancel()

    def everything(self, today: date | None = None) -> list[dict]:
        """{id, name, per_week, today, this_week, streak, week: seven booleans, Monday first}."""
        today, found = today or date.today(), []
        for number, name, per_week in self.ctx.store.execute("SELECT id, name, per_week FROM habits ORDER BY id").fetchall():
            days = {date.fromisoformat(day) for (day,) in
                    self.ctx.store.execute("SELECT day FROM days WHERE habit = ?", (number,))}
            week = [monday(today) + timedelta(days=offset) in days for offset in range(7)]
            found.append({"id": number, "name": name, "per_week": per_week, "today": today in days,
                          "this_week": sum(week), "streak": streak(days, per_week, today), "week": week})
        return found

    def add(self, name: str, per_week: int = 7) -> int:
        return self.ctx.store.execute("INSERT INTO habits (name, per_week, created) VALUES (?, ?, ?)", (
            name.strip()[:MOST_CHARS], min(max(int(per_week), 1), 7), time.time())).lastrowid

    def tick(self, habit_id: int, day: date | None = None, done: bool = True):
        day = (day or date.today()).isoformat()
        if done:
            self.ctx.store.execute("INSERT OR IGNORE INTO days VALUES (?, ?)", (habit_id, day))
        else:
            self.ctx.store.execute("DELETE FROM days WHERE habit = ? AND day = ?", (habit_id, day))

    def delete(self, habit_id: int):
        self.ctx.store.execute("DELETE FROM days WHERE habit = ?", (habit_id,))
        self.ctx.store.execute("DELETE FROM habits WHERE id = ?", (habit_id,))

    def habit(self, habit_id) -> dict | None:
        return next((habit for habit in self.everything() if habit["id"] == habit_id), None)

    def progress(self, habit: dict) -> str:
        unit = "day" if habit["per_week"] >= 7 else "week"
        run = f"{habit['streak']} {unit}{'' if habit['streak'] == 1 else 's'} in a row"
        now = ("done today" if habit["today"] else "still open today") if unit == "day" else \
            f"{habit['this_week']} of {habit['per_week']} this week"
        return f"{now}, {run}" if habit["streak"] else now

    async def look(self):
        """The evening reminder, once a day. A habit of some times a week only when it gets tight."""
        try:
            at = datetime.strptime(self.ctx.settings.get("remind_at").strip(), "%H:%M")
        except ValueError:
            return
        now = datetime.now()
        start = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
        today = now.date().isoformat()
        if (self.reminded == today or not start <= now < start + timedelta(hours=REMIND_FOR_HOURS)
                or self.ctx.is_private() or seconds_since_input() > ACTIVE_WITHIN_SECS):
            return
        self.reminded = today
        days_left = 7 - now.weekday()
        still = [habit["name"] for habit in self.everything()
                 if not habit["today"] and habit["per_week"] - habit["this_week"] >= days_left]
        if still:
            await self.ctx.bus.publish("announce", Alert(f"Still open today: {', '.join(still)}.", "reminder"))

    def prompt_context(self) -> str:
        habits = self.everything()
        return "" if not habits else "\n".join([
            "Habits the user tracks, as [id] name. When they say they did one, call habits__tick.",
            *(f"[{habit['id']}] {habit['name']} ({habit['per_week']} a week)" for habit in habits)])

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"(?:how are|show(?: me)?|what are) my habits(?: going| doing)?", r"my habits"],
                   handler=self.list_intent, examples=["How are my habits?"]),
            Intent(patterns=[r"i (?:just )?(?:did|went to|have done|finished)(?: my| the)? (?P<what>[\w' -]{2,60}?)"
                             r"(?: (?P<when>today|yesterday))?"],
                   handler=self.did_intent, last=True, examples=["I went to the gym"]),
        ]

    async def list_intent(self, match: IntentMatch) -> str:
        habits = self.everything()
        if not habits:
            return "You track no habits yet. Say, for example: track a habit, gym three times a week."
        return " ".join(f"{habit['name'].capitalize()}: {self.progress(habit)}." for habit in habits[:5])

    async def did_intent(self, match: IntentMatch) -> str | None:
        """Only when the words are those of exactly one habit, at most one more, or at least half of
        its words ("I went to bed" is not "read before bed"); else Claude answers."""
        said = words(match.groups["what"])
        fits = [habit for habit in self.everything() if said and words(habit["name"])
                and (said <= words(habit["name"]) and len(said) * 2 >= len(words(habit["name"]))
                     or words(habit["name"]) <= said and len(said) <= len(words(habit["name"])) + 1)]
        if len(fits) != 1:
            return None
        day = date.today() - timedelta(days=(match.groups.get("when") or "").lower() == "yesterday")
        self.tick(fits[0]["id"], day)
        return f"Nice. {fits[0]['name'].capitalize()}: {self.progress(self.habit(fits[0]['id']))}."

    def tools(self) -> list[Tool]:
        one = {"id": {"type": "integer", "description": "The habit's [id]."}}
        return [
            Tool(name="add", description="Start tracking a habit. per_week: how many days a week (7: every day).",
                 input_schema={"type": "object", "required": ["name"], "properties": {
                     "name": {"type": "string", "description": "Short, like gym or read before bed."},
                     "per_week": {"type": "integer", "minimum": 1, "maximum": 7, "default": 7}}}, handler=self.add_tool),
            Tool(name="list", description="The user's habits with streaks and this week.",
                 input_schema={"type": "object", "properties": {}}, handler=self.list_tool),
            Tool(name="tick", description="The user did a habit today, or on day (YYYY-MM-DD). done false takes it back.",
                 input_schema={"type": "object", "required": ["id"], "properties": {
                     **one, "day": {"type": "string", "default": ""}, "done": {"type": "boolean", "default": True}}},
                 handler=self.tick_tool),
            Tool(name="delete", description="Stop tracking a habit and delete its days.", risk="confirm",
                 check_first=lambda args: None if self.habit(args.get("id")) else "There is no such habit.",
                 confirm_prompt=lambda args: f"Delete the habit {(self.habit(args.get('id')) or {}).get('name', '')} and its days?",
                 input_schema={"type": "object", "required": ["id"], "properties": one}, handler=self.delete_tool),
        ]

    async def add_tool(self, args: dict) -> ToolResult:
        name = str(args.get("name", "")).strip()
        if not name:
            return ToolResult("The habit needs a name.", is_error=True)
        return ToolResult(f"Tracked as habit [{self.add(name, args.get('per_week') or 7)}].")

    async def list_tool(self, args: dict) -> ToolResult:
        habits = self.everything()
        return ToolResult("\n".join(f"[{habit['id']}] {habit['name']}: {self.progress(habit)}" for habit in habits)
                          or "No habits yet.", empty=not habits)

    async def tick_tool(self, args: dict) -> ToolResult:
        try:
            day = date.fromisoformat(args["day"]) if args.get("day") else date.today()
        except ValueError:
            return ToolResult("day must look like 2027-01-31.", is_error=True)
        if not self.habit(args.get("id")) or day > date.today():
            return ToolResult("There is no such habit, or that day is still to come.", is_error=True)
        self.tick(args["id"], day, args.get("done", True))
        return ToolResult(self.progress(self.habit(args["id"])))

    async def delete_tool(self, args: dict) -> ToolResult:
        if not self.habit(args.get("id")):
            return ToolResult("There is no such habit.", is_error=True)
        self.delete(args["id"])
        return ToolResult("Deleted.")

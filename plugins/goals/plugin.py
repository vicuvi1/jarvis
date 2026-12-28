"""Goals: what the user works towards, the sessions they did, and a weekly check-in.

Sessions go into the calendar through google__calendar_add_event, which asks for a yes each time;
this plugin itself only keeps the goals and counts.
"""
import asyncio
import re
import time
from datetime import date, datetime, timedelta

from core.alerts import Alert
from core.idle import seconds_since_input
from core.loops import keep_running
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

LOOK_EVERY_SECS = 600
ACTIVE_WITHIN_SECS = 120
CHECK_IN_HOUR = 18
MOST_CHARS = 200


def monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def hours(minutes: int) -> str:
    whole, rest = divmod(minutes, 60)
    parts = [f"{whole} hour{'' if whole == 1 else 's'}"] if whole else []
    return " and ".join(parts + ([f"{rest} minutes"] if rest or not whole else []))


class GoalsPlugin(BasePlugin):
    async def setup(self):
        db = self.ctx.store
        db.execute("CREATE TABLE IF NOT EXISTS goals (id INTEGER PRIMARY KEY, text TEXT, due TEXT, "
                   "per_week INTEGER, created REAL, done REAL)")
        db.execute("CREATE TABLE IF NOT EXISTS sessions (goal INTEGER, ts REAL, minutes INTEGER, note TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS check_ins (day TEXT)")
        self.watching = asyncio.create_task(keep_running("goals", self.look, LOOK_EVERY_SECS))

    async def teardown(self):
        self.watching.cancel()

    def everything(self, today: date | None = None) -> list[dict]:
        """The open goals: {id, text, due, per_week, this_week, sessions, minutes, last}."""
        week = datetime.combine(monday(today or date.today()), datetime.min.time()).timestamp()
        rows = self.ctx.store.execute(
            "SELECT g.id, g.text, g.due, g.per_week, COALESCE(SUM(s.ts >= ?), 0), COUNT(s.ts), "
            "COALESCE(SUM(s.minutes), 0), MAX(s.ts) FROM goals g LEFT JOIN sessions s ON s.goal = g.id "
            "WHERE g.done IS NULL GROUP BY g.id ORDER BY g.due IS NULL, g.due, g.id", (week,))
        names = ("id", "text", "due", "per_week", "this_week", "sessions", "minutes", "last")
        return [dict(zip(names, row)) for row in rows]

    def progress(self, goal: dict, today: date | None = None) -> str:
        today, parts = today or date.today(), []
        if goal["per_week"]:
            parts.append(f"{goal['this_week']} of {goal['per_week']} sessions this week")
        elif goal["sessions"]:
            parts.append(f"{goal['this_week']} session{'' if goal['this_week'] == 1 else 's'} this week")
        if goal["due"]:
            left = (date.fromisoformat(goal["due"]) - today).days
            parts.append("due today" if left == 0 else f"{left} days left" if left > 1 else
                         "one day left" if left == 1 else f"{-left} days late")
        if goal["minutes"]:
            parts.append(f"{hours(goal['minutes'])} so far")
        return ", ".join(parts) or "not started yet"

    def add(self, text: str, due: str = "", per_week: int = 0) -> int:
        return self.ctx.store.execute(
            "INSERT INTO goals (text, due, per_week, created) VALUES (?, ?, ?, ?)",
            (text.strip()[:MOST_CHARS], due or None, per_week, time.time())).lastrowid

    def log(self, goal_id: int, minutes: int = 0, note: str = ""):
        self.ctx.store.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)", (goal_id, time.time(), minutes, note[:MOST_CHARS]))

    def finish(self, goal_id: int):
        self.ctx.store.execute("UPDATE goals SET done = ? WHERE id = ?", (time.time(), goal_id))

    def delete(self, goal_id: int):
        self.ctx.store.execute("DELETE FROM sessions WHERE goal = ?", (goal_id,))
        self.ctx.store.execute("DELETE FROM goals WHERE id = ?", (goal_id,))

    def goal(self, goal_id) -> dict | None:
        return next((goal for goal in self.everything() if goal["id"] == goal_id), None)

    def named(self, words: str) -> dict | None:
        """The one open goal that shares the most words with what the user said; None when unsure."""
        said = {word for word in re.findall(r"\w+", words.lower()) if len(word) > 2}
        scored = sorted(((len(said & set(re.findall(r"\w+", goal["text"].lower()))), goal["id"])
                         for goal in self.everything()), reverse=True)
        if not scored or not scored[0][0] or len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None
        return self.goal(scored[0][1])

    async def look(self):
        """The weekly check-in: only goals with a plan that is behind, in one sentence."""
        now = datetime.now()
        if (not self.ctx.settings.get("check_in") or f"{now:%A}" != self.ctx.settings.get("check_in_day")
                or now.hour < CHECK_IN_HOUR or self.ctx.is_private() or seconds_since_input() > ACTIVE_WITHIN_SECS):
            return
        today = now.date().isoformat()
        if self.ctx.store.execute("SELECT 1 FROM check_ins WHERE day = ?", (today,)).fetchone():
            return
        self.ctx.store.execute("INSERT INTO check_ins VALUES (?)", (today,))
        behind = [goal for goal in self.everything() if goal["this_week"] < goal["per_week"]]
        if behind:
            said = "; ".join(f"{goal['text']}, {goal['this_week']} of {goal['per_week']} sessions" for goal in behind[:3])
            await self.ctx.bus.publish("announce", Alert(
                f"Your goals this week: {said}. Shall we plan next week? Say “plan my goals”.", "reminder"))

    def prompt_context(self) -> str:
        goals = self.everything()
        if not goals:
            return ""
        return "\n".join([
            "The user's goals, as [id] goal (planned sessions a week). When they tell you they worked on one, call "
            "goals__log_session. To plan sessions, look at google__calendar_events, propose free times in one sentence, "
            "and after they agree add each with google__calendar_add_event.",
            *(f"[{goal['id']}] {goal['text']}" + (f" (due {goal['due']})" if goal["due"] else "")
              + (f" ({goal['per_week']} a week)" if goal["per_week"] else "") for goal in goals)])

    def intents(self) -> list[Intent]:
        return [
            Intent(patterns=[r"(?:how are|how's|how is|what are|show(?: me)?) my goals?(?: going| doing)?", r"my goals"],
                   handler=self.list_intent, examples=["How are my goals going?"]),
            Intent(patterns=[r"i (?:just )?worked (?:for )?(?:(?P<half>half an hour)|(?P<n>\d+|an?|one|two|three|four|five) "
                             r"(?P<unit>minutes?|hours?)) on (?:my |the )?(?P<goal>.+)"],
                   handler=self.worked_intent, examples=["I worked an hour on the thesis"]),
        ]

    async def list_intent(self, match: IntentMatch) -> str:
        goals = self.everything()
        if not goals:
            return "You have no goals yet. Tell me one, like: my goal is to read twelve books this year."
        return " ".join(f"{goal['text'][0].upper()}{goal['text'][1:]}: {self.progress(goal)}." for goal in goals[:4])

    async def worked_intent(self, match: IntentMatch) -> str | None:
        goal = self.named(match.groups["goal"])
        if not goal:
            return None
        if match.groups.get("half"):
            minutes = 30
        else:
            count = match.groups["n"].lower()
            number = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}.get(count) or int(count)
            minutes = number * (60 if match.groups["unit"].lower().startswith("hour") else 1)
        self.log(goal["id"], minutes)
        return f"Noted. {goal['text'][0].upper()}{goal['text'][1:]}: {self.progress(self.goal(goal['id']))}."

    def tools(self) -> list[Tool]:
        one = {"id": {"type": "integer", "description": "The goal's [id]."}}
        return [
            Tool(name="add", description="Save a goal the user wants to work towards. due is YYYY-MM-DD, or empty. per_week is "
                                         "how many sessions a week they plan (0: none). Ask once if they want sessions planned.",
                 input_schema={"type": "object", "required": ["text"], "properties": {
                     "text": {"type": "string"}, "due": {"type": "string", "default": ""},
                     "per_week": {"type": "integer", "minimum": 0, "maximum": 14, "default": 0}}}, handler=self.add_tool),
            Tool(name="list", description="The user's goals with this week's sessions and the days left.",
                 input_schema={"type": "object", "properties": {}}, handler=self.list_tool),
            Tool(name="log_session", description="The user worked on a goal.",
                 input_schema={"type": "object", "required": ["id"], "properties": {
                     **one, "minutes": {"type": "integer", "minimum": 0, "maximum": 1440, "default": 0},
                     "note": {"type": "string", "default": ""}}}, handler=self.log_tool),
            Tool(name="finish", description="The user reached a goal: it leaves the list, its sessions are kept.",
                 input_schema={"type": "object", "required": ["id"], "properties": one}, handler=self.finish_tool),
            Tool(name="delete", description="Delete a goal and its sessions.", risk="confirm",
                 check_first=lambda args: None if self.goal(args.get("id")) else "There is no such goal.",
                 confirm_prompt=lambda args: f"Delete the goal {(self.goal(args.get('id')) or {}).get('text', '')} and its sessions?",
                 input_schema={"type": "object", "required": ["id"], "properties": one}, handler=self.delete_tool),
        ]

    async def add_tool(self, args: dict) -> ToolResult:
        text, due = str(args.get("text", "")).strip(), str(args.get("due") or "")
        try:
            due = date.fromisoformat(due).isoformat() if due else ""
        except ValueError:
            return ToolResult("due must be a date like 2027-06-01.", is_error=True)
        if not text:
            return ToolResult("Say what the goal is.", is_error=True)
        number = self.add(text, due, int(args.get("per_week") or 0))
        return ToolResult(f"Saved as goal [{number}].")

    async def list_tool(self, args: dict) -> ToolResult:
        goals = self.everything()
        return ToolResult("\n".join(f"[{goal['id']}] {goal['text']}: {self.progress(goal)}" for goal in goals)
                          or "No goals yet.", empty=not goals)

    async def log_tool(self, args: dict) -> ToolResult:
        if not self.goal(args.get("id")):
            return ToolResult("There is no such goal.", is_error=True)
        self.log(args["id"], int(args.get("minutes") or 0), str(args.get("note") or ""))
        return ToolResult(self.progress(self.goal(args["id"])))

    async def finish_tool(self, args: dict) -> ToolResult:
        goal = self.goal(args.get("id"))
        if not goal:
            return ToolResult("There is no such goal.", is_error=True)
        self.finish(goal["id"])
        return ToolResult(f"Finished: {goal['text']}. Congratulate them.")

    async def delete_tool(self, args: dict) -> ToolResult:
        if not self.goal(args.get("id")):
            return ToolResult("There is no such goal.", is_error=True)
        self.delete(args["id"])
        return ToolResult("Deleted.")

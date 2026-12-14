"""Routines: a name the user says ("work mode") runs a saved list of other plugins' tools.

Habits: the plugin also looks through what the user said in the last weeks. Commands said
together (within a few minutes) on several different days are offered once as a routine;
if the user agrees, Claude saves it with the normal save tool, which asks for a yes. One
request made at about the same time on several days is offered as a schedule.

Schedules: a routine, or a job for the background worker (the tasks plugin), can run by
itself at a time of day on chosen weekdays (core/schedule.py). A routine or job missed while
the PC slept runs late, up to 3 hours, and says so; a scheduled question is only asked on
time. What was skipped is told once.
"""
import asyncio
import json
import re
import time
from datetime import date, datetime, timedelta
from itertools import combinations

from core.loops import keep_running
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.schedule import ON_TIME, at, decide, missed, retry_after

MAX_STEPS = 10
NEVER_MATCHES = r"(?!)"
STEPS_SCHEMA = {
    "type": "array",
    "minItems": 1,
    "maxItems": MAX_STEPS,
    "items": {
        "type": "object",
        "properties": {
            "tool": {"type": "string", "description": "Full tool name, e.g. system__set_volume"},
            "args": {"type": "object", "description": "That tool's arguments"},
        },
        "required": ["tool"],
    },
}
HABIT_CHECK_SECS = 10 * 60
HABIT_DAYS = 30
HABIT_MIN_DAYS = 3
SESSION_GAP_SECS = 180
GROUP_SIZES = (2, 3, 4)
COMMAND_MAX_WORDS = 8
JUST_NOW_SECS = 15 * 60
OFFER_EVERY_SECS = 24 * 3600
OFFER_OPEN_SECS = 10 * 60
QUESTION_START = re.compile(
    r"(?:what|who|when|where|why|how|which|is|are|am|was|do|does|did|can|could|will|would|"
    r"should|tell me|explain)\b")
NOT_COMMANDS = {"yes", "no", "okay", "ok", "thanks", "thank you", "stop", "cancel", "never mind",
                "let's talk", "that's all", "good morning", "good night", "hello", "hi", "hey",
                "bye", "undo", "undo that", "next", "pause", "play", "repeat that"}
SAME_TIME_MINUTES = 45
REQUEST_MAX_WORDS = 12
SCHEDULE_CHECK_SECS = 30
SCHEDULE_LATE_MINUTES = 10
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
CLOCK_TIME = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
NAME_SCHEMA = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}


def clean_name(name: str) -> str:
    """ "The Work Mode routine." -> "work mode": how names are stored and compared."""
    name = re.sub(r"[^\w\s']", "", name.lower()).strip()
    name = re.sub(r"^(?:the|my) ", "", name)
    return re.sub(r" routine$", "", name).strip()


def as_command(text: str) -> str | None:
    """The sentence in a form that compares ("Open Spotify." -> "open spotify"), or None
    when it is not a short command: a question, an answer like "yes", or a long sentence."""
    if text.strip().endswith("?"):
        return None
    words = re.sub(r"[^\w\s']", "", text.lower()).split()
    sentence = " ".join(words)
    if not words or len(words) > COMMAND_MAX_WORDS or sentence in NOT_COMMANDS:
        return None
    return None if QUESTION_START.match(sentence) else sentence


def repeated_groups(messages: list[tuple[float, str]],
                    min_days: int = HABIT_MIN_DAYS) -> list[tuple[tuple[str, ...], float]]:
    """Groups of 2 to 4 commands the user said together on at least min_days different days,
    as (the commands, when the last such time began). Biggest group first, then the
    one seen on the most days. "Together" means no pause longer than SESSION_GAP_SECS."""
    sessions, last_ts = [], 0.0
    for ts, text in messages:
        if ts - last_ts > SESSION_GAP_SECS:
            sessions.append((ts, set()))
        command = as_command(text)
        if command:
            sessions[-1][1].add(command)
        last_ts = ts
    days: dict[tuple[str, ...], set[date]] = {}
    seen: dict[tuple[str, ...], float] = {}
    for ts, commands in sessions:
        if len(commands) > max(GROUP_SIZES):
            continue
        for size in GROUP_SIZES:
            for group in combinations(sorted(commands), size):
                days.setdefault(group, set()).add(date.fromtimestamp(ts))
                seen[group] = ts
    often = [group for group in days if len(days[group]) >= min_days]
    often.sort(key=lambda group: (len(group), len(days[group])), reverse=True)
    return [(group, seen[group]) for group in often]


def minute_of_day(ts: float) -> int:
    when = datetime.fromtimestamp(ts)
    return when.hour * 60 + when.minute


def repeated_requests(messages: list[tuple[float, str]],
                      min_days: int = HABIT_MIN_DAYS) -> list[tuple[str, float]]:
    """Single requests and questions said at about the same time of day on at least min_days
    different days, as (the request, when it was last said), the most frequent first."""
    said: dict[str, list[float]] = {}
    for ts, text in messages:
        words = re.sub(r"[^\w\s']", "", text.lower().replace("’", "'")).split()
        sentence = " ".join(words)
        if 2 <= len(words) <= REQUEST_MAX_WORDS and sentence not in NOT_COMMANDS:
            said.setdefault(sentence, []).append(ts)
    often = []
    for sentence, times in said.items():
        last = max(times)
        days = {date.fromtimestamp(ts) for ts in times
                if abs(minute_of_day(ts) - minute_of_day(last)) <= SAME_TIME_MINUTES}
        if len(days) >= min_days:
            often.append((len(days), sentence, last))
    return [(sentence, last) for _, sentence, last in sorted(often, reverse=True)]


def clock_text(ts: float) -> str:
    """The time of day, rounded to five minutes: "08:05"."""
    minutes = round(minute_of_day(ts) / 5) * 5 % (24 * 60)
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def spoken_list(commands: tuple[str, ...]) -> str:
    quoted = [f'"{command}"' for command in commands]
    return ", ".join(quoted[:-1]) + f" and {quoted[-1]}"


def days_text(days: list[int]) -> str:
    """[0, 1, 2, 3, 4] -> "on weekdays"; [4] -> "on Friday"."""
    if len(days) == 7:
        return "every day"
    if days == [0, 1, 2, 3, 4]:
        return "on weekdays"
    if days == [5, 6]:
        return "on weekends"
    return "on " + ", ".join(DAY_NAMES[day] for day in days)


def schedule_due(now: datetime, minutes: int, days: list[int], last_run: str | None) -> bool:
    """True from the scheduled minute until SCHEDULE_LATE_MINUTES later, once per day."""
    return any(decide("ask", due, now) == "run"
               for due in missed(minutes, days, last_time(last_run, minutes, now), now))


def last_time(last_run: str | None, minutes: int, now: datetime) -> datetime:
    """When the schedule last ran. Old rows keep a date; a new schedule looks back only
    as far as one that is on time."""
    if not last_run:
        return now - ON_TIME - timedelta(seconds=1)
    if len(last_run) == 10:
        return at(datetime.fromisoformat(last_run), minutes)
    return datetime.fromisoformat(last_run)


def label(kind: str, what: str) -> str:
    return {"routine": f"routine {what}", "task": f"job: {what}"}.get(kind, f'"{what}"')


def step_label(tool: str) -> str:
    """ "system__open_app" -> "open app", for the spoken reply."""
    return tool.split("__", 1)[-1].replace("_", " ")


class RoutinesPlugin(BasePlugin):
    """Saves routines and runs them, by name without Claude or as a tool for Claude."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS routines (name TEXT PRIMARY KEY, steps TEXT)"
        )
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS offered (commands TEXT PRIMARY KEY, ts REAL)"
        )
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS schedules (id INTEGER PRIMARY KEY, kind TEXT, "
            "what TEXT, minutes INTEGER, days TEXT, last_run TEXT)"
        )
        self.by_name = Intent(patterns=[self.name_pattern()], handler=self.run_intent)
        db = self.ctx.store
        if "token" not in {r[1] for r in db.execute("PRAGMA table_info(schedules)")}:
            db.execute("ALTER TABLE schedules ADD COLUMN token TEXT")
        db.execute("UPDATE schedules SET token=hex(randomblob(16)) WHERE token IS NULL")
        db.execute("CREATE TABLE IF NOT EXISTS due_jobs (occurrence TEXT PRIMARY KEY, "
                   "schedule TEXT, goal TEXT, attempts INTEGER DEFAULT 0)")
        if "next_try" not in {r[1] for r in db.execute("PRAGMA table_info(due_jobs)")}:
            db.execute("ALTER TABLE due_jobs ADD COLUMN next_try REAL DEFAULT 0")
        self.failures = {}
        self.habits = asyncio.create_task(self.watch_habits())
        self.clock = asyncio.create_task(
            keep_running("schedules", lambda: self.run_due(datetime.now()), SCHEDULE_CHECK_SECS))

    async def teardown(self):
        self.habits.cancel()
        self.clock.cancel()

    async def run_due(self, now: datetime):
        """Run what is due, catch up on what the PC slept through, and tell once what was
        skipped. last_run moves only after a run was delivered."""
        db = self.ctx.store
        skipped = []
        rows = db.execute(
            "SELECT id, kind, what, minutes, days, last_run, token FROM schedules").fetchall()
        for schedule_id, kind, what, minutes, days, last_run, token in rows:
            times = missed(minutes, json.loads(days), last_time(last_run, minutes, now), now)
            if not times:
                continue
            due = times[-1]
            skipped += [f"{label(kind, what)} at {moment:%a %H:%M}" for moment in times[:-1]]
            choice = decide(kind, due, now)
            if choice == "skip":
                skipped.append(f"{label(kind, what)} at {due:%a %H:%M}")
            elif not await self.deliver(schedule_id, kind, what, token, due, choice == "late"):
                continue
            self.failures.pop(schedule_id, None)
            db.execute("UPDATE schedules SET last_run = ? WHERE id = ?",
                       (due.isoformat(timespec="minutes"), schedule_id))
        if skipped:
            await self.ctx.bus.publish("announce", "While Jarvis was asleep or closed I skipped "
                                                   f"{len(skipped)}: " + "; ".join(skipped[-5:]) + ".")
        await self.start_due_jobs()

    async def deliver(self, schedule_id, kind, what, token, due: datetime, late: bool) -> bool:
        """Run one scheduled item. False: it failed and is tried again later (30 s, 2 min,
        10 min), then given up and told."""
        attempts, next_try = self.failures.get(schedule_id, (0, 0.0))
        if time.monotonic() < next_try:
            return False
        note = " (late: Jarvis was asleep or closed)" if late else ""
        try:
            if kind == "task":
                self.ctx.store.execute(
                    "INSERT OR IGNORE INTO due_jobs (occurrence,schedule,goal) VALUES (?,?,?)",
                    (f"{token}/{due.date().isoformat()}", token, what + note))
            elif kind == "ask":
                await self.ctx.bus.publish("ask", what)
            elif kind == "routine":
                said = await self.run_and_tell(what)
                await self.ctx.bus.publish("announce", f"Scheduled{note}: {said}")
            return True
        except Exception:
            self.ctx.log.exception(f"Scheduled {kind} {what!r} failed")
            wait = retry_after(attempts + 1)
            if wait is None:
                await self.ctx.bus.publish("announce", f"The scheduled {label(kind, what)} failed "
                                                       "three times, so I gave up for today.")
                return True
            self.failures[schedule_id] = (attempts + 1, time.monotonic() + wait)
            return False

    async def start_due_jobs(self):
        """Hand saved scheduled jobs to the tasks plugin; the same ID never starts twice."""
        db = self.ctx.store
        pending = db.execute("SELECT occurrence,goal,attempts,next_try FROM due_jobs "
                             "ORDER BY rowid").fetchall()
        for key, goal, attempts, next_try in pending:
            if time.time() < (next_try or 0):
                continue
            result = await self.ctx.run_tool("tasks__start", {"goal": goal, "_occurrence": key})
            if not result.is_error:
                db.execute("DELETE FROM due_jobs WHERE occurrence=?", (key,))
                continue
            wait = retry_after(attempts + 1)
            if wait is None:
                db.execute("DELETE FROM due_jobs WHERE occurrence=?", (key,))
                await self.ctx.bus.publish("announce", f"The scheduled job {goal!r} couldn't "
                                                       f"start, so I gave up. {result.content}")
                continue
            db.execute("UPDATE due_jobs SET attempts=attempts+1, next_try=? WHERE occurrence=?",
                       (time.time() + wait, key))
            if not attempts:
                await self.ctx.bus.publish("announce",
                    f"Scheduled job waiting. I'll retry. {result.content}")

    def schedule_lines(self) -> list[str]:
        rows = self.ctx.store.execute(
            "SELECT id, kind, what, minutes, days FROM schedules ORDER BY minutes").fetchall()
        return [f"[{schedule_id}] {divmod(minutes, 60)[0]:02d}:{minutes % 60:02d} "
                f"{days_text(json.loads(days))}: "
                + {"routine": f"routine {what}", "ask": f"Jarvis answers: {what}"}.get(
                    kind, f"background task: {what}")
                for schedule_id, kind, what, minutes, days in rows]

    async def watch_habits(self):
        while True:
            await asyncio.sleep(HABIT_CHECK_SECS)
            if self.ctx.settings.get("suggest"):
                await self.offer_habit(time.time())

    def offers(self) -> list[tuple[tuple[str, ...], float]]:
        """Every group offered so far with the time of the offer, newest first."""
        rows = self.ctx.store.execute("SELECT commands, ts FROM offered ORDER BY ts DESC")
        return [(tuple(json.loads(commands)), ts) for commands, ts in rows.fetchall()]

    async def offer_habit(self, now: float):
        """Offer one repeated group as a routine: only right after the user said it again
        (so they are there), at most one offer a day, and never the same group, or a part of
        one, twice."""
        if self.ctx.pause_reason():
            return
        offers = self.offers()
        if offers and now - offers[0][1] < OFFER_EVERY_SECS:
            return
        messages = self.ctx.user_messages(now - HABIT_DAYS * 86400)
        for group, last_said in repeated_groups(messages):
            if now - last_said > JUST_NOW_SECS:
                continue
            if any(set(group) <= set(offered) for offered, _ in offers):
                continue
            self.ctx.store.execute("INSERT INTO offered VALUES (?, ?)", (json.dumps(group), now))
            await self.ctx.bus.publish(
                "announce", f"You often say {spoken_list(group)} together. Want one command "
                            "for all of it? Just say: make that a routine.")
            return
        for request, last_said in repeated_requests(messages):
            if now - last_said > JUST_NOW_SECS or any(request in offered for offered, _ in offers):
                continue
            self.ctx.store.execute("INSERT INTO offered VALUES (?, ?)",
                                   (json.dumps([request]), now))
            await self.ctx.bus.publish(
                "announce", f'You often say "{request}" around {clock_text(last_said)}. Want me '
                            "to do it by myself every day? Just say: yes, every day.")
            return

    def names(self) -> list[str]:
        rows = self.ctx.store.execute("SELECT name FROM routines ORDER BY name").fetchall()
        return [name for (name,) in rows]

    def steps(self, name: str) -> list[dict] | None:
        row = self.ctx.store.execute(
            "SELECT steps FROM routines WHERE name = ?", (clean_name(name),)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def name_pattern(self) -> str:
        """Matches "work mode", "start work mode", "run the work mode routine"... for every
        saved name. With no routines it matches nothing."""
        names = "|".join(re.escape(name) for name in self.names())
        if not names:
            return NEVER_MATCHES
        return (rf"(?:(?:run|start|activate|do) )?(?:(?:the|my) )?(?P<name>{names})"
                r"(?: routine)?(?: please)?")

    def refresh_names(self):
        """The router matches the intent's compiled pattern, which holds the saved names:
        rebuild it after a routine is saved or deleted."""
        self.by_name.patterns = [self.name_pattern()]
        self.by_name.compiled = [re.compile(self.by_name.patterns[0], re.IGNORECASE)]

    def intents(self) -> list[Intent]:
        return [self.by_name]

    def tools(self) -> list[Tool]:
        return [
            Tool(name="save",
                 description="Save a routine: a short name the user will say (e.g. \"work "
                             "mode\") and the steps to run in order. Each step is one of your "
                             "other tools by its full name with its arguments, e.g. "
                             "{\"tool\": \"system__set_volume\", \"args\": {\"level\": 30}}. "
                             "Only tools that run without asking the user can be steps. "
                             "Saving under an existing name replaces that routine.",
                 input_schema={"type": "object",
                               "properties": {"name": {"type": "string"}, "steps": STEPS_SCHEMA},
                               "required": ["name", "steps"]},
                 handler=self.save_tool,
                 risk="confirm",
                 confirm_prompt="Save the routine {name}?"),
            Tool(name="run",
                 description="Run a saved routine by name. Use it when the user asks for one "
                             "in other words than its exact name.",
                 input_schema=NAME_SCHEMA,
                 handler=self.run_tool),
            Tool(name="schedule",
                 description="Make a routine, or a job for the background worker, run by "
                             "itself at a time of day (\"every weekday at 9, run work mode\", "
                             "\"every Friday at 17:00, summarize my week's email in the "
                             "background\"). kind \"routine\": what is the routine's name. "
                             "kind \"task\": what is the complete job description for the "
                             "worker, which sees nothing else. kind \"ask\": what is a "
                             "question or command, answered out loud then as if the user "
                             "said it (\"every morning at 8, tell me the weather\"). time is 24-hour HH:MM. days: "
                             "leave it out for every day.",
                 input_schema={
                     "type": "object",
                     "properties": {
                         "kind": {"type": "string", "enum": ["routine", "task", "ask"]},
                         "what": {"type": "string"},
                         "time": {"type": "string", "description": "HH:MM, 24-hour"},
                         "days": {"type": "array", "items": {"type": "string", "enum": DAYS}},
                     },
                     "required": ["kind", "what", "time"]},
                 handler=self.schedule_tool,
                 risk="confirm",
                 confirm_prompt="Schedule {what} for {time}?"),
            Tool(name="unschedule",
                 description="Remove a schedule by its number in square brackets from "
                             "routines__list.",
                 input_schema={"type": "object", "properties": {"id": {"type": "integer"}},
                               "required": ["id"]},
                 handler=self.unschedule_tool,
                 risk="confirm",
                 confirm_prompt="Remove schedule number {id}?"),
            Tool(name="list",
                 description="All saved routines with their steps, and all schedules.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.list_tool),
            Tool(name="delete",
                 description="Delete a saved routine by name.",
                 input_schema=NAME_SCHEMA,
                 handler=self.delete_tool,
                 risk="confirm",
                 confirm_prompt="Delete the routine {name}?"),
        ]

    def prompt_context(self) -> str:
        parts = []
        names = self.names()
        if names:
            parts.append(
                "Routines the user saved: " + ", ".join(names) + ". Saying a name runs its "
                "steps at once, without you; the app then answers \"<Name>: done.\" in your "
                "place, so that reply means the steps really ran.")
        offers = self.offers()
        open_offer = offers and time.time() - offers[0][1] < OFFER_OPEN_SECS
        if open_offer and len(offers[0][0]) == 1:
            parts.append(
                f'You just offered to do "{offers[0][0][0]}" by yourself every day at '
                f"{clock_text(offers[0][1])}, because the user says it around then. If they "
                "accept, call routines__schedule with kind \"ask\", their sentence as what, and "
                "that time, or the time and days they say.")
        elif open_offer:
            parts.append(
                f"You just offered the user a routine for commands they often say together: "
                f"{spoken_list(offers[0][0])}. If they accept (\"make that a routine\", "
                "\"yes, do that\"), ask what to call it unless they said a name, then call "
                "routines__save with steps that do what those commands do.")
        return "\n".join(parts)

    def problem_with(self, name: str, steps: list) -> str | None:
        """Why this routine can't be saved, or None when it is fine."""
        if not name:
            return "The routine needs a name."
        if not steps or len(steps) > MAX_STEPS:
            return f"A routine has 1 to {MAX_STEPS} steps."
        allowed = self.ctx.safe_tools()
        for step in steps:
            tool = step.get("tool", "") if isinstance(step, dict) else ""
            if tool.startswith("routines__"):
                return "A routine can't run or change routines."
            if tool not in allowed:
                return (f"{tool!r} can't be a step: it doesn't exist or it needs the user's "
                        "confirmation each time.")
        return None

    async def run(self, name: str) -> tuple[int, list[str]] | None:
        """Run every step in order. Returns how many worked and what failed
        ("open app: No Start menu app matches..."), or None if there is no such routine."""
        steps = self.steps(name)
        if steps is None:
            return None
        failed = []
        for step in steps:
            result = await self.ctx.run_tool(step["tool"], step.get("args") or {})
            if result.is_error:
                failed.append(f"{step_label(step['tool'])}: {result.content}")
        return len(steps) - len(failed), failed

    def overview(self) -> list[dict]:
        """Every routine with its steps in plain words, for the window."""
        rows = self.ctx.store.execute("SELECT name, steps FROM routines ORDER BY name").fetchall()
        return [{"name": name, "steps": [step_label(step["tool"]) for step in json.loads(steps)]}
                for name, steps in rows]

    async def run_intent(self, match: IntentMatch) -> str | None:
        return await self.run_and_tell(match.groups["name"])

    async def run_and_tell(self, name: str) -> str | None:
        """Run the routine and say how it went; None if there is no such routine."""
        name = clean_name(name)
        outcome = await self.run(name)
        if outcome is None:
            return None
        worked, failed = outcome
        title = name.capitalize()
        if not failed:
            return f"{title}: done."
        labels = ", ".join(line.split(":", 1)[0] for line in failed)
        return f"{title}: {worked} of {worked + len(failed)} steps worked. Failed: {labels}."

    async def save_tool(self, args: dict) -> ToolResult:
        name, steps = clean_name(args["name"]), args["steps"]
        problem = self.problem_with(name, steps)
        if problem:
            return ToolResult(problem, is_error=True)
        steps = [{"tool": step["tool"], "args": step.get("args") or {}} for step in steps]
        before = self.steps(name)
        self.ctx.store.execute("INSERT OR REPLACE INTO routines (name, steps) VALUES (?, ?)",
                               (name, json.dumps(steps)))
        self.refresh_names()
        if before is None:
            await self.ctx.bus.publish("undoable", {
                "what": f"the routine {name} is deleted",
                "tool": "routines__delete", "args": {"name": name}})
        else:
            await self.offer_old_routine(name, before)
        return ToolResult(f"Saved. It runs when the user says \"{name}\".")

    async def offer_old_routine(self, name: str, steps: list[dict]):
        """ "Undo that" saves the routine again as it was (after a yes, like every save).
        Its schedules are not brought back."""
        await self.ctx.bus.publish("undoable", {
            "what": f"the routine {name} is as it was",
            "tool": "routines__save", "args": {"name": name, "steps": steps}})

    async def run_tool(self, args: dict) -> ToolResult:
        outcome = await self.run(args["name"])
        if outcome is None:
            return ToolResult(f"No routine is called {clean_name(args['name'])!r}. "
                              f"Saved: {', '.join(self.names()) or 'none'}.", is_error=True)
        worked, failed = outcome
        if failed:
            return ToolResult(f"{worked} steps worked. Failed:\n" + "\n".join(failed),
                              is_error=True, untrusted=True)
        return ToolResult(f"All {worked} steps ran.")

    async def list_tool(self, args: dict) -> ToolResult:
        rows = self.ctx.store.execute("SELECT name, steps FROM routines ORDER BY name").fetchall()
        lines = [f"{name}: {steps}" for name, steps in rows] or ["No routines saved."]
        lines += ["Schedules:", *self.schedule_lines()] if self.schedule_lines() else []
        return ToolResult("\n".join(lines), untrusted=True)

    async def schedule_tool(self, args: dict) -> ToolResult:
        kind, what = args["kind"], args["what"].strip()
        clock = CLOCK_TIME.fullmatch(args["time"].strip())
        days = sorted({DAYS.index(day) for day in args.get("days") or DAYS if day in DAYS})
        if not clock or not days or not what:
            return ToolResult("It needs what to run, a time as HH:MM and valid days.",
                              is_error=True)
        if kind == "routine":
            what = clean_name(what)
            if self.steps(what) is None:
                return ToolResult(f"No routine is called {what!r}. Saved: "
                                  f"{', '.join(self.names()) or 'none'}.", is_error=True)
        elif kind == "task" and "tasks__start" not in self.ctx.safe_tools():
            return ToolResult("The tasks plugin is off, so background tasks can't be scheduled.",
                              is_error=True)
        minutes = int(clock[1]) * 60 + int(clock[2])
        self.ctx.store.execute(
            "INSERT INTO schedules (kind, what, minutes, days, token) "
            "VALUES (?, ?, ?, ?, hex(randomblob(16)))",
            (kind, what, minutes, json.dumps(days)))
        return ToolResult(f"Scheduled for {clock[0]} {days_text(days)}. It only runs while "
                          "Jarvis is open.")

    async def unschedule_tool(self, args: dict) -> ToolResult:
        self.ctx.store.execute("DELETE FROM due_jobs WHERE schedule IN "
                               "(SELECT token FROM schedules WHERE id=?)", (args["id"],))
        count = self.ctx.store.execute(
            "DELETE FROM schedules WHERE id = ?", (args["id"],)).rowcount
        return ToolResult("Removed." if count else "No schedule has that number.",
                          is_error=not count)

    async def delete_tool(self, args: dict) -> ToolResult:
        name = clean_name(args["name"])
        before = self.steps(name)
        count = self.ctx.store.execute("DELETE FROM routines WHERE name = ?", (name,)).rowcount
        self.ctx.store.execute(
            "DELETE FROM schedules WHERE kind = 'routine' AND what = ?", (name,))
        self.refresh_names()
        if before is not None:
            await self.offer_old_routine(name, before)
        return ToolResult("Deleted." if count else "No routine has that name.", is_error=not count)

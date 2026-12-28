"""Timers, reminders and alarms, kept in the plugin's own SQLite file so they survive a restart.
An alarm also rings (Windows' alarm sound) until the user says or types anything.
"Snooze" with nothing of its own to snooze goes to the morning plugin (bus topic "snooze").
The next alarm's time goes to bus topic "wake_at", so the morning plugin can make Windows wake
the PC from sleep for it; while it rings the PC and screen stay on."""
import asyncio
import ctypes
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta

from core.alerts import TimerAlert
from core.loops import keep_running
from core.numbers import spoken_number
from core.plugin import LET_CLAUDE, BasePlugin, Intent, IntentMatch, Tool, ToolResult
from core.receipts import receipt

UNIT_SECONDS = {"second": 1, "minute": 60, "hour": 3600}
NUMBER = r"(?P<amount>\d+|[a-z]+(?:[ -][a-z]+)?)"
DURATION = rf"{NUMBER} (?P<unit>second|minute|hour)s?"
# "1 hour and 30 minutes", "an hour and a half": only for a timer's length.
TIMER_LENGTH = (rf"{DURATION}(?: and (?:(?P<half>a half)|"
                rf"(?P<amount2>\d+|[a-z]+(?:[ -][a-z]+)?) (?P<unit2>second|minute)s?))?")
TIMER_NAME = r"(?P<label>(?!(?:me|us|now|today|it|that)\b)[a-z][a-z' -]{1,30}?)"
# "Remind me to pay rent on Friday at 9": a day we don't read here, so Claude sets the reminder.
OTHER_DAY = re.compile(r"\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)days?|tomorrow|today|tonight|every|"
                       r"each|next|daily|weekly|this (?:morning|afternoon|evening)|"
                       r"in the (?:morning|afternoon|evening)|weekends?|weekdays?|"
                       r"(?:january|february|march|april|may|june|july|august|september|october|"
                       r"november|december) \d|\d{1,2}(?:st|nd|rd|th))\b", re.IGNORECASE)
CLOCK_TIME = r"(?P<time>\d{1,2}(?:[:.]\d{2})?(?: ?[ap]\.? ?m\.?)?)"
DAY = r"(?:(?P<day>today|tomorrow) )?"
REPEAT = (r"(?: (?P<repeat>every day|daily|every morning|every weekday|on weekdays|"
          r"every weekend|on weekends))?")
REPEATS = {"daily": "every day", "weekdays": "every weekday", "weekends": "every weekend"}
MISSED_AFTER_SECS = 3600
CHECK_EVERY_SECS = 1
ALARM_SOUND = r"C:\Windows\Media\Alarm01.wav"
RING_AFTER_SECS = 4
RING_MAX_SECS = 90
SNOOZE_MINUTES = 10
SNOOZE_WITHIN_SECS = 30 * 60
RANG_JUST_NOW_SECS = 5 * 60
NO_SUCH_ID = "No timer or reminder has that id."


def duration_seconds(amount: str, unit: str) -> int | None:
    if amount.strip().lower() in ("half a", "half an"):
        return UNIT_SECONDS[unit.lower()] // 2
    number = spoken_number(amount)
    return None if number is None else number * UNIT_SECONDS[unit.lower()]


def say_duration(seconds: int) -> str:
    """125 -> "2 minutes 5 seconds"."""
    parts = []
    for name, size in (("hour", 3600), ("minute", 60), ("second", 1)):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count} {name}{'s' if count != 1 else ''}")
    return " ".join(parts) or "0 seconds"


def first_capital(text: str) -> str:
    """Only the first letter: str.capitalize would make "Ana" and "NASA" lowercase."""
    return text[:1].upper() + text[1:]


def called(rows: list[tuple]) -> str:
    """ "the pasta timer", "the reminder to call Ana", "your 2 timers and 1 reminder"."""
    if len(rows) == 1:
        _, _, kind, label = rows[0]
        return f"the reminder to {label}" if kind == "reminder" else f"the {label}"
    counts = Counter(row[2] for row in rows)
    return "your " + " and ".join(f"{count} {kind}{'s' if count > 1 else ''}" for kind, count in counts.items())


def clock_time(text: str, day: str | None, now: datetime,
               repeats: bool = False) -> datetime | None:
    """ "6 pm", "18:30", "6.30" -> the next such moment (tomorrow if "tomorrow" was said).
    Without am/pm, an hour up to 12 means whichever of am/pm comes next. Not when it repeats:
    "6:30 every weekday" is the morning, even when said at noon."""
    found = re.fullmatch(r"(\d{1,2})(?:[:.](\d{2}))?(?: ?([ap])\.? ?m\.?)?", text.strip().lower())
    if not found:
        return None
    hour, minute, half = int(found[1]), int(found[2] or 0), found[3]
    if hour > 23 or minute > 59 or (half and not 1 <= hour <= 12):
        return None
    if half:
        hour = hour % 12 + (12 if half == "p" else 0)
    start = now.replace(second=0, microsecond=0)
    if day == "tomorrow":
        start += timedelta(days=1)
        return start.replace(hour=hour, minute=minute)
    candidates = [start.replace(hour=hour, minute=minute)]
    if not half and 1 <= hour <= 12 and not repeats:
        candidates.append(candidates[0] + timedelta(hours=12))
    future = [moment for moment in candidates if moment > now]
    if future:
        return min(future)
    return candidates[0] + timedelta(days=1)


def repeat_key(spoken: str | None) -> str:
    """ "every weekday" -> "weekdays"; nothing -> "" (rings once)."""
    spoken = (spoken or "").lower()
    if "weekend" in spoken:
        return "weekends"
    if "weekday" in spoken:
        return "weekdays"
    return "daily" if spoken else ""


def day_allowed(moment: datetime, repeat: str) -> bool:
    weekend = moment.weekday() >= 5
    return {"weekdays": not weekend, "weekends": weekend}.get(repeat, True)


def first_allowed(moment: datetime, repeat: str) -> datetime:
    while not day_allowed(moment, repeat):
        moment += timedelta(days=1)
    return moment


def next_after(moment: datetime, repeat: str, now: datetime) -> datetime:
    """The next time a repeating alarm rings after `now`."""
    moment += timedelta(days=1)
    while moment <= now or not day_allowed(moment, repeat):
        moment += timedelta(days=1)
    return moment


def when_text(moment: datetime) -> str:
    return f"{moment:%H:%M}" if moment.date() == datetime.now().date() else f"{moment:%A %H:%M}"


def keep_awake(on: bool):
    """Windows sleeps again 2 minutes after a wake by timer and leaves the screen dark."""
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x3 if on else 0))


def play_alarm(on: bool):
    if sys.platform != "win32":
        return
    import winsound

    if on:
        winsound.PlaySound(ALARM_SOUND, winsound.SND_FILENAME | winsound.SND_ASYNC
                           | winsound.SND_LOOP | winsound.SND_NODEFAULT)
    else:
        winsound.PlaySound(None, 0)


class TimersPlugin(BasePlugin):
    """Sets, lists and cancels timers and reminders, and announces them when due."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS alarms (id INTEGER PRIMARY KEY, due REAL, kind TEXT,"
            " label TEXT, announce TEXT, repeat TEXT DEFAULT '')"
        )
        columns = [row[1] for row in self.ctx.store.execute("PRAGMA table_info(alarms)")]
        if "repeat" not in columns:
            self.ctx.store.execute("ALTER TABLE alarms ADD COLUMN repeat TEXT DEFAULT ''")
        self.ringing: asyncio.Task | None = None
        self.last_fired: tuple | None = None
        self.wake_sent: float | None = -1.0
        self.unsubscribe = self.ctx.bus.subscribe("heard", self.on_heard)
        self.task = asyncio.create_task(self.watch())

    async def teardown(self):
        self.task.cancel()
        self.unsubscribe()
        self.stop_ringing()

    async def on_heard(self, text: str):
        self.stop_ringing()

    def stop_ringing(self):
        if self.ringing:
            self.ringing.cancel()
            self.ringing = None

    async def ring(self):
        keep_awake(True)
        try:
            await asyncio.sleep(RING_AFTER_SECS)
            play_alarm(True)
            await asyncio.sleep(RING_MAX_SECS)
        finally:
            play_alarm(False)
            keep_awake(False)

    async def watch(self):
        async def step():
            await self.announce_due(time.time())
            await self.send_next_alarm()
        await keep_running("timers", step, CHECK_EVERY_SECS)

    async def send_next_alarm(self):
        """Tells the morning plugin when the next alarm rings (None: no alarm), when it changed."""
        row = self.ctx.store.execute("SELECT MIN(due) FROM alarms WHERE kind = 'alarm'").fetchone()
        due = row[0] if row else None
        if due != self.wake_sent:
            self.wake_sent = due
            await self.ctx.bus.publish("wake_at", due)

    async def announce_due(self, now: float):
        due = self.ctx.store.execute(
            "SELECT id, due, kind, label, announce, repeat FROM alarms WHERE due <= ? ORDER BY due",
            (now,),
        ).fetchall()
        for alarm_id, due_at, kind, label, announce, repeat in due:
            self.ctx.store.execute("DELETE FROM alarms WHERE id = ?", (alarm_id,))
            if repeat:
                following = next_after(datetime.fromtimestamp(due_at), repeat,
                                       datetime.fromtimestamp(now))
                self.add(following.timestamp(), kind, label, announce, repeat)
            if now - due_at >= MISSED_AFTER_SECS:
                await self.ctx.bus.publish("announce", TimerAlert(f"Missed while Jarvis was off: {announce}", kind))
                continue
            self.last_fired = (now, kind, label, announce)
            await self.ctx.bus.publish("announce", TimerAlert(announce, kind))
            if kind == "alarm":
                self.stop_ringing()
                self.ringing = asyncio.create_task(self.ring())

    def add(self, due: float, kind: str, label: str, announce: str, repeat: str = "") -> int:
        cursor = self.ctx.store.execute(
            "INSERT INTO alarms (due, kind, label, announce, repeat) VALUES (?, ?, ?, ?, ?)",
            (due, kind, label, announce, repeat),
        )
        return cursor.lastrowid

    def cancel(self, alarm_id: int) -> bool:
        return self.ctx.store.execute("DELETE FROM alarms WHERE id = ?", (alarm_id,)).rowcount > 0

    def proof(self, kind: str, expected: float | None = None) -> dict:
        """Read back the row just added (no await since add()): its stored due time, local."""
        row = self.ctx.store.execute(
            "SELECT id, due, label FROM alarms WHERE id = (SELECT max(id) FROM alarms) AND kind = ?",
            (kind,)).fetchone()
        ok = bool(row) and (expected is None or row[1] == expected)
        number, due, label = row if row else (0, 0, "")
        when = f"{datetime.fromtimestamp(due):%a %d %b %H:%M}" if row else ""
        names = {"timer": "timer_set", "alarm": "alarm_set", "reminder": "reminder_set"}
        return receipt(names[kind], str(number), f"{label} · {when}".strip(" ·"), ok)

    def alarms(self) -> list[tuple]:
        return self.ctx.store.execute(
            "SELECT id, due, kind, label FROM alarms ORDER BY due, id"
        ).fetchall()

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[(r"(?:please )?(?:move|reschedule|shift) (?:(?:that|the|my|this) )?"
                           r"reminder(?: (?:number )?#?(?P<number>\d+))? to tomorrow")],
                prepare=self.prepare_move, handler=self.move_reminder, risk="confirm",
                confirm_prompt="Move {label} to {target}?",
                examples=["Move that reminder to tomorrow"],
            ),
            Intent(
                patterns=[
                    rf"(?:please )?(?:set|start|put|make) (?:a |an )?timer(?: on)? for {TIMER_LENGTH}",
                    rf"(?:set |start )?(?:a |an )?{NUMBER}[ -](?P<unit>second|minute|hour) timer",
                    rf"timer (?:for )?{TIMER_LENGTH}",
                    (rf"(?:please )?(?:set|start|put|make) (?:a |an )?timer for {TIMER_LENGTH} "
                     rf"(?:for|called|named) (?:the |my )?{TIMER_NAME}(?: please)?"),
                    rf"(?:please )?(?:set|start) (?:a |an |the |my )?{TIMER_NAME} timer for {TIMER_LENGTH}",
                ],
                handler=self.timer_intent,
                examples=["Set a timer for 5 minutes", "10 minute timer", "Set a pasta timer for 9 minutes",
                          "Set a timer for 1 hour and 30 minutes"],
            ),
            Intent(
                patterns=[rf"(?:please )?wake me(?: up)? in {TIMER_LENGTH}"],
                handler=self.wake_in_intent,
                examples=["Wake me up in 2 hours"],
            ),
            Intent(
                patterns=[
                    rf"remind me in {DURATION} to (?P<what>.+)",
                    rf"remind me to (?P<what>.+) in {DURATION}",
                ],
                handler=self.reminder_in_intent,
                examples=["Remind me in 20 minutes to check the oven"],
            ),
            Intent(
                patterns=[
                    rf"remind me {DAY}at {CLOCK_TIME} to (?P<what>.+)",
                    rf"remind me to (?P<what>.+?) {DAY}at {CLOCK_TIME}",
                ],
                handler=self.reminder_at_intent,
                examples=["Remind me at 6 pm to call mom", "Remind me to pay rent tomorrow at 9"],
            ),
            Intent(
                patterns=[
                    (rf"(?:please )?(?:set (?:an |the |my )?alarm|wake me(?: up)?)(?: for| at)?"
                     rf"(?: (?P<day>today|tomorrow))?(?: at)? {CLOCK_TIME}{REPEAT}"),
                    (rf"(?:please )?(?:set (?:an |the |my )?alarm|wake me(?: up)?)(?: for| at)? {CLOCK_TIME} "
                     r"(?P<day>today|tomorrow)(?: morning)?"),
                ],
                handler=self.alarm_intent,
                examples=["Set an alarm for 7 am", "Set an alarm for 6:30 every weekday",
                          "Wake me up tomorrow at 7", "Set an alarm for 7 tomorrow"],
            ),
            Intent(
                patterns=[rf"snooze(?: (?:it|that|the alarm))?(?: for {DURATION})?"],
                handler=self.snooze_intent,
                examples=["Snooze", "Snooze for 5 minutes"],
            ),
            Intent(
                patterns=[r"(?:stop|dismiss) (?:the |my |that )?alarm"],
                handler=self.stop_alarm_intent,
                examples=["Stop the alarm"],
            ),
            Intent(
                patterns=[
                    r"how (?:much time is|long is) left(?: on (?:the|my) timers?)?",
                    r"how much (?:longer|more time)(?: is (?:there|left))? on (?:the|my) timers?",
                    r"(?:what(?:'s| is) the )?time (?:left|remaining) on (?:the|my) timers?",
                    r"how (?:much longer|much more time|long) (?:does|do) (?:the|my) timers? have(?: left)?",
                    r"(?:how much|what) time (?:remains|is remaining) on (?:the|my) timers?",
                    r"how long (?:until|till|before) (?:the|my) timer (?:goes off|rings|ends|is done)",
                    r"(?:what|which) (?P<kind>timer|reminder)s (?:do i have|are (?:running|set))",
                    r"(?:list|show|read) (?:me )?my (?P<kind>timer|reminder)s",
                    r"(?:any|do i have any) (?P<kind>timer|reminder)s",
                ],
                handler=self.list_intent,
                examples=["How much time is left?", "What reminders do I have?"],
            ),
            Intent(
                patterns=[
                    r"(?:cancel|stop|delete|remove|clear) (?:all (?:of )?)?(?:the |a |my )?(?P<kind>timer|reminder|alarm)s?"
                    r"(?: and (?:the |my )?(?P<other>timer|reminder|alarm)s?)?",
                    r"(?:turn|switch) (?:off (?:the |my |that )?(?P<kind>alarm)s?|(?:the |my |that )?(?P<which_kind>alarm)s? off)",
                ],
                handler=self.cancel_all_intent, prepare=self.what_to_cancel,
                risk="confirm",
                confirm_prompt="Cancel {which}?",
                examples=["Cancel the timer", "Cancel my alarm"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="set_timer",
                description="Start a countdown timer. Jarvis announces it out loud when done.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "seconds": {"type": "integer", "minimum": 1},
                        "label": {"type": "string", "description": "Optional name, e.g. pasta"},
                    },
                    "required": ["seconds"],
                },
                handler=self.set_timer_tool,
            ),
            Tool(
                name="set_reminder",
                description="Remind the user at a local date and time (today's date is in "
                            "the [Now: ...] note).",
                input_schema={
                    "type": "object",
                    "properties": {
                        "when": {"type": "string", "description": "Local time, YYYY-MM-DDTHH:MM"},
                        "text": {"type": "string", "description": "What to remind about"},
                    },
                    "required": ["when", "text"],
                },
                handler=self.set_reminder_tool,
            ),
            Tool(
                name="set_alarm",
                description="Set an alarm that rings until the user answers. time is local "
                            "HH:MM; date YYYY-MM-DD only if not the next such time; repeat for "
                            "alarms that come back.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "time": {"type": "string", "description": "HH:MM, 24-hour"},
                        "date": {"type": "string", "default": ""},
                        "repeat": {"type": "string", "enum": ["", "daily", "weekdays", "weekends"],
                                   "default": ""},
                    },
                    "required": ["time"],
                },
                handler=self.set_alarm_tool,
            ),
            Tool(
                name="list",
                description="List running timers, upcoming reminders and alarms with their ids.",
                input_schema={"type": "object", "properties": {}},
                handler=self.list_tool,
            ),
            Tool(
                name="cancel",
                description="Cancel one timer, reminder or alarm by its id (from the list tool).",
                input_schema={
                    "type": "object",
                    "properties": {"id": {"type": "integer"}},
                    "required": ["id"],
                },
                handler=self.cancel_tool,
                risk="confirm", check_first=lambda args: None if self.row(args["id"]) else NO_SUCH_ID,
                confirm_prompt=lambda args: f"Cancel {called([self.row(args['id'])])}?",
                preview=lambda args: next(
                    (label for alarm_id, _, _, label in self.alarms() if alarm_id == args["id"]), ""),
            ),
        ]

    def start_timer(self, seconds: int, label: str = "") -> str:
        length = say_duration(seconds)
        name = f"{label} timer" if label else f"timer for {length}"
        self.add(time.time() + seconds, "timer", name, f"Your {name} is done.")
        return f"Timer set for {length}."

    async def offer_undo(self):
        """ "Undo that" cancels the timer just set (after a yes, like every cancel)."""
        newest = self.ctx.store.execute("SELECT max(id) FROM alarms").fetchone()[0]
        await self.ctx.bus.publish("undoable", {
            "what": "the timer is cancelled",
            "tool": "timers__cancel", "args": {"id": newest}})

    def prepare_move(self, match: IntentMatch) -> str | None:
        """Resolve before asking. Bind approval to the exact row and proposed local time."""
        number = match.groups.get("number")
        rows = self.ctx.store.execute(
            "SELECT id,due,label FROM alarms WHERE kind='reminder' AND due>? "
            "AND (? IS NULL OR id=?) ORDER BY due", (time.time(), number, number)
        ).fetchall()
        if not rows:
            return "I couldn't find a matching upcoming reminder. Nothing changed."
        if len(rows) > 1:
            choices = ", ".join(f"#{i} {label[:40]} at {datetime.fromtimestamp(due):%H:%M}"
                                for i, due, label in rows[:4])
            return (f"Which reminder? {choices}. "
                    f"For example, say “Move reminder {rows[0][0]} to tomorrow.”")
        item, due, label = rows[0]
        old = datetime.fromtimestamp(due)
        tomorrow = datetime.now().date() + timedelta(days=1)
        if old.date() == tomorrow:
            return f"That reminder is already set for tomorrow at {old:%H:%M}."
        target = datetime.combine(tomorrow, old.time())
        match.targets = (item, due, label, target.timestamp())
        match.groups.update(label=f"“{label}” from {old:%a %d %b, %H:%M}",
                            target=f"tomorrow, {target:%a %d %b at %H:%M}")
        return None

    async def move_reminder(self, match: IntentMatch) -> str:
        if not match.targets:
            return "I couldn't verify the reminder. Nothing changed."
        item, due, label, target = match.targets
        changed = self.ctx.store.execute(
            "UPDATE alarms SET due=? WHERE id=? AND kind='reminder' AND due=? AND label=? "
            "AND due>? AND ?>?", (target, item, due, label, time.time(), target, time.time()))
        if not changed.rowcount:
            return "The reminder changed or expired. Nothing was moved."
        return f"Moved “{label}” to {datetime.fromtimestamp(target):%A %d %B at %H:%M}."

    def start_reminder(self, due: datetime, what: str) -> str:
        self.add(due.timestamp(), "reminder", what, f"Reminder: {what}.")
        return f"Okay, I'll remind you at {when_text(due)} to {what}."

    def start_alarm(self, due: datetime, repeat: str) -> str:
        due = first_allowed(due, repeat)
        self.add(due.timestamp(), "alarm", f"{due:%H:%M} alarm",
                 f"It's {due:%H:%M}. This is your alarm.", repeat)
        if repeat:
            return f"Alarm set for {due:%H:%M} {REPEATS[repeat]}, starting {when_text(due)}."
        return f"Alarm set for {when_text(due)}."

    async def alarm_intent(self, match: IntentMatch) -> str | None:
        repeat = repeat_key(match.groups.get("repeat"))
        due = clock_time(match.groups["time"], match.groups.get("day"), datetime.now(),
                         repeats=bool(repeat))
        if not due:
            return None
        return self.start_alarm(due, repeat)

    async def snooze_intent(self, match: IntentMatch) -> str:
        if not self.ringing:  # the morning alarm may be the one that rings
            request = {"reply": None}
            await self.ctx.bus.publish("snooze", request)
            if request["reply"]:
                return request["reply"]
        self.stop_ringing()
        if not self.last_fired or time.time() - self.last_fired[0] > SNOOZE_WITHIN_SECS:
            return "There's nothing to snooze."
        seconds = SNOOZE_MINUTES * 60
        if match.groups.get("amount"):
            seconds = duration_seconds(match.groups["amount"], match.groups["unit"]) or seconds
        _, kind, label, announce = self.last_fired
        self.add(time.time() + seconds, kind, label, announce)
        self.last_fired = None
        return f"Snoozed for {say_duration(seconds)}."

    async def stop_alarm_intent(self, match: IntentMatch) -> str:
        self.stop_ringing()
        return "Alarm off."

    def length(self, groups: dict) -> int | None:
        """The seconds of a spoken length; None when it isn't one we can read (Claude gets it)."""
        seconds = duration_seconds(groups["amount"], groups["unit"])
        if seconds and groups.get("half"):
            seconds += UNIT_SECONDS[groups["unit"].lower()] // 2
        elif seconds and groups.get("amount2"):
            if UNIT_SECONDS[groups["unit2"].lower()] >= UNIT_SECONDS[groups["unit"].lower()]:
                return None
            more = duration_seconds(groups["amount2"], groups["unit2"])
            seconds = seconds + more if more else None
        return seconds or None

    async def timer_intent(self, match: IntentMatch) -> str | None:
        seconds = self.length(match.groups)
        if not seconds:
            return None
        said = self.start_timer(seconds, match.groups.get("label") or "")
        await self.offer_undo()
        return said

    async def wake_in_intent(self, match: IntentMatch) -> str | None:
        """An alarm, not a timer: it rings, and Windows wakes the PC for it."""
        seconds = self.length(match.groups)
        if not seconds:
            return None
        due = (datetime.now() + timedelta(seconds=seconds)).replace(microsecond=0)
        self.add(due.timestamp(), "alarm", f"{due:%H:%M} alarm", f"It's {due:%H:%M}. This is your alarm.")
        return f"Alarm set for {when_text(due)}, in {say_duration(seconds)}."

    async def reminder_in_intent(self, match: IntentMatch) -> str | None:
        seconds = duration_seconds(match.groups["amount"], match.groups["unit"])
        if not seconds:
            return None
        what = match.groups["what"]
        self.add(time.time() + seconds, "reminder", what, f"Reminder: {what}.")
        return f"Okay, in {say_duration(seconds)} I'll remind you to {what}."

    async def reminder_at_intent(self, match: IntentMatch) -> str | None:
        if OTHER_DAY.search(match.groups["what"]):
            return None
        due = clock_time(match.groups["time"], match.groups.get("day"), datetime.now())
        if not due:
            return None
        return self.start_reminder(due, match.groups["what"])

    def timers_left(self) -> str:
        """Only the running timers, nearest first: one or two whole, more as the nearest and
        the rest in short. Never a reminder or an alarm (a timer question isn't about those)."""
        now = time.time()
        left = [(label, round(due - now)) for _, due, kind, label in self.alarms() if kind == "timer"]
        if not left:
            return "You have no running timers."

        def whole(label: str, seconds: int) -> str:
            return f"the {label} has {say_duration(seconds)} left" if seconds > 0 else f"the {label} is due now"

        if len(left) <= 2:
            return first_capital("; ".join(whole(*timer) for timer in left)) + "."
        rest = ", ".join(f"the {label} has {say_duration(seconds)}" if seconds > 0 else f"the {label} is due now"
                         for label, seconds in left[1:])
        return f"{first_capital(whole(*left[0]))}. {len(left) - 1} more: {rest}."

    def reminders_set(self) -> str:
        lines = [f"at {datetime.fromtimestamp(due):%A %H:%M}: {label}"
                 for _, due, kind, label in self.alarms() if kind == "reminder"]
        return first_capital("; ".join(lines)) + "." if lines else "You have no reminders."

    async def list_intent(self, match: IntentMatch) -> str:
        """A question about time left or about timers reads timers; one about reminders reads
        reminders. Everything together is the list tool's job."""
        if match.groups.get("kind") == "reminder":
            return self.reminders_set()
        return self.timers_left()

    def row(self, alarm_id: int) -> tuple | None:
        return next((row for row in self.alarms() if row[0] == alarm_id), None)

    def what_to_cancel(self, match: IntentMatch) -> str | None:
        """Before the question: exactly the ones the user named, so "cancel the timer" never takes a
        reminder along. "Turn off my alarm" while one rings (any words stop it) needs no question."""
        kinds = {match.groups.get(name) for name in ("kind", "which_kind", "other")}
        fired = self.last_fired
        if "alarm" in kinds and fired and fired[1] == "alarm" and time.time() - fired[0] < RANG_JUST_NOW_SECS:
            self.stop_ringing()
            return "Alarm off."
        rows = [row for row in self.alarms() if row[2] in kinds]
        if not rows and "alarm" in kinds:
            return LET_CLAUDE  # the wake-up alarm is the morning plugin's
        if not rows:
            return "You have no reminders." if "reminder" in kinds else "You have no running timers."
        match.targets = tuple(row[0] for row in rows)
        match.groups["which"] = called(rows)
        return None

    async def cancel_all_intent(self, match: IntentMatch) -> str:
        gone = [self.cancel(alarm_id) for alarm_id in match.targets]
        return f"Cancelled {match.groups['which']}." if any(gone) else "There was nothing to cancel."

    async def set_timer_tool(self, args: dict) -> ToolResult:
        said = self.start_timer(int(args["seconds"]), args.get("label", ""))
        proof = self.proof("timer")
        await self.offer_undo()
        return ToolResult(said, receipt=proof)

    async def set_reminder_tool(self, args: dict) -> ToolResult:
        try:
            due = datetime.fromisoformat(args["when"])
        except ValueError:
            return ToolResult("when must look like 2026-12-24T18:30", is_error=True)
        if due.tzinfo:
            due = due.astimezone().replace(tzinfo=None)
        if due <= datetime.now():
            return ToolResult("That time has already passed.", is_error=True)
        label = args["text"]
        stamp = due.timestamp()
        self.add(stamp, "reminder", label, f"Reminder: {label}.")
        proof = self.proof("reminder", stamp)
        if not proof["verified"]:
            return ToolResult("Reminder could not be verified. Check the list before retrying.",
                              is_error=True)
        return ToolResult(f"Okay, I'll remind you at {when_text(due)} to {label}.", receipt=proof)

    async def set_alarm_tool(self, args: dict) -> ToolResult:
        try:
            hour, minute = (int(part) for part in args["time"].split(":"))
            day = datetime.fromisoformat(args["date"]) if args.get("date") else None
            now = datetime.now()
            due = (day or now).replace(hour=hour, minute=minute, second=0, microsecond=0,
                                       tzinfo=None)
        except ValueError:
            return ToolResult("time must look like 07:30 and date like 2026-12-24", is_error=True)
        if due <= now:
            if day:
                return ToolResult("That time has already passed.", is_error=True)
            due += timedelta(days=1)
        said = self.start_alarm(due, args.get("repeat", ""))
        return ToolResult(said, receipt=self.proof("alarm"))

    async def list_tool(self, args: dict) -> ToolResult:
        rows = []
        for alarm_id, due, kind, label, repeat in self.ctx.store.execute(
                "SELECT id, due, kind, label, repeat FROM alarms ORDER BY due"):
            again = f", repeats {REPEATS[repeat]}" if repeat else ""
            rows.append(f"id {alarm_id}: {kind} '{label}' due "
                        f"{datetime.fromtimestamp(due):%Y-%m-%d %H:%M:%S}{again}")
        return ToolResult("\n".join(rows) or "No timers, reminders or alarms.")

    async def cancel_tool(self, args: dict) -> ToolResult:
        cancelled = self.cancel(args["id"])
        return ToolResult("Cancelled." if cancelled else NO_SUCH_ID,
                          is_error=not cancelled)

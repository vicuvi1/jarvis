"""The university timetable: classes per weekday (every week, or only odd or even ones) and exams.

Claude reads the file the user drops and hands the classes to `save`; from then on our code answers what comes
next. Putting it all in Google Calendar is one yes, through google__calendar_add_many.
"""
import asyncio
import json
import re
from datetime import date, datetime, timedelta

from core.alerts import Alert
from core.loops import keep_running
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
CHECK_EVERY_SECS = 30
MOST_CLASSES = 60
MOST_EXAMS = 30
LOOK_AHEAD_DAYS = 14
TIME = re.compile(r"([01]?\d|2[0-3]):[0-5]\d")
NO_CLASSES = "I don't have your timetable yet. Drop the file on me and say: this is my timetable."


def clean_time(value) -> str:
    found = TIME.fullmatch(str(value).strip())
    if not found:
        raise ValueError(f"{value!r} isn't a time like 09:30.")
    return found[0].zfill(5)


def clean_class(one: dict) -> dict:
    day = str(one["day"]).strip().capitalize()
    if day not in DAYS:
        raise ValueError(f"{one['day']!r} isn't a weekday.")
    start, end = clean_time(one["start"]), clean_time(one["end"])
    if end <= start:
        raise ValueError(f"{one['title']} ends before it starts.")
    weeks = one.get("weeks") if one.get("weeks") in ("odd", "even") else "all"
    return {"title": str(one["title"]).strip()[:100], "day": day, "start": start, "end": end,
            "place": str(one.get("place") or "").strip()[:100], "weeks": weeks}


def clean_exam(one: dict) -> dict:
    day = date.fromisoformat(str(one["date"]))
    return {"title": str(one["title"]).strip()[:100], "date": day.isoformat(),
            "start": clean_time(one["start"]) if one.get("start") else "", "place": str(one.get("place") or "").strip()[:100]}


def week_kind(day: date, first_week: str) -> str:
    """ "odd" or "even", counted from the first week of the semester; "" when that isn't known."""
    try:
        first = date.fromisoformat(first_week.strip())
    except ValueError:
        return ""
    monday = first - timedelta(days=first.weekday())
    return "odd" if (day - monday).days // 7 % 2 == 0 else "even"


def classes_on(classes: list[dict], day: date, first_week: str) -> list[dict]:
    kind = week_kind(day, first_week)
    return sorted((one for one in classes if one["day"] == DAYS[day.weekday()]
                   and (one["weeks"] == "all" or not kind or one["weeks"] == kind)), key=lambda one: one["start"])


def in_words(one: dict) -> str:
    unsure = f" (only {one['weeks']} weeks)" if one["weeks"] != "all" else ""
    return f"{one['title']} from {one['start']} to {one['end']}" + (f" in {one['place']}" if one["place"] else "") + unsure


def how_far(day: date, today: date) -> str:
    days = (day - today).days
    return "today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days, on {day:%A %d %B}"


class TimetablePlugin(BasePlugin):
    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS timetable (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT)")
        self.reminded: set[str] = set()
        self.watching = asyncio.create_task(keep_running("timetable", self.remind, CHECK_EVERY_SECS))

    async def teardown(self):
        self.watching.cancel()

    def data(self) -> dict:
        row = self.ctx.store.execute("SELECT data FROM timetable").fetchone()
        return json.loads(row[0]) if row else {"classes": [], "exams": []}

    def day(self, day: date) -> list[dict]:
        return classes_on(self.data()["classes"], day, self.ctx.settings.get("first_week"))

    def next_class(self, now: datetime) -> tuple[date, dict] | None:
        for ahead in range(LOOK_AHEAD_DAYS):
            day = now.date() + timedelta(days=ahead)
            for one in self.day(day):
                if ahead or one["start"] > f"{now:%H:%M}":
                    return day, one
        return None

    async def remind(self, now: datetime | None = None):
        minutes = self.ctx.settings.get("remind_minutes")
        now = now or datetime.now()
        if not minutes:
            return
        for one in self.day(now.date()):
            starts = datetime.combine(now.date(), datetime.strptime(one["start"], "%H:%M").time())
            key = f"{now.date()} {one['start']} {one['title']}"
            if now < starts <= now + timedelta(minutes=minutes) and key not in self.reminded:
                self.reminded.add(key)
                left = max(1, round((starts - now).total_seconds() / 60))
                place = f" in {one['place']}" if one["place"] else ""
                await self.ctx.bus.publish("announce", Alert(f"{one['title']} starts in {left} minutes{place}.", "calendar"))

    def intents(self) -> list[Intent]:
        days = "|".join(DAYS)
        return [
            Intent(patterns=[r"(?:what's|what is|when is|when's|where is|where's) my next (?:class|lecture|lesson|seminar)"],
                   handler=self.next_intent, examples=["What's my next class?"]),
            Intent(patterns=[rf"(?:what|which) (?:classes|lectures|lessons) do i have (?:on )?(?P<day>today|tomorrow|{days})",
                             rf"do i have (?:any )?(?:classes|lectures|lessons|school|uni) (?:on )?(?P<day>today|tomorrow|{days})"],
                   handler=self.day_intent, examples=["What classes do I have on Tuesday?", "Do I have classes tomorrow?"]),
            Intent(patterns=[r"when(?: is|'s) my (?:next exam|(?P<title>.+?) exam)", r"how long until my (?:next exam|(?P<title>.+?) exam)"],
                   handler=self.exam_intent, examples=["When is my next exam?", "When is my algorithms exam?"]),
        ]

    async def next_intent(self, match: IntentMatch) -> str:
        if not self.data()["classes"]:
            return NO_CLASSES
        now = datetime.now()
        found = self.next_class(now)
        if not found:
            return "No classes in the next two weeks."
        day, one = found
        return f"{'Today' if day == now.date() else 'Tomorrow' if day == now.date() + timedelta(days=1) else f'{day:%A}'}: {in_words(one)}."

    async def day_intent(self, match: IntentMatch) -> str:
        if not self.data()["classes"]:
            return NO_CLASSES
        said, today = match.groups["day"].capitalize(), date.today()
        ahead = {"Today": 0, "Tomorrow": 1}.get(said)
        day = today + timedelta(days=ahead if ahead is not None else (DAYS.index(said) - today.weekday()) % 7)
        found = self.day(day)
        return f"{said}: {'; '.join(in_words(one) for one in found)}." if found else f"No classes {said if ahead is None else said.lower()}."

    def exams_ahead(self) -> list[dict]:
        return sorted((exam for exam in self.data()["exams"] if exam["date"] >= date.today().isoformat()), key=lambda one: one["date"])

    async def exam_intent(self, match: IntentMatch) -> str | None:
        """An exam we don't know: Claude may find it in the calendar."""
        wanted = (match.groups.get("title") or "").lower()
        exam = next((one for one in self.exams_ahead() if wanted in one["title"].lower()), None)
        if not exam:
            return None
        when = how_far(date.fromisoformat(exam["date"]), date.today())
        return f"{exam['title']} is {when}" + (f" at {exam['start']}" if exam["start"] else "") + (
            f" in {exam['place']}" if exam["place"] else "") + "."

    def tools(self) -> list[Tool]:
        text = {"type": "string"}
        return [
            Tool(name="save", handler=self.save_tool,
                 description="Save the user's timetable, read from the file they gave (use files__read or files__look first). It "
                             "takes the place of the old one. weeks: \"odd\" or \"even\" only when the file says so. Then say how "
                             "many classes and exams you found and ask them to check it in the window; offer to put it in their calendar.",
                 input_schema={"type": "object", "required": ["classes"], "properties": {
                     "classes": {"type": "array", "maxItems": MOST_CLASSES, "items": {
                         "type": "object", "required": ["title", "day", "start", "end"], "properties": {
                             "title": text, "day": {"type": "string", "enum": DAYS}, "start": text, "end": text, "place": text,
                             "weeks": {"type": "string", "enum": ["all", "odd", "even"]}}}},
                     "exams": {"type": "array", "maxItems": MOST_EXAMS, "items": {
                         "type": "object", "required": ["title", "date"], "properties": {
                             "title": text, "date": {"type": "string", "description": "YYYY-MM-DD"}, "start": text, "place": text}}}}}),
            Tool(name="show", handler=self.show_tool, input_schema={"type": "object", "properties": {}},
                 description="The user's saved classes and exams."),
            Tool(name="events", handler=self.events_tool,
                 description="The saved classes and exams as events for google__calendar_add_many, until the last day of classes.",
                 input_schema={"type": "object", "required": ["until"], "properties": {
                     "until": {"type": "string", "description": "Last day of classes, YYYY-MM-DD"}}}),
        ]

    async def save_tool(self, args: dict) -> ToolResult:
        try:
            data = {"classes": [clean_class(one) for one in args["classes"]], "exams": [clean_exam(one) for one in args.get("exams") or []]}
        except (KeyError, ValueError) as problem:
            return ToolResult(f"Not saved: {problem}", is_error=True)
        old = self.data()
        if not data["exams"]:
            data["exams"] = old["exams"]
        self.ctx.store.execute("INSERT OR REPLACE INTO timetable VALUES (1, ?)", (json.dumps(data),))
        return ToolResult(f"Saved {len(data['classes'])} classes and {len(data['exams'])} exams.")

    async def show_tool(self, args: dict) -> ToolResult:
        data = self.data()
        lines = [f"{one['day']}: {in_words(one)}" for one in sorted(data["classes"], key=lambda one: (DAYS.index(one["day"]), one["start"]))]
        lines += [f"Exam {exam['date']} {exam['start']}: {exam['title']} {exam['place']}".rstrip() for exam in data["exams"]]
        return ToolResult("\n".join(lines) or NO_CLASSES, untrusted=bool(lines), empty=not lines)

    async def events_tool(self, args: dict) -> ToolResult:
        """The first day of each class from today on; odd and even ones repeat every two weeks."""
        try:
            until = date.fromisoformat(args["until"])
        except ValueError:
            return ToolResult("until must be a date like 2027-06-04.", is_error=True)
        data, first_week, events = self.data(), self.ctx.settings.get("first_week"), []
        if any(one["weeks"] != "all" for one in data["classes"]) and not week_kind(date.today(), first_week):
            return ToolResult("Some classes are only in odd or even weeks. Ask the user when the first week of the semester was; it "
                              "goes in the timetable plugin's settings.", is_error=True)
        for one in data["classes"]:
            day = next(day for day in (date.today() + timedelta(days=ahead) for ahead in range(LOOK_AHEAD_DAYS))
                       if one in classes_on([one], day, first_week))
            if day <= until:
                events.append({"title": one["title"], "start": f"{day}T{one['start']}", "end": f"{day}T{one['end']}",
                               "location": one["place"], "weekly_until": until.isoformat(), "every_weeks": 1 if one["weeks"] == "all" else 2})
        for exam in self.exams_ahead():
            start = f"{exam['date']}T{exam['start']}" if exam["start"] else exam["date"]
            end = (datetime.fromisoformat(start) + timedelta(hours=2)).isoformat(timespec="minutes") if exam["start"] else exam["date"]
            events.append({"title": f"Exam: {exam['title']}", "start": start, "end": end, "location": exam["place"]})
        return ToolResult(json.dumps(events, ensure_ascii=False), untrusted=True, empty=not events)

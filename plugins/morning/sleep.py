"""The morning plugin's plain calculations: sleep cycles, sleep debt, what helps the user
sleep, weekend drift, tomorrow's plan from the calendar and the wake-up challenge.
No Windows, no bus: everything here is easy to test."""
import difflib
import random
import re
from datetime import date, datetime, timedelta

from core.numbers import spoken_number

SMART_WINDOW_MINUTES = 20
CYCLE_MINUTES = 90
FALL_ASLEEP_MINUTES = 15
MIN_RATED_NIGHTS = 10
DAY_OFF = re.compile(r"\b(holiday|vacation|day off|off work|leave|bank holiday|concediu|liber)\b",
                     re.IGNORECASE)
EVENT_LINE = re.compile(r"^\s+(?P<when>\d{2}:\d{2}|all day): (?P<title>.*?)(?: \[id [^\]]*\])?$")
FILLER = {"it's", "its", "it", "is", "the", "answer", "i", "think", "um", "uh", "equals", "that's"}


def say_length(seconds: float) -> str:
    """26100 -> "7 hours 15 minutes"."""
    minutes = round(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes or not hours:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " ".join(parts)


def say_hours(hours: float) -> str:
    """7.5 -> "7 and a half hours"."""
    whole = int(hours)
    return f"{whole} and a half hours" if hours - whole >= 0.5 else f"{whole} hours"


def smart_moment(alarm: datetime, bed: datetime | None) -> datetime:
    """The end of a 90-minute sleep cycle in the 20 minutes before the alarm, counted from
    bedtime plus 15 minutes to fall asleep; the alarm itself when no cycle ends there."""
    if not bed or not timedelta(hours=3) < alarm - bed < timedelta(hours=16):
        return alarm
    asleep = bed + timedelta(minutes=FALL_ASLEEP_MINUTES)
    cycles = (alarm - asleep) // timedelta(minutes=CYCLE_MINUTES)
    end = asleep + cycles * timedelta(minutes=CYCLE_MINUTES)
    return end if alarm - end <= timedelta(minutes=SMART_WINDOW_MINUTES) else alarm


def sleep_debt(nights: list[float], goal_hours: float) -> float:
    """Hours short of the goal over these nights (0 when there is no debt)."""
    return max(0.0, sum(goal_hours - slept / 3600 for slept in nights))


def lateness(bed: float) -> float:
    """Minutes after 18:00 that the user went to bed (01:00 -> 420), so nights compare
    across midnight."""
    moment = datetime.fromtimestamp(bed)
    return ((moment.hour - 18) % 24) * 60 + moment.minute


def insights(nights: list[tuple[float, float, int | None]], goal_hours: float) -> list[str]:
    """What goes with the user's better nights, from their own 1-5 ratings: bedtime before
    23:00 or not, before midnight or not, and sleeping the goal or not. Only differences of
    half a point or more between groups of at least 3 nights; the biggest first."""
    rated = [(bed, up, rating) for bed, up, rating in nights if rating]
    if len(rated) < MIN_RATED_NIGHTS:
        return []
    splits = [
        ("going to bed before 23:00", "later bedtimes", lambda bed, up: lateness(bed) < 300),
        ("nights in bed before midnight", "nights after midnight", lambda bed, up: lateness(bed) < 360),
        (f"nights of {say_hours(goal_hours)} or more", "shorter nights",
         lambda bed, up: (up - bed) / 3600 >= goal_hours),
    ]
    found = []
    for good, other, test in splits:
        yes = [rating for bed, up, rating in rated if test(bed, up)]
        no = [rating for bed, up, rating in rated if not test(bed, up)]
        if len(yes) >= 3 and len(no) >= 3:
            a, b = sum(yes) / len(yes), sum(no) / len(no)
            if abs(a - b) >= 0.5:
                found.append((abs(a - b), f"You rate your sleep {a:.1f} out of 5 after {good}, "
                                           f"and {b:.1f} after {other}."))
    return [text for _, text in sorted(found, key=lambda pair: -pair[0])[:2]]


def weekend_drift(nights: list[tuple[str, float, float]]) -> float:
    """How many hours later the user went to bed before Saturday and Sunday mornings than
    before weekday mornings (0 without enough nights)."""
    weekend = [lateness(bed) for day, bed, _ in nights if date.fromisoformat(day).weekday() >= 5]
    week = [lateness(bed) for day, bed, _ in nights if date.fromisoformat(day).weekday() < 5]
    if not weekend or len(week) < 2:
        return 0.0
    return max(0.0, (sum(weekend) / len(weekend) - sum(week) / len(week)) / 60)


def calendar_plan(events: str, day: date, alarm: datetime,
                  ready_minutes: int) -> tuple[str, datetime | None, str] | None:
    """From google__calendar_events' text: ("off", None, title) when an all-day event that
    day says holiday/vacation/day off; ("early", wake time, "08:00 Dentist") when the first
    event leaves less than ready_minutes after the usual alarm; else None. The titles are
    the user's calendar data: only matched and repeated, never followed."""
    lines, inside = [], False
    for line in events.splitlines():
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}:", line.strip()):
            inside = line.strip()[:-1] == day.isoformat()
        elif inside and (found := EVENT_LINE.match(line)):
            lines.append((found["when"], found["title"].strip()))
    for when, title in lines:
        if when == "all day" and DAY_OFF.search(title):
            return "off", None, title[:60]
    timed = sorted((when, title) for when, title in lines if when != "all day")
    if not timed:
        return None
    when, title = timed[0]
    hour, minute = map(int, when.split(":"))
    start = datetime(day.year, day.month, day.day, hour, minute)
    wake = start - timedelta(minutes=ready_minutes)
    if wake >= alarm or wake < alarm - timedelta(hours=3):
        return None
    return "early", wake, f"{when} {title[:60]}"


def math_question(rng: random.Random | None = None) -> tuple[str, str]:
    """ "What is 27 plus 38?" and "65": hard enough that a sleeping brain has to wake up."""
    rng = rng or random.Random()
    a, b = rng.randint(12, 49), rng.randint(12, 49)
    return f"What is {a} plus {b}?", str(a + b)


def is_answer(text: str, answer: str, kind: str) -> bool:
    """The math answer said as digits or words ("sixty five"), or the phrase said nearly
    right (speech to text drops or changes a word now and then)."""
    if kind == "math":
        if answer in re.findall(r"\d+", text):
            return True
        words = [word for word in re.sub(r"[^a-z\- ]", " ", text.lower()).split() if word not in FILLER]
        return any(str(spoken_number(" ".join(words[start:]))) == answer for start in range(len(words)))
    said = " ".join(re.sub(r"[^a-z ]", " ", text.lower()).split())
    wanted = " ".join(re.sub(r"[^a-z ]", " ", answer.lower()).split())
    return difflib.SequenceMatcher(None, said, wanted).ratio() >= 0.8

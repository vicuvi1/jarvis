"""What starts a protocol besides its name: other phrases, a time of day, or something that
happens (an email, a meeting soon, being back at the PC).

  {"kind": "voice", "phrases": ["start my morning"]}
  {"kind": "schedule", "at": "07:30", "days": [0, 1, 2, 3, 4], "catch_up": "run_late:120"}
  {"kind": "event", "source": "email", "match": {"from_domain": "university.ro"}}

Pure functions, so tests can use any clock. The plugin keeps when each schedule last ran.
"""
import json
import re
from datetime import datetime, timedelta

from core.schedule import ON_TIME, missed
from plugins.protocols.hands import CantDo

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
CATCH_UP = re.compile(r"run_late:(\d{1,3})|skip_and_tell|skip_silently")
LATEST_LATE_MINUTES = 180
DEFAULT_CATCH_UP = "run_late:180"
MAX_PHRASES = 5
MAX_TRIGGERS = 8
# What sends events on bus topic "event", and the fields a trigger's match can test.
# Sent by: watchers (email, calendar, weather), the protocols plugin itself (idle, app) and the
# tasks plugin's "work" updates (job). An event may carry more fields than these (an email's id
# and preview); every field becomes a variable event_<field>, never a step.
SOURCES = {
    "email": ("from", "from_domain", "subject", "important"),
    "calendar": ("title", "minutes_before"),
    "idle": ("state",),
    "app": ("name", "state"),
    "job": ("status", "goal"),
    "weather": ("kind",),
}
EVENT_FIELDS = {"id", "preview", "start", "hour", "minutes", *(
    field for fields in SOURCES.values() for field in fields)}
EVENT_NAMES = {"event", *(f"event_{field.replace('-', '_')}" for field in EVENT_FIELDS)}
# "Up to": a meeting-prep trigger at 15 fires once when the meeting is 15 minutes away or less.
AT_MOST = {"minutes_before"}
RATE_LIMIT_SECS = 10 * 60
WHY = {
    "email": "A new email fits the {name} protocol.",
    "calendar": "A meeting is coming up, and the {name} protocol starts then.",
    "idle": "The {name} protocol starts when you're away or back.",
    "app": "An app opened or closed, and the {name} protocol starts then.",
    "job": "A background job ended, and the {name} protocol starts then.",
    "weather": "Rain is coming, and the {name} protocol starts then.",
}


def phrase_of(text: str) -> str:
    """ "Start my morning!" -> "start my morning": how phrases are kept and compared."""
    return " ".join(re.sub(r"[^\w\s'-]", " ", str(text).lower()).split())


def days_of(days) -> list[int]:
    """[0, 1], ["mon", "tue"], "mon-fri", "weekdays", "weekends" or None (every day)."""
    if days in (None, "", "every day", "daily"):
        return list(range(7))
    if days in ("weekdays", "mon-fri"):
        return [0, 1, 2, 3, 4]
    if days in ("weekends", "sat-sun"):
        return [5, 6]
    if isinstance(days, str):
        days = re.split(r"[,\s]+", days.strip())
    found = set()
    for day in days if isinstance(days, list) else []:
        if isinstance(day, int) and 0 <= day <= 6:
            found.add(day)
        elif isinstance(day, str) and day[:3].lower() in DAYS:
            found.add(DAYS.index(day[:3].lower()))
        else:
            raise CantDo("The days aren't valid.")
    if not found:
        raise CantDo("Choose at least one day.")
    return sorted(found)


def days_text(days: list[int]) -> str:
    """[0, 1, 2, 3, 4] -> "on weekdays"; [4] -> "on Friday"."""
    if len(days) == 7:
        return "every day"
    if days == [0, 1, 2, 3, 4]:
        return "on weekdays"
    if days == [5, 6]:
        return "on weekends"
    return "on " + ", ".join(DAY_NAMES[day] for day in days)


def clean_triggers(triggers, name: str) -> list[dict]:
    """The triggers, checked. The name always stays a voice trigger. CantDo says what is wrong."""
    if not isinstance(triggers, list) or len(triggers) > MAX_TRIGGERS:
        raise CantDo(f"A protocol has at most {MAX_TRIGGERS} triggers.")
    phrases, clean = [name], []
    for trigger in triggers:
        kind = trigger.get("kind") if isinstance(trigger, dict) else None
        if kind == "voice":
            for phrase in trigger.get("phrases") or []:
                phrase = phrase_of(phrase)
                if phrase and phrase not in phrases:
                    if len(phrase.split()) < 2 or len(phrase) > 60:
                        raise CantDo("A phrase needs two words or more, like “start my day”.")
                    phrases.append(phrase)
        elif kind == "schedule":
            clean.append(clean_schedule(trigger))
        elif kind == "event":
            clean.append(clean_event(trigger))
        else:
            raise CantDo("I don't know this kind of trigger.")
    if len(phrases) > MAX_PHRASES + 1:
        raise CantDo(f"A protocol has at most {MAX_PHRASES} other phrases.")
    return [{"kind": "voice", "phrases": phrases}, *clean]


def clean_schedule(trigger: dict) -> dict:
    clock = CLOCK.fullmatch(str(trigger.get("at") or "").strip())
    if not clock:
        raise CantDo("The time must be like 07:30.")
    catch_up = str(trigger.get("catch_up") or DEFAULT_CATCH_UP)
    late = CATCH_UP.fullmatch(catch_up)
    if not late or (late[1] and not 0 < int(late[1]) <= LATEST_LATE_MINUTES):
        raise CantDo("Running late goes up to 180 minutes.")
    return {"kind": "schedule", "at": f"{int(clock[1]):02d}:{clock[2]}",
            "days": days_of(trigger.get("days")), "catch_up": catch_up}


def clean_event(trigger: dict) -> dict:
    source = trigger.get("source")
    if source not in SOURCES:
        raise CantDo("Choose what the protocol waits for: " + ", ".join(SOURCES) + ".")
    match = trigger.get("match") or {}
    if not isinstance(match, dict):
        raise CantDo("What the event must match isn't valid.")
    for field, wanted in match.items():
        if field not in SOURCES[source]:
            raise CantDo(f"{'An' if source[0] in 'aeiou' else 'A'} {source} event has no {field}.")
        if not isinstance(wanted, str | int | float | bool) or len(str(wanted)) > 100:
            raise CantDo(f"What {field} must be isn't valid.")
        if field in AT_MOST and (isinstance(wanted, bool) or not isinstance(wanted, int)
                                 or not 0 <= wanted <= 120):
            raise CantDo("Minutes before goes from 0 to 120.")
    return {"kind": "event", "source": source, "match": dict(match)}


def matches(match: dict, data: dict) -> bool:
    """Every field of the trigger's match fits the event: for text, contained in it (any case);
    yes/no and other numbers equal; minutes_before at most the trigger's number."""
    for field, wanted in match.items():
        have = data.get(field)
        if field in AT_MOST:
            if not isinstance(have, int | float) or have > wanted:
                return False
        elif isinstance(wanted, bool) or isinstance(have, bool):
            if bool(have) != (wanted if isinstance(wanted, bool) else
                              str(wanted).lower() in ("true", "yes", "1")):
                return False
        elif isinstance(wanted, int | float):
            if have != wanted:
                return False
        elif str(wanted).lower() not in str(have if have is not None else "").lower():
            return False
    return True


def minutes_of(clock: str) -> int:
    hour, minute = clock.split(":")
    return int(hour) * 60 + int(minute)


def schedule_key(protocol_id: int, trigger: dict) -> str:
    return f"{protocol_id}|{trigger['at']}|{','.join(map(str, trigger['days']))}"


def last_time(last_run: str | None, now: datetime) -> datetime:
    """When the schedule last ran; a new schedule looks back only as far as one on time."""
    return datetime.fromisoformat(last_run) if last_run else now - ON_TIME - timedelta(seconds=1)


def due(trigger: dict, last_run: str | None, now: datetime) -> tuple[str, datetime | None,
                                                                      list[datetime]]:
    """What to do now: ("run" | "late" | "skip" | "wait", the time it was due, older ones that
    were missed). "wait": nothing is due."""
    times = missed(minutes_of(trigger["at"]), trigger["days"], last_time(last_run, now), now)
    if not times:
        return "wait", None, []
    moment, older = times[-1], times[:-1]
    lateness = now - moment
    if lateness <= ON_TIME:
        return "run", moment, older
    late = CATCH_UP.fullmatch(trigger["catch_up"])
    if late and late[1] and lateness <= timedelta(minutes=int(late[1])):
        return "late", moment, older
    return "skip", moment, older


def tells(trigger: dict) -> bool:
    """Whether skipped runs are told to the user."""
    return trigger["catch_up"] != "skip_silently"


def event_text(trigger: dict) -> str:
    """When an event starts it, in words: "when an email from university.ro comes"."""
    match = trigger.get("match") or {}
    source = trigger.get("source")
    if source == "email":
        sender = match.get("from") or match.get("from_domain")
        important = str(match.get("important", "")).lower() in ("true", "yes", "1")
        return (f"when an {'important ' if important else ''}email" + (f" from {sender}" if sender else "")
                + (f" about “{match['subject']}”" if match.get("subject") else "") + " comes")
    if source == "calendar":
        meeting = f"“{match['title']}”" if match.get("title") else "a meeting"
        minutes = match.get("minutes_before")
        return f"{minutes} minutes before {meeting}" if minutes else f"when {meeting} is coming up"
    if source == "idle":
        return {"away": "when you leave the PC", "back": "when you come back to the PC"}.get(
            match.get("state"), "when you leave the PC or come back")
    if source == "app":
        does = {"opened": "opens", "closed": "closes"}.get(match.get("state"), "opens or closes")
        return f"when {match.get('name') or 'an app'} {does}"
    if source == "job":
        return ("when a task" + (f" about “{match['goal']}”" if match.get("goal") else "")
                + (" is done" if match.get("status") == "done" else " ends")
                + (f" as {match['status']}" if match.get("status") not in (None, "", "done") else ""))
    return "when rain is coming" if source == "weather" else "when something happens"


def schedule_text(trigger: dict) -> str:
    return f"{trigger['at']} {days_text(trigger['days'])}"


def event_values(data: dict) -> dict:
    """The variables a run started by this event gets: event (all of it, as data) and
    event_<field> for each known field. Text is cut short; nothing here is ever a step."""
    fields = {field: value if isinstance(value, int | float | bool) else str(value)[:500]
              for field, value in data.items() if field in EVENT_FIELDS and value is not None}
    return {"event": fields} | {f"event_{field}": value for field, value in fields.items()}


def thing_key(trigger: dict) -> str:
    """Which trigger this is, for the rate limit: its kind, source and match."""
    return json.dumps(trigger, sort_keys=True)

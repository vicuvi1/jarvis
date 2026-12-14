"""Schedules: when a time of day on chosen weekdays is due, and what to do with runs the PC
slept through. Pure functions, so tests can use any clock.

A schedule is (minutes after midnight, weekdays 0=Monday). Times are local wall-clock times.
Policies for a run that was missed (the user's defaults, roadmap phase 1, section 0):
  routine, task: run late up to 3 hours and say so; older ones are skipped and reported.
  ask: only on time; a missed one is skipped and reported.
"""
from datetime import datetime, timedelta

ON_TIME = timedelta(minutes=10)
LATE_LIMIT = {"routine": timedelta(hours=3), "task": timedelta(hours=3), "ask": ON_TIME}
RETRY_SECS = (30, 120, 600)
JUMP_SECS = 90


def at(day: datetime, minutes: int) -> datetime:
    return day.replace(hour=minutes // 60, minute=minutes % 60, second=0, microsecond=0)


def next_due(minutes: int, days: list[int], after: datetime) -> datetime | None:
    """The first scheduled time strictly after `after`."""
    for offset in range(8):
        moment = at(after + timedelta(days=offset), minutes)
        if moment.weekday() in days and moment > after:
            return moment
    return None


def missed(minutes: int, days: list[int], last_run: datetime | None, now: datetime,
           horizon: timedelta = timedelta(days=7)) -> list[datetime]:
    """Every scheduled time after last_run (or within the horizon) up to now, oldest first."""
    start = max(last_run or now - horizon, now - horizon)
    found, moment = [], next_due(minutes, days, start)
    while moment is not None and moment <= now:
        found.append(moment)
        moment = next_due(minutes, days, moment)
    return found


def decide(kind: str, due: datetime, now: datetime) -> str:
    """"run" (on time), "late" (run and say it is late) or "skip"."""
    lateness = now - due
    if lateness <= ON_TIME:
        return "run"
    return "late" if lateness <= LATE_LIMIT.get(kind, ON_TIME) else "skip"


def retry_after(attempts: int) -> int | None:
    """Seconds before the next try after `attempts` failures, or None: give up."""
    return RETRY_SECS[attempts - 1] if 0 < attempts <= len(RETRY_SECS) else None


def clock_jumped(last_wall: float, last_mono: float, wall: float, mono: float) -> bool:
    """The wall clock moved much more than the monotonic one: the PC slept or the time changed."""
    return abs((wall - last_wall) - (mono - last_mono)) > JUMP_SECS

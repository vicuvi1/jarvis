"""What the user usually starts at this time of day: a mode or a protocol, from plain counting."""
from collections import defaultdict
from datetime import datetime, timedelta

LOOK_BACK_DAYS = 21
WINDOW_MINUTES = 40
DAYS_NEEDED = 3


def usually_now(starts: list[tuple[float, str, str]], now: datetime) -> dict | None:
    """starts: (time, kind, name). The one started within WINDOW_MINUTES of this time of day on the
    most days (at least DAYS_NEEDED, and one of them on this weekday), unless it already was today."""
    minute, days, last = now.hour * 60 + now.minute, defaultdict(set), {}
    for ts, kind, name in starts:
        when = datetime.fromtimestamp(ts)
        if when.date() == now.date():
            last[kind, name] = True
        apart = abs(when.hour * 60 + when.minute - minute)
        if timedelta(0) < now - when <= timedelta(days=LOOK_BACK_DAYS) and min(apart, 1440 - apart) <= WINDOW_MINUTES:
            days[kind, name].add(when.date())
    found = [(len(on), key) for key, on in days.items() if len(on) >= DAYS_NEEDED and key not in last
             and any(day.weekday() == now.weekday() for day in on)]
    if not found:
        return None
    times, (kind, name) = max(found)
    return {"kind": kind, "name": name, "days": times}

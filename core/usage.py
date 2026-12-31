"""What the AI costs: every call is logged with its token counts. Claude's cost is worked out
from a price table; another provider's from the prices the user filled in (core/providers.py).
An estimate, not the bill: the real one is in the provider's own console."""
import sqlite3
import time
from datetime import datetime

# Dollars per million tokens: input, output, cache read, cache write.
PRICES = {
    "claude-haiku": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet": (2.00, 10.00, 0.10, 2.50),
    "claude-opus": (4.00, 20.00, 0.20, 5.00),
}
CLAUDE = "Claude"
SOURCE_NAMES = {"voice": "questions", "titles": "conversation titles", "tasks": "background tasks", "dictation": "dictation",
                "second_opinion": "second opinions", "memory": "memory suggestions",
                "journal": "the journal", "meetings": "meeting notes",
                "provider_test": "connection tests", "web": "web searches", "media": "media",
                "growth_night": "Growth's night shift"}
OWN_LIMITS = ("growth", SOURCE_NAMES["growth_night"])  # Growth's calls, as calls_since names them
LIMIT_REACHED = "Daily spending limit reached. Paid jobs are paused."
UNKNOWN_MODEL_PRICE = PRICES["claude-opus"]


def cost(model: str, tokens_in: int, tokens_out: int, cache_read: int, cache_write: int) -> float:
    """Dollars for one call. tokens_in is what was not read from or written to the cache."""
    price = next((price for family, price in PRICES.items() if model.startswith(family)),
                 UNKNOWN_MODEL_PRICE)
    counts = (tokens_in, tokens_out, cache_read, cache_write)
    return sum(count * dollars for count, dollars in zip(counts, price, strict=True)) / 1_000_000


def log_usage(db: sqlite3.Connection, source: str, model: str, tokens_in: int, tokens_out: int,
              cache_read: int = 0, cache_write: int = 0, provider: str = CLAUDE,
              dollars: float | None = None):
    """source says what the call was for: "voice", "dictation" or a plugin's name.
    dollars: only for other providers than Claude, None when the price isn't known."""
    db.execute(
        "INSERT INTO usage (ts, source, model, tokens_in, tokens_out, cache_read, cache_write, "
        "provider, dollars) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (time.time(), source, model, tokens_in, tokens_out, cache_read or 0, cache_write or 0,
         provider, dollars))


def calls_since(db: sqlite3.Connection, since: float) -> list[dict]:
    """Every call since that time, newest first. dollars is None when the price isn't known."""
    calls = []
    rows = db.execute(
        "SELECT ts, source, provider, model, dollars, tokens_in, tokens_out, cache_read, "
        "cache_write FROM usage WHERE ts > ? ORDER BY ts DESC", (since,))
    for ts, source, provider, model, dollars, *counts in rows:
        if provider == CLAUDE:
            dollars = cost(model, *counts)
        tokens_in, tokens_out, cache_read, cache_write = counts
        calls.append({"ts": ts, "source": SOURCE_NAMES.get(source, source), "provider": provider,
                      "model": model, "dollars": dollars, "tokens_out": tokens_out,
                      "tokens_in": tokens_in + cache_read + cache_write})
    return calls


def add_up(calls: list[dict], label) -> list[dict]:
    """The calls grouped by label(call), most expensive group first."""
    groups: dict[str, dict] = {}
    for call in calls:
        group = groups.setdefault(label(call), {
            "name": label(call), "dollars": 0.0, "calls": 0, "tokens_in": 0, "tokens_out": 0,
            "unpriced": 0})
        group["dollars"] += call["dollars"] or 0.0
        group["calls"] += 1
        group["tokens_in"] += call["tokens_in"]
        group["tokens_out"] += call["tokens_out"]
        group["unpriced"] += call["dollars"] is None
    return sorted(groups.values(), key=lambda group: (-group["dollars"], -group["calls"]))


def spend_report(db: sqlite3.Connection, since: float, *, include_growth=True) -> dict:
    """Everything the Spending panel shows: the total, what it went to, which AI got it, each
    day, and the newest calls."""
    calls = calls_since(db, since)
    if not include_growth:
        calls = [call for call in calls if call["source"] not in OWN_LIMITS]
    days = add_up(calls, lambda call: datetime.fromtimestamp(call["ts"]).strftime("%Y-%m-%d"))
    return {
        "total": (add_up(calls, lambda call: "total") or [None])[0],
        "by_source": add_up(calls, lambda call: call["source"]),
        "by_model": add_up(calls, lambda call: f"{call['provider']} · {call['model']}"),
        "by_day": sorted(days, key=lambda day: day["name"]),
        "recent": calls[:30],
    }


def spend_since(db: sqlite3.Connection, since: float) -> dict[str, float]:
    """Dollars spent since that time, per source (as it is called in SOURCE_NAMES)."""
    return {group["name"]: group["dollars"]
            for group in add_up(calls_since(db, since), lambda call: call["source"])}


def spent_today(db, now: datetime | None = None) -> float:
    """Dollars of today's priced calls, from local midnight, that count for the daily limit.
    Growth has its own limits (plugins/growth/purse.py, night.py), so its calls are not
    in here; the Spending panel still shows them. A call without a known price counts as 0.
    Rounded to a millionth of a cent, so that sums of small amounts reach a limit they equal."""
    midnight = (now or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
    spent = spend_since(db, midnight.timestamp())
    return round(sum(dollars for source, dollars in spent.items() if source not in OWN_LIMITS), 8)


def budget_reached(db, settings) -> bool:
    """Stop before the next expensive job step. A limit of 0 means there is none."""
    limit = settings.get("daily_limit")
    if not limit or not settings.get("pause_paid_jobs"):
        return False
    return spent_today(db) >= limit

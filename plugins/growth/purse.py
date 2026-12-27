"""Growth's independent daily and monthly caps. No provider calls in the local watcher."""
import math
import threading
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

from core import usage


def cents(value):
    """Limits are non-negative dollar amounts, with at most two decimal places."""
    if type(value) not in (float, int) or not 0 <= value <= 999999:
        raise ValueError("Enter an amount from $0 to $999999.")
    amount = Decimal(str(value)) * 100
    if amount != int(amount):
        raise ValueError("Use at most two decimal places.")
    return int(amount)


def balance(db, store, now):
    day, month = store.execute("SELECT daily, monthly FROM controls").fetchone()
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    today = midnight.timestamp()
    start = midnight.replace(day=1).timestamp()
    rows = db.execute(
        "SELECT ts, provider, model, dollars, tokens_in, tokens_out, cache_read, cache_write "
        "FROM usage WHERE source='growth' AND ts >= ?", (start,))
    daily = monthly = Decimal(0)
    unknown = False
    for ts, provider, model, dollars, *counts in rows:
        if provider == usage.CLAUDE:
            dollars = usage.cost(model, *counts) if known_price(model) else None
        if dollars is None or not math.isfinite(dollars) or dollars < 0:
            unknown = True
            continue
        monthly += Decimal(str(dollars))
        if ts >= today:
            daily += Decimal(str(dollars))
    held = promised(store, now)
    return {"daily": day / 100, "monthly": month / 100,
            "today": float(daily + Decimal(held["daily"]) / MICRO),
            "month": float(monthly + Decimal(held["monthly"]) / MICRO),
            "unknown": unknown or held["unknown"]}


def known_price(model):
    return (model in ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
            and any(model.startswith(family + "-") for family in usage.PRICES))


def check(db, store, now, model, max_input, max_output):
    """Fail closed before a future, uncached Claude call with bounded input and output."""
    if not known_price(model) or any(type(n) is not int or n <= 0 for n in (max_input, max_output)):
        raise ValueError("Growth needs a known model price and token bounds.")
    amounts = balance(db, store, now)
    maximum = Decimal(str(usage.cost(model, max_input, max_output, 0, 0)))
    if amounts["unknown"]:
        raise ValueError("A previous Growth call has no price.")
    for period, cap in (("today", "daily"), ("month", "monthly")):
        if Decimal(str(amounts[period])) + maximum > Decimal(str(amounts[cap])):
            raise ValueError(f"That would exceed the {cap} Growth limit.")


# Holding money before a paid Growth job (round 3, 10). The usage table stays the one record of
# what was charged; `holds` in Growth's own store only keeps what is promised and not yet known.
# held -> released (nothing was sent) | settled (charged, written to usage once) | unknown (it may
# have been charged: counted in full and no new paid job until the owner says what it cost).
MICRO = 1_000_000  # a hold is kept in millionths of a dollar, as a whole number
QUOTE_SECS = 600
UNRESOLVED = "An earlier Growth job may have been charged. Say what it cost first."
lock = threading.Lock()


class Refused(ValueError):
    """A paid Growth job may not start. The words are for the owner."""


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS holds (id TEXT PRIMARY KEY, job TEXT, ts REAL, held INTEGER, "
                  "charged INTEGER, status TEXT, sent INTEGER DEFAULT 0, logged INTEGER DEFAULT 0, "
                  "provider TEXT, model TEXT, done REAL)")


def micro(dollars) -> int:
    """Dollars as whole millionths, rounded up. Only a plain, finite amount from 0 on."""
    if type(dollars) not in (float, int) or not math.isfinite(dollars) or not 0 <= dollars <= 999999:
        raise Refused("That is not an amount of money.")
    return int((Decimal(str(dollars)) * MICRO).to_integral_value(ROUND_CEILING))


def worst_case(price_in, price_out, max_input, max_output, tries=1) -> int:
    """The most a job can cost, in millionths: every try at its full input and output.
    Prices are dollars per million tokens, so tokens times price is millionths of a dollar."""
    for count in (max_input, max_output, tries):
        if type(count) is not int or not 0 < count <= 10_000_000:
            raise Refused("Growth needs whole token counts and tries above zero.")
    for price in (price_in, price_out):
        if type(price) not in (float, int) or not math.isfinite(price) or not 0 <= price < 10_000:
            raise Refused("Growth needs a known price.")
    one = Decimal(str(price_in)) * max_input + Decimal(str(price_out)) * max_output
    return int(one.to_integral_value(ROUND_CEILING)) * tries


def promised(store, now) -> dict:
    """What is held and not in the usage table yet, in millionths, for today and this month."""
    midnight = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    today, start = midnight.timestamp(), midnight.replace(day=1).timestamp()
    daily = monthly = 0
    unknown = False
    for ts, held, charged, status, logged in store.execute(
            "SELECT ts, held, charged, status, logged FROM holds WHERE status != 'released'"):
        unknown = unknown or status == "unknown"
        if status == "settled" and logged:
            continue
        amount = charged if status == "settled" else held
        # What may still be charged counts until it is known, however long ago it started
        if status != "settled" or ts >= start:
            monthly += amount
        if status != "settled" or ts >= today:
            daily += amount
    return {"daily": daily, "monthly": monthly, "unknown": unknown}


def reserve(db, store, now, hold_id, job, worst, per_job, provider="", model="") -> str:
    """Hold the most the job can cost, or refuse. One at a time: two jobs can't both take the last cents."""
    if any(type(n) is not int or n < 0 for n in (worst, per_job)):
        raise Refused("Growth needs a known highest cost.")
    with lock:
        amounts = balance(db, store, now)
        if amounts["unknown"]:
            raise Refused(UNRESOLVED)
        if worst > per_job:
            raise Refused("That could cost more than you allowed for one job.")
        for period, cap in (("today", "daily"), ("month", "monthly")):
            if micro(amounts[period]) + worst > micro(amounts[cap]):
                raise Refused(f"That would exceed the {cap} Growth limit.")
        store.execute("INSERT INTO holds (id, job, ts, held, status, provider, model) VALUES (?, ?, ?, ?, 'held', ?, ?)",
                      (hold_id, job, now, worst, provider, model))
    return hold_id


def mark_sent(store, hold_id) -> bool:
    """Right before the request leaves: from here on it may have been charged."""
    return store.execute("UPDATE holds SET sent=1 WHERE id=? AND status='held'", (hold_id,)).rowcount == 1


def release(store, hold_id) -> bool:
    """Cancelled in time. Only a job that sent nothing gets its money back; else nobody knows the bill."""
    with lock:
        if store.execute("UPDATE holds SET status='released' WHERE id=? AND status='held' AND sent=0",
                         (hold_id,)).rowcount == 1:
            return True
        store.execute("UPDATE holds SET status='unknown' WHERE id=? AND status='held'", (hold_id,))
        return False


def settle(db, store, now, hold_id, dollars, *, was="held") -> bool:
    """The job is over and this is what it cost. Once: a second answer for the same job changes nothing."""
    charged = micro(dollars)
    with lock:
        if store.execute("UPDATE holds SET status='settled', charged=?, done=? WHERE id=? AND status=?",
                         (charged, now, hold_id, was)).rowcount != 1:
            return False
        _write_usage(db, store, hold_id)
    return True


def resolve(db, store, now, hold_id, dollars) -> bool:
    """The owner says what a job of unknown cost was charged (0 when the provider shows nothing)."""
    return settle(db, store, now, hold_id, dollars, was="unknown")


def _write_usage(db, store, hold_id):
    """The charge goes into the usage table once; `logged` is set after it, and after_restart looks
    for the row before writing it again."""
    ts, charged, provider, model = store.execute(
        "SELECT done, charged, provider, model FROM holds WHERE id=?", (hold_id,)).fetchone()
    there = db.execute("SELECT 1 FROM usage WHERE source='growth' AND ts=? AND model=?", (ts, model)).fetchone()
    if not there:
        db.execute("INSERT INTO usage (ts, source, model, tokens_in, tokens_out, cache_read, cache_write, provider, "
                   "dollars) VALUES (?, 'growth', ?, 0, 0, 0, 0, ?, ?)",
                   (ts, model, f"Growth · {provider}", charged / MICRO))
    store.execute("UPDATE holds SET logged=1 WHERE id=?", (hold_id,))


def after_restart(db, store) -> dict:
    """Jarvis closed in the middle. A job that had sent nothing gets its money back; one that had sent
    stays held in full as "unknown"; a settled one that never reached the usage table is written now."""
    with lock:
        back = store.execute("UPDATE holds SET status='released' WHERE status='held' AND sent=0").rowcount
        unknown = store.execute("UPDATE holds SET status='unknown' WHERE status='held' AND sent=1").rowcount
        late = [row[0] for row in store.execute("SELECT id FROM holds WHERE status='settled' AND logged=0")]
        for hold_id in late:
            _write_usage(db, store, hold_id)
    return {"released": back, "unknown": unknown, "written": len(late)}


def open_holds(store) -> list[dict]:
    """What the owner still has to settle, without a word of any request."""
    return [{"id": hold_id, "job": job, "held": held / MICRO, "model": model, "ts": ts}
            for hold_id, job, held, model, ts in store.execute(
                "SELECT id, job, held, model, ts FROM holds WHERE status='unknown' ORDER BY ts")]

"""Growth's independent daily and monthly caps. No provider calls in the local watcher."""
import math
import threading
from datetime import datetime
from decimal import ROUND_CEILING, Decimal

from core import usage
from core.migrations import add_column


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
# A job that may send more than once gets one hold per transmission (`attempts`), so a first try that
# timed out stays unknown whatever the second try answers. The usage row carries the hold's id
# (`usage.event`, unique): the same attempt is never written twice, whatever its time and model.
MICRO = 1_000_000  # a hold is kept in millionths of a dollar, as a whole number
QUOTE_SECS = 600
UNRESOLVED = "An earlier Growth job may have been charged. Say what it cost first."
FROZEN = "A Growth request cost more than was held for it. Paid Growth work waits until you have looked."
TOKENS = ("tokens_in", "tokens_out", "cache_read", "cache_write")
lock = threading.Lock()


class Refused(ValueError):
    """A paid Growth job may not start. The words are for the owner."""


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS holds (id TEXT PRIMARY KEY, job TEXT, ts REAL, held INTEGER, "
                  "charged INTEGER, status TEXT, sent INTEGER DEFAULT 0, logged INTEGER DEFAULT 0, "
                  "provider TEXT, model TEXT, done REAL)")
    for column in ("parent", "note"):
        add_column(store, "holds", column, "TEXT")
    for column in TOKENS:  # as the service counted them; empty when it gave no count
        add_column(store, "holds", column, "INTEGER")
    store.execute("CREATE TABLE IF NOT EXISTS purse_state (id INTEGER PRIMARY KEY CHECK(id=1), frozen TEXT)")
    store.execute("INSERT OR IGNORE INTO purse_state VALUES (1, '')")


def frozen(store) -> str:
    """Why no paid Growth job may start, or "": a charge that was higher than what was held."""
    return store.execute("SELECT frozen FROM purse_state").fetchone()[0] or ""


def unfreeze(store):
    """The owner looked at the charge that was higher than its hold."""
    store.execute("UPDATE purse_state SET frozen=''")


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
        if frozen(store):
            raise Refused(FROZEN)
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


def attempts(store, hold_id, tries: int) -> list[str]:
    """One hold for each transmission a job may make, in place of the job's one hold: the same money,
    in `tries` parts. Each part is sent, released, settled or left unknown by itself."""
    with lock:
        row = store.execute("SELECT job, ts, held, provider, model FROM holds WHERE id=? AND status='held' AND sent=0",
                            (hold_id,)).fetchone()
        if not row or type(tries) is not int or tries < 1:
            raise Refused("That hold can't be divided.")
        job, ts, held, provider, model = row
        share = held // tries
        parts = [f"{hold_id}.{number}" for number in range(1, tries + 1)]
        store.execute("DELETE FROM holds WHERE id=?", (hold_id,))
        for number, part in enumerate(parts):
            store.execute("INSERT INTO holds (id, job, ts, held, status, provider, model, parent) VALUES (?,?,?,?,'held',?,?,?)",
                          (part, job, ts, share + (held - share * tries if number == 0 else 0), provider, model, hold_id))
    return parts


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


def unknown(store, hold_id, note="") -> bool:
    """Sent, and nobody knows the bill (no answer in time, an answer without a count). It stays held in
    full and paid work waits, whatever a later try answers, until the owner says what it cost."""
    with lock:
        return store.execute("UPDATE holds SET status='unknown', note=? WHERE id=? AND status='held' AND sent=1",
                             (note[:120], hold_id)).rowcount == 1


def settle(db, store, now, hold_id, dollars, *, was="held", tokens=None, note="") -> bool:
    """The job is over and this is what it cost. Once: a second answer for the same job changes nothing.
    tokens: the service's own counts (TOKENS), each a whole number or None. A charge above what was held
    is written as it is, and paid work is frozen until the owner has looked."""
    charged = micro(dollars)
    counts = [count if type(count) is int and count >= 0 else None for count in (tokens or (None,) * 4)]
    with lock:
        row = store.execute("SELECT held FROM holds WHERE id=? AND status=?", (hold_id, was)).fetchone()
        if not row or store.execute(
                "UPDATE holds SET status='settled', charged=?, done=?, note=?, tokens_in=?, tokens_out=?, cache_read=?, "
                "cache_write=? WHERE id=? AND status=?", (charged, now, note[:120], *counts, hold_id, was)).rowcount != 1:
            return False
        if charged > row[0]:
            store.execute("UPDATE purse_state SET frozen=?", (FROZEN,))
        _write_usage(db, store, hold_id)
    return True


def resolve(db, store, now, hold_id, dollars) -> bool:
    """The owner says what a job of unknown cost was charged (0 when the provider shows nothing)."""
    return settle(db, store, now, hold_id, dollars, was="unknown", note="said by the owner")


def _write_usage(db, store, hold_id):
    """The charge goes into the usage table once. The settled hold is the note to write it (`logged` 0);
    the row carries the hold's id, which the table keeps unique, so writing it again after a restart
    between the two steps adds nothing. Tokens the service didn't count are 0 there and empty here."""
    ts, charged, provider, model, *counts = store.execute(
        f"SELECT done, charged, provider, model, {', '.join(TOKENS)} FROM holds WHERE id=?", (hold_id,)).fetchone()
    db.execute("INSERT OR IGNORE INTO usage (ts, source, model, tokens_in, tokens_out, cache_read, cache_write, provider, "
               "dollars, event) VALUES (?, 'growth', ?, ?, ?, ?, ?, ?, ?, ?)",
               (ts, model, *(count or 0 for count in counts), f"Growth · {provider}", charged / MICRO, f"growth:{hold_id}"))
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
    return [{"id": hold_id, "job": job, "held": held / MICRO, "model": model, "ts": ts, "note": note or ""}
            for hold_id, job, held, model, ts, note in store.execute(
                "SELECT id, job, held, model, ts, note FROM holds WHERE status='unknown' ORDER BY ts")]

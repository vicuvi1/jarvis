"""Growth's independent daily and monthly caps. No provider calls in the local watcher."""
import math
from datetime import datetime
from decimal import Decimal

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
    return {"daily": day / 100, "monthly": month / 100, "today": float(daily),
            "month": float(monthly), "unknown": unknown}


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

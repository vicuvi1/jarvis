"""What Claude costs: every Claude call is logged with its token counts, and the cost is
worked out from a price table. An estimate, not the bill: the real one is in the Claude
Console."""
import sqlite3
import time

# Dollars per million tokens: input, output, cache read, cache write.
PRICES = {
    "claude-haiku": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet": (2.00, 10.00, 0.10, 2.50),
    "claude-opus": (4.00, 20.00, 0.20, 5.00),
}
UNKNOWN_MODEL_PRICE = PRICES["claude-opus"]


def cost(model: str, tokens_in: int, tokens_out: int, cache_read: int, cache_write: int) -> float:
    """Dollars for one call. tokens_in is what was not read from or written to the cache."""
    price = next((price for family, price in PRICES.items() if model.startswith(family)),
                 UNKNOWN_MODEL_PRICE)
    counts = (tokens_in, tokens_out, cache_read, cache_write)
    return sum(count * dollars for count, dollars in zip(counts, price, strict=True)) / 1_000_000


def log_usage(db: sqlite3.Connection, source: str, model: str, tokens_in: int, tokens_out: int,
              cache_read: int = 0, cache_write: int = 0):
    """source says what the call was for: "voice", "dictation" or a plugin's name."""
    db.execute(
        "INSERT INTO usage (ts, source, model, tokens_in, tokens_out, cache_read, cache_write) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (time.time(), source, model, tokens_in, tokens_out, cache_read or 0, cache_write or 0))


def spend_since(db: sqlite3.Connection, since: float) -> dict[str, float]:
    """Dollars spent since that time, per source."""
    spent: dict[str, float] = {}
    rows = db.execute(
        "SELECT source, model, tokens_in, tokens_out, cache_read, cache_write FROM usage "
        "WHERE ts > ?", (since,))
    for source, model, *counts in rows:
        spent[source] = spent.get(source, 0.0) + cost(model, *counts)
    return spent

"""What a service says about its models (round 4, brief 04): which exact ids it has, what each takes and
what each costs. For choosing a reviewer, and for knowing the price of one review before it starts.

The list is the service's own public one (an OpenAI-compatible `GET <address>/models`; OpenRouter's has
context length, input kinds, supported parameters and prices per token, request and image, as its
documentation of 2026-12 describes). It is fetched only when the owner asks for it in the room, without a
key, and kept with the time it was fetched. Fields a service leaves out are "unknown", never guessed.

Three words for what a model can do: "advertised" (the list says so), "observed" (a review with it really
worked that way here), "unknown". A text answer never proves that a model takes pictures.
"""
import json
import math
from urllib.parse import urlparse

STALE_SECS = 7 * 86400  # a price older than this starts no paid work by itself
LONGEST = 5_000_000  # bytes of one list
MOST_MODELS = 3000
FETCH_SECS = 20
PER_MILLION = 1_000_000
PRICE_PARTS = ("prompt", "completion", "request", "image", "internal_reasoning")


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS catalog (address TEXT PRIMARY KEY, fetched REAL, body TEXT)")
    store.execute("CREATE TABLE IF NOT EXISTS observed (address TEXT, model TEXT, what TEXT, at REAL, "
                  "PRIMARY KEY (address, model, what))")


def amount(text) -> float | None:
    """A price as the list gives it (a string or a number, dollars), or None when it is no plain amount."""
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and 0 <= number < 1000 else None


def entry(raw) -> dict | None:
    """One model of the list, with only what Jarvis uses. None for something that is no model."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not 0 < len(raw["id"]) <= 200:
        return None
    shape = raw.get("architecture") if isinstance(raw.get("architecture"), dict) else {}
    takes = shape.get("input_modalities") if isinstance(shape.get("input_modalities"), list) else None
    gives = shape.get("output_modalities") if isinstance(shape.get("output_modalities"), list) else None
    can = raw.get("supported_parameters") if isinstance(raw.get("supported_parameters"), list) else None
    top = raw.get("top_provider") if isinstance(raw.get("top_provider"), dict) else {}
    pricing = raw.get("pricing") if isinstance(raw.get("pricing"), dict) else None
    prices = None
    if pricing is not None and amount(pricing.get("prompt")) is not None and amount(pricing.get("completion")) is not None:
        # Per token in the list; kept per million tokens like Jarvis's other prices. Request and image: per one.
        steps = [pricing, *[one for one in pricing.get("overrides") or [] if isinstance(one, dict)]]
        if any(amount(step.get(part, 0)) is None for step in steps for part in ("prompt", "completion")):
            return None  # a price step that can't be read: not a model Growth can price
        # Per token in the list; kept per million tokens like Jarvis's other prices. Where the price rises
        # with the length of the request, the highest step counts. Request and image: per one.
        prices = {part: max(amount(step.get(part, 0)) for step in steps) * PER_MILLION for part in ("prompt", "completion")}
        for part in ("request", "image", "internal_reasoning"):
            if part in pricing:
                value = amount(pricing[part])
                if value is None:
                    prices = None  # a part that is there and can't be read: the price is not known
                    break
                prices[part] = value * PER_MILLION if part == "internal_reasoning" else value
    context = raw.get("context_length")
    longest = top.get("max_completion_tokens")
    return {"id": raw["id"], "name": str(raw.get("name") or raw["id"])[:120],
            "context": context if type(context) is int and context > 0 else None,
            "max_out": longest if type(longest) is int and longest > 0 else None,
            "text": None if takes is None or gives is None else "text" in takes and "text" in gives,
            "images": None if takes is None else "image" in takes,
            "structured": None if can is None else bool({"structured_outputs", "response_format"} & set(can)),
            "prices": prices, "expires": raw.get("expiration_date") if isinstance(raw.get("expiration_date"), str) else None}


def read(payload) -> list[dict]:
    """The models of a list. Raises ValueError when it is no list of models at all."""
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise ValueError("That service gave no list of models.")  # noqa: TRY004 - said to the owner like any other unreadable list
    return [one for one in map(entry, data[:MOST_MODELS]) if one]


def fetch(address: str) -> bytes:
    """The one request for a list: public, without a key or anything about this PC."""
    import httpx

    with httpx.Client(timeout=FETCH_SECS, follow_redirects=False) as client:
        answer = client.get(address.rstrip("/") + "/models", headers={"Accept": "application/json"})
    if answer.status_code != 200:
        raise ValueError(f"The service didn't give its list (answer {answer.status_code}).")
    if len(answer.content) > LONGEST:
        raise ValueError("That list is too long to be a list of models.")
    return answer.content


def refresh(store, address: str, now: float, get=fetch) -> dict:
    """Fetch and keep one service's list. Only ever called for the owner's click."""
    url = urlparse(address)
    if url.scheme != "https" and url.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("Only an https address, or this PC.")
    try:
        models = read(json.loads(get(address)))
    except ValueError as error:
        raise ValueError(str(error) if "service" in str(error) or "list" in str(error) else "That list can't be read.") from None
    except Exception as error:  # noqa: BLE001 - no connection, a timeout: said in plain words
        raise ValueError(f"The list couldn't be fetched ({type(error).__name__}).") from None
    store.execute("INSERT OR REPLACE INTO catalog VALUES (?, ?, ?)", (address.rstrip("/"), now, json.dumps(models)))
    return {"fetched": now, "models": len(models)}


def listed(store, address: str) -> tuple[float | None, list[dict]]:
    row = store.execute("SELECT fetched, body FROM catalog WHERE address=?", (address.rstrip("/"),)).fetchone()
    return (row[0], json.loads(row[1])) if row else (None, [])


def find(store, address: str, model: str) -> tuple[float | None, dict | None]:
    """(when the list was fetched, this exact model in it or None)."""
    fetched, models = listed(store, address)
    return fetched, next((one for one in models if one["id"] == model), None)


def observe(store, address: str, model: str, what: str, now: float):
    """A review with this model really used `what` ("text", "structured", "images") here."""
    store.execute("INSERT OR REPLACE INTO observed VALUES (?, ?, ?, ?)", (address.rstrip("/"), model, what, now))


def can(store, address: str, model: str) -> dict:
    """What is known about the model, each as "observed", "advertised", "not advertised" or "unknown"."""
    fetched, found = find(store, address, model)
    seen = {what for (what,) in store.execute("SELECT what FROM observed WHERE address=? AND model=?", (address.rstrip("/"), model))}
    known = {}
    for what in ("text", "images", "structured"):
        says = found[what] if found else None
        known[what] = "observed" if what in seen else "unknown" if says is None else "advertised" if says else "not advertised"
    return known | {"context": found["context"] if found else None, "fetched": fetched, "listed": bool(found),
                    "prices": found["prices"] if found else None}


def price(store, address: str, model: str, now: float, typed=None) -> tuple[dict | None, str]:
    """The price a review may be started on, and "" — or None and why not. Only the service's own list for
    this exact model counts, fetched within a week; a price typed in Settings is an estimate, and one that
    disagrees with the list stops the work until the owner looks."""
    fetched, found = find(store, address, model)
    if not found:
        return None, "This exact model is not in the service's list. Refresh the list, or check the model's id."
    if found["prices"] is None:
        return None, "The service's list gives no price that can be read for this model."
    if now - fetched > STALE_SECS:
        return None, "The price is more than a week old. Refresh the list first."
    listed_price = (found["prices"]["prompt"], found["prices"]["completion"])
    if typed and any(abs(mine - theirs) > 0.005 * max(theirs, 0.01) for mine, theirs in zip(typed, listed_price, strict=True)):
        return None, ("The price you typed in Settings and the service's list disagree. "
                      "Correct the one in Settings, then choose again.")
    return found["prices"], ""


def is_free(store, address: str, model: str, now: float) -> bool:
    """Every part of the listed price is zero, in a list fetched within a week."""
    prices, _ = price(store, address, model, now)
    return prices is not None and not any(prices.values())

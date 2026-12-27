"""Which model, if any, a Growth job may use: the owner's own decision, kept in Growth's store.

Four kinds of choice. "rules": no model, nothing leaves the PC (what Growth does today). "local": a
service the owner added whose address is this PC. "free": an online route with a verified price of
zero; nothing verifies that in this build, so it can't be chosen. "paid": an exact model with a known
price and the most the owner allows for one job.

Nothing here talks to a provider. A choice names one provider and one model; when that provider is
gone, changed, without a key or without a price, the job is refused: it never goes to another one.
Growth's choice is its own: it never reads or writes who answers questions (`brain`), who does
background jobs (`jobs_brain`) or the voice. Keys are only ever asked for as yes or no.
"""
import os
import uuid
from urllib.parse import urlparse

from core import providers, usage
from plugins.growth import purse

REMOTE_ENABLED = False  # no Growth job may send anything off this PC in this build
KINDS = {"rules": "Local rules only", "local": "On this computer", "free": "Free online", "paid": "Paid online"}
CLAUDE_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
# The one Growth job a model could help with. The bounds are part of the job, not of the model.
JOBS = {"group": {
    "title": "Group recurring problems",
    "today": "Done by plain rules on this PC.",
    "sends": "The names of the problem groups and up to 3 sentences from your talk log for each.",
    "max_input": 6000, "max_output": 800, "tries": 2}}
EXAMPLE = {"group": "Slow", "sentences": ["What's on my calendar tomorrow?", "Read my last email.", "Is it going to rain?"]}
WHY = {
    "off": "Growth is off.",
    "remote_off": "Sending Growth work to an online model is switched off in this build.",
    "no_free": "Nothing in this build can verify that an online route costs nothing. A price of 0 that "
               "you typed is not proof, and a free trial can start charging.",
    "gone": "That service is no longer in Settings, AI. Choose again: nothing else is used in its place.",
    "changed": "That service's address or model changed since you chose it. Choose again.",
    "not_local": "That service's address is not this PC.",
    "auto": "Choose an exact model. \"auto\" lets the service pick, also a paid one.",
    "no_key": "There is no API key for that service.",
    "no_price": "That model has no known price.",
    "no_max": "Say the most one job may cost.",
    "offline": "This PC is offline.",
    "limit": "The daily spending limit is reached and paid jobs are paused.",
}


class Blocked(purse.Refused):
    def __init__(self, code: str):
        super().__init__(WHY[code])
        self.code = code


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS choices (job TEXT PRIMARY KEY, kind TEXT, provider TEXT, model TEXT, "
                  "mark TEXT, most INTEGER, decided REAL)")
    purse.create(store)


def has_key(provider_id: str) -> bool:
    """Whether a key is saved. The key itself is never returned or shown."""
    if provider_id == providers.CLAUDE:
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    return providers.api_key({"id": provider_id}) != "no-key"


def is_local(provider: dict) -> bool:
    return urlparse(provider["base_url"]).hostname in providers.THIS_PC


def routes(settings: dict) -> list[dict]:
    """Every provider and exact model Growth could be pointed at, with where it is and what it costs."""
    found = [{"provider": providers.CLAUDE, "name": "Claude", "model": model, "local": False,
              "price": usage.PRICES[next(family for family in usage.PRICES if model.startswith(family))][:2],
              "price_source": "Jarvis's own price list (core/usage.py), an estimate"} for model in CLAUDE_MODELS]
    for one in settings.get("providers", []):
        price = None if one["price_in"] is None else (one["price_in"], one["price_out"])
        found.append({"provider": one["id"], "name": one["name"], "model": one["model"], "local": is_local(one),
                      "price": price, "price_source": "The prices you typed in Settings, AI" if price else "Unknown"})
    for route in found:
        route["mark"] = f"{route['provider']}|{route['model']}|{route['local']}"
    return found


def choice(store, job: str) -> dict:
    row = store.execute("SELECT kind, provider, model, mark, most, decided FROM choices WHERE job=?", (job,)).fetchone()
    if not row:
        return {"kind": "rules", "provider": "", "model": "", "mark": "", "most": 0, "decided": None}
    return dict(zip(("kind", "provider", "model", "mark", "most", "decided"), row, strict=True))


def problem(kind: str, route: dict | None, most: int, key=None, online=True) -> str:
    """Why this choice can't be used as it is: a key of WHY, or "" when nothing stands in the way."""
    if kind == "rules":
        return ""
    if kind == "free":
        return "no_free"
    if route is None:
        return "gone"
    if route["model"].strip().lower() in ("", "auto"):
        return "auto"
    if kind == "local":
        return "" if route["local"] else "not_local"
    if route["local"] or route["price"] is None:
        return "no_price"
    if not (key or has_key)(route["provider"]):
        return "no_key"
    if not most:
        return "no_max"
    if not online:
        return "offline"
    return "" if REMOTE_ENABLED else "remote_off"


def worst(job: str, route: dict) -> int:
    """The most this job can cost on that route, in millionths of a dollar."""
    bounds = JOBS[job]
    return purse.worst_case(*route["price"], bounds["max_input"], bounds["max_output"], bounds["tries"])


def decide(store, settings: dict, now: float, value) -> dict:
    """Save the owner's choice for one job. Only what could be used is saved; the rest says what is missing."""
    if not isinstance(value, dict) or value.get("job") not in JOBS or value.get("kind") not in KINDS:
        raise ValueError("Choose a job and one of the four kinds.")
    kind = value["kind"]
    route = next((one for one in routes(settings) if one["mark"] == value.get("mark")), None)
    most = purse.micro(value.get("most")) if kind == "paid" else 0
    if kind == "rules":
        route = None
    code = problem(kind, route, most)
    if code and code not in ("remote_off", "offline"):  # those two can change without a new decision
        raise Blocked(code)
    store.execute("INSERT OR REPLACE INTO choices VALUES (?, ?, ?, ?, ?, ?, ?)",
                  (value["job"], kind, route["provider"] if route else "", route["model"] if route else "",
                   route["mark"] if route else "", most, now))
    return choice(store, value["job"])


def current(store, settings: dict, job: str) -> tuple[dict, dict | None, str]:
    """The saved choice, its route as it is now, and what stands in the way."""
    saved = choice(store, job)
    if saved["kind"] == "rules":
        return saved, None, ""
    there = [one for one in routes(settings) if one["provider"] == saved["provider"]]
    route = next((one for one in there if one["mark"] == saved["mark"]), None)
    if route is None:
        return saved, None, "changed" if there else "gone"
    return saved, route, ""


def quote(store, settings: dict, now: float, job: str) -> dict:
    """What a run would cost at most, as of now. permit() takes it back and refuses when it no longer holds."""
    saved, route, code = current(store, settings, job)
    priced = bool(route and route["price"] and not route["local"])
    return {"job": job, "kind": saved["kind"], "mark": saved["mark"], "at": now, "blocked": code,
            "worst": worst(job, route) if priced else 0}


def permit(db, store, settings: dict, now: float, job: str, quoted: dict | None = None, *, enabled=True,
           paused="", key=None, online=True) -> str | None:
    """May this job start now? None for the local rules (no money, nothing sent); the id of a hold for a
    paid one. Raises purse.Refused otherwise. Everything is looked at again here, not taken from the preview."""
    if not enabled:
        raise Blocked("off")
    if paused:
        raise purse.Refused(paused)
    saved, route, code = current(store, settings, job)
    code = code or problem(saved["kind"], route, saved["most"], key, online)
    if code:
        raise Blocked(code)
    if saved["kind"] in ("rules", "local"):
        return None
    if usage.budget_reached(db, settings):
        raise Blocked("limit")
    most = worst(job, route)
    if quoted and (quoted["mark"] != saved["mark"] or quoted["worst"] != most):
        raise purse.Refused("The price or the model changed since you looked. Look again.")
    if quoted and now - quoted["at"] > purse.QUOTE_SECS:
        raise purse.Refused("That price is from a while ago. Look again.")
    return purse.reserve(db, store, now, uuid.uuid4().hex, job, most, saved["most"], route["name"], route["model"])


def matrix(store, settings: dict, now: float) -> list[dict]:
    """For the room: each job, its saved choice and every option with what it would send and cost."""
    jobs = []
    for job, bounds in JOBS.items():
        saved, route, code = current(store, settings, job)
        code = code or problem(saved["kind"], route, saved["most"])
        options = [{"kind": "rules", "title": KINDS["rules"], "mark": "", "model": "No model", "where": "This PC",
                    "sends": "Nothing leaves this PC.", "price_source": "No price: no provider is asked",
                    "worst": 0, "blocked": ""},
                   {"kind": "free", "title": KINDS["free"], "mark": "", "model": "None verified", "where": "Online",
                    "sends": bounds["sends"], "price_source": "Not verified", "worst": None, "blocked": WHY["no_free"]}]
        for one in routes(settings):
            kind = "local" if one["local"] else "paid"
            why = problem(kind, one, 1)
            priced = kind == "paid" and one["price"] is not None
            options.append({
                "kind": kind, "title": KINDS[kind], "mark": one["mark"], "model": f"{one['name']} · {one['model']}",
                "where": "This PC (its address is checked before every run)" if one["local"] else "Online",
                "sends": "Stays on this PC." if one["local"] else bounds["sends"],
                "price_source": "Runs on this PC: no price" if one["local"] else one["price_source"],
                "worst": 0 if one["local"] else worst(job, one) / purse.MICRO if priced else None,
                "blocked": WHY[why] if why else ""})
        jobs.append({"job": job, "title": bounds["title"], "today": bounds["today"],
                     "bounds": f"At most {bounds['max_input']:,} tokens in and {bounds['max_output']:,} out, "
                               f"{bounds['tries']} tries. Text only.",
                     "kind": saved["kind"], "mark": saved["mark"], "most": saved["most"] / purse.MICRO,
                     "chosen": KINDS[saved["kind"]] + (f" · {route['name']} · {route['model']}" if route else ""),
                     "blocked": WHY[code] if code else "", "options": options})
    return jobs


def try_out(store, settings: dict, now: float, job: str) -> dict:
    """A look at the saved choice with an invented example. Nothing is sent to anybody."""
    if job not in JOBS:
        raise ValueError("Unknown Growth job.")
    saved, route, code = current(store, settings, job)
    code = code or problem(saved["kind"], route, saved["most"])
    quoted = quote(store, settings, now, job)
    return {"job": job, "example": EXAMPLE, "sent": False,
            "to": "Nobody: the rules run on this PC." if saved["kind"] == "rules" else f"{route['name']} · {route['model']}" if route else "Nobody",
            "worst": quoted["worst"] / purse.MICRO, "blocked": WHY[code] if code else "",
            "result": "A group like “Slow” with these three sentences would be shown as one idea."}

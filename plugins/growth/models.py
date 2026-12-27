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
from plugins.growth import catalog, purse

REMOTE_ENABLED = False  # no Growth job may send anything off this PC by itself
# The two reviewers are the exception the owner can make: each needs its own choice of model AND something
# the owner allowed to be sent (reviewer.py `allowed`); with either missing they stay on this PC too.
REVIEW_JOBS = ("code_review", "ui_review")
KINDS = {"rules": "Local rules only", "local": "On this computer", "free": "Free online", "paid": "Paid online"}
CLAUDE_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
# The Growth jobs a model could help with, each with its own choice of account and exact model
# (table `choices`). The bounds are part of the job, not of the model. Reading a choice:
# current(store, settings, job) → (saved, route, blocked); route has "provider", "account", "model".
JOBS = {
    "group": {
        "title": "Group recurring problems",
        "today": "Done by plain rules on this PC.",
        "sends": "The names of the problem groups and up to 3 sentences from your talk log for each.",
        "max_input": 6000, "max_output": 800, "tries": 2},
    "code_review": {
        "title": "Review Jarvis's code",
        "today": "Done by plain rules on this PC.",
        "sends": "What a rule found in Jarvis's own code: the names of files and functions, and short "
                 "excerpts only where you allowed them. Never your settings, keys or conversations.",
        "max_input": 12000, "max_output": 1200, "tries": 2},
    "ui_review": {
        "title": "Review Jarvis's screens",
        "today": "Done by plain rules on this PC.",
        "sends": "The controls and labels of a made-up screen, as text. A picture of one only to a model "
                 "that takes pictures, and only with your own yes for pictures. Never your own screen.",
        "max_input": 8000, "max_output": 1200, "tries": 2},
}
EXAMPLES = {
    "group": {"group": "Slow", "sentences": ["What's on my calendar tomorrow?", "Read my last email.", "Is it going to rain?"],
              "result": "A group like “Slow” with these three sentences would be shown as one idea."},
    "code_review": {"group": "A finding in the code",
                    "sentences": ["core/example.py: remove() changes who answers without asking.", "2 functions call it.", "No test covers it."],
                    "result": "At most three suggestions, each tied to this finding, would be shown for you to read."},
    "ui_review": {"group": "A made-up screen",
                  "sentences": ["Settings › Example: a search box, 3 rows, a Save button below the fold.", "Window 800 × 720.", "Text size 200 %."],
                  "result": "At most three suggestions about this screen would be shown, marked as opinions."},
}
EXAMPLE = EXAMPLES["group"]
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
    "nothing_allowed": "You haven't allowed anything to be sent to a reviewer yet. Choose what may be sent, below.",
    "claude": "Claude can't be Growth's reviewer yet. Choose a saved service.",
}


class Blocked(purse.Refused):
    def __init__(self, code: str):
        super().__init__(WHY[code])
        self.code = code


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS choices (job TEXT PRIMARY KEY, kind TEXT, provider TEXT, model TEXT, "
                  "mark TEXT, most INTEGER, decided REAL)")
    purse.create(store)


def has_key(account_id: str) -> bool:
    """Whether a key is saved for the account. The key itself is never returned or shown."""
    if account_id == providers.CLAUDE:
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    return providers.api_key({"id": account_id}) != "no-key"


def is_local(provider: dict) -> bool:
    return urlparse(provider["base_url"]).hostname in providers.THIS_PC


def routes(settings: dict) -> list[dict]:
    """Every provider and exact model Growth could be pointed at, with where it is and what it costs."""
    found = [{"provider": providers.CLAUDE, "account": providers.CLAUDE, "name": "Claude", "model": model, "local": False,
              "price": usage.PRICES[next(family for family in usage.PRICES if model.startswith(family))][:2],
              "price_source": "Jarvis's own price list (core/usage.py), an estimate"} for model in CLAUDE_MODELS]
    for one in settings.get("providers", []):
        price = None if one["price_in"] is None else (one["price_in"], one["price_out"])
        found.append({"provider": one["id"], "account": providers.account_of(one), "name": one["name"],
                      "model": one["model"], "local": is_local(one), "address": one["base_url"],
                      "price": price, "price_source": "The prices you typed in Settings, AI" if price else "Unknown"})
    for route in found:
        route["mark"] = f"{route['provider']}|{route['model']}|{route['local']}"
    return found


def choice(store, job: str) -> dict:
    row = store.execute("SELECT kind, provider, model, mark, most, decided FROM choices WHERE job=?", (job,)).fetchone()
    if not row:
        return {"kind": "rules", "provider": "", "model": "", "mark": "", "most": 0, "decided": None}
    return dict(zip(("kind", "provider", "model", "mark", "most", "decided"), row, strict=True))


def problem(kind: str, route: dict | None, most: int, key=None, online=True, remote=False, free=False, listed=False) -> str:
    """Why this choice can't be used as it is: a key of WHY, or "" when nothing stands in the way.
    remote: the owner allowed something to be sent for this job (the two reviewers only). free: the
    service's own list, fetched within a week, prices this exact model at zero. listed: that list has a
    price for it (the reviewers go by the list; a typed price is an estimate)."""
    if kind == "rules":
        return ""
    if kind == "free" and not free:
        return "no_free"
    if route is None:
        return "gone"
    if route["model"].strip().lower() in ("", "auto"):
        return "auto"
    if kind == "local":
        return "" if route["local"] else "not_local"
    if route["local"] or (kind == "paid" and route["price"] is None and not listed):
        return "no_price"
    if not (key or has_key)(route["account"]):
        return "no_key"
    if kind == "paid" and not most:
        return "no_max"
    if not online:
        return "offline"
    return "" if REMOTE_ENABLED or remote else "remote_off"


def facts(store, job: str, route: dict | None, now: float) -> dict:
    """What problem() needs to know that is not in the choice itself, for one job and route."""
    if job not in REVIEW_JOBS or route is None or "address" not in route:
        return {"remote": False, "free": False, "listed": False}
    from plugins.growth import reviewer  # it imports this module

    listed = catalog.price(store, route["address"], route["model"], now)[0]
    return {"remote": reviewer.any_remote(store), "free": catalog.is_free(store, route["address"], route["model"], now),
            "listed": listed is not None}


def cost(store, job: str, route: dict, now: float, image: bool = False) -> int:
    """The most this job can cost on that route, in millionths. A reviewer goes by the service's own list
    for that exact model; raises purse.Refused when that price is unknown, old or disagrees with the typed one."""
    if job not in REVIEW_JOBS:
        return worst(job, route)
    from plugins.growth import reviewer

    prices, why = catalog.price(store, route.get("address", ""), route["model"], now, route["price"])
    if prices is None:
        raise purse.Refused(why)
    return reviewer.worst(prices, job, image)


def used_for(store) -> dict[str, list[str]]:
    """Which Growth jobs each saved model was chosen for: {provider id: [job titles]}. A model that is
    only saved in Settings is in no list: saving a key never lets Growth use it."""
    found: dict[str, list[str]] = {}
    for job, provider in store.execute("SELECT job, provider FROM choices WHERE kind != 'rules'").fetchall():
        if job in JOBS:
            found.setdefault(provider, []).append(JOBS[job]["title"])
    return found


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
    if kind == "free" and route is None:
        raise Blocked("no_free")
    code = problem(kind, route, most, **facts(store, value["job"], route, now))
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
    priced = bool(route and saved["kind"] == "paid" and not route["local"])
    try:
        most = cost(store, job, route, now) if priced else 0
    except purse.Refused:
        most = 0
    return {"job": job, "kind": saved["kind"], "mark": saved["mark"], "at": now, "blocked": code, "worst": most}


def permit(db, store, settings: dict, now: float, job: str, quoted: dict | None = None, *, enabled=True,
           paused="", key=None, online=True, image=False) -> str | None:
    """May this job start now? None for the local rules (no money, nothing sent); the id of a hold for a
    paid one. Raises purse.Refused otherwise. Everything is looked at again here, not taken from the preview."""
    if not enabled:
        raise Blocked("off")
    if paused:
        raise purse.Refused(paused)
    saved, route, code = current(store, settings, job)
    known = facts(store, job, route, now)
    code = code or problem(saved["kind"], route, saved["most"], key, online, **known)
    if code == "remote_off" and job in REVIEW_JOBS:
        code = "nothing_allowed"
    if code == "no_price" and job in REVIEW_JOBS and not route["local"]:  # say what is wrong with the listed price
        raise purse.Refused(catalog.price(store, route["address"], route["model"], now, route["price"])[1] or WHY[code])
    if code:
        raise Blocked(code)
    if saved["kind"] in ("rules", "local", "free"):  # free was looked up again just now: still zero in the list
        return None
    if usage.budget_reached(db, settings):
        raise Blocked("limit")
    most = cost(store, job, route, now, image)
    if quoted and (quoted["mark"] != saved["mark"] or quoted["worst"] != most):
        raise purse.Refused("The price or the model changed since you looked. Look again.")
    if quoted and now - quoted["at"] > purse.QUOTE_SECS:
        raise purse.Refused("That price is from a while ago. Look again.")
    return purse.reserve(db, store, now, uuid.uuid4().hex, job, most, saved["most"], route["name"], route["model"])


def _ago(then: float | None, now: float) -> str:
    days = int((now - then) // 86400) if then else 0
    return "today" if days < 1 else f"{days} day{'s' if days > 1 else ''} ago"


def same_reviewer(store, now: float):
    """ "Use the same reviewer": the screens' reviewer becomes the code's, by the owner's own click."""
    row = store.execute("SELECT kind, provider, model, mark, most FROM choices WHERE job='code_review'").fetchone()
    if not row:
        store.execute("DELETE FROM choices WHERE job='ui_review'")
    else:
        store.execute("INSERT OR REPLACE INTO choices VALUES ('ui_review', ?, ?, ?, ?, ?, ?)", (*row, now))


def matrix(store, settings: dict, now: float) -> list[dict]:
    """For the room: each job, its saved choice and every option with what it would send and cost."""
    jobs = []
    for job, bounds in JOBS.items():
        saved, route, code = current(store, settings, job)
        code = code or problem(saved["kind"], route, saved["most"], **facts(store, job, route, now))
        if code == "remote_off" and job in REVIEW_JOBS:
            code = "nothing_allowed"
        options = [{"kind": "rules", "title": KINDS["rules"], "mark": "", "model": "No model", "where": "This PC",
                    "sends": "Nothing leaves this PC.", "price_source": "No price: no provider is asked",
                    "worst": 0, "blocked": ""},
                   {"kind": "free", "title": KINDS["free"], "mark": "", "model": "None verified", "where": "Online",
                    "sends": bounds["sends"], "price_source": "Not verified", "worst": None, "blocked": WHY["no_free"]}]
        for one in routes(settings):
            kind = "local" if one["local"] else "paid"
            known = facts(store, job, one, now)
            if known["free"]:
                kind = "free"
            why = problem(kind, one, 1, **known)
            if why == "remote_off" and job in REVIEW_JOBS:
                why = ""  # what may be sent is its own switch, shown beside the choice
            if job in REVIEW_JOBS and one["provider"] == providers.CLAUDE:
                why = "claude"
            priced = kind == "paid" and (one["price"] is not None or known["listed"])
            try:
                most = cost(store, job, one, now) / purse.MICRO if priced else None
                source = "The service's own list, fetched " + _ago(catalog.find(store, one["address"], one["model"])[0], now) \
                    if job in REVIEW_JOBS and priced else one["price_source"]
            except purse.Refused as error:
                most, source = None, str(error)
                why = why or "no_price"
            options.append({
                "can": catalog.can(store, one["address"], one["model"]) if job in REVIEW_JOBS and "address" in one else None,
                "kind": kind, "title": KINDS[kind], "mark": one["mark"], "model": f"{one['name']} · {one['model']}",
                "where": "This PC (its address is checked before every run)" if one["local"] else "Online",
                "sends": "Stays on this PC." if one["local"] else bounds["sends"],
                "price_source": "Runs on this PC: no price" if one["local"] else "The service's list says it costs nothing" if kind == "free" else source,
                "worst": 0 if one["local"] or kind == "free" else most,
                "blocked": WHY[why] if why else ""})
        jobs.append({"job": job, "title": bounds["title"], "today": bounds["today"],
                     "bounds": f"At most {bounds['max_input']:,} tokens in and {bounds['max_output']:,} out, "
                               f"{bounds['tries']} tries. Text only.",
                     "reviewer": job in REVIEW_JOBS,
                     "kind": saved["kind"], "mark": saved["mark"], "most": saved["most"] / purse.MICRO,
                     "chosen": KINDS[saved["kind"]] + (f" · {route['name']} · {route['model']}" if route else ""),
                     "blocked": WHY[code] if code else "", "options": options})
    return jobs


def try_out(store, settings: dict, now: float, job: str) -> dict:
    """A look at the saved choice with an invented example. Nothing is sent to anybody."""
    if job not in JOBS:
        raise ValueError("Unknown Growth job.")
    saved, route, code = current(store, settings, job)
    code = code or problem(saved["kind"], route, saved["most"], **facts(store, job, route, now))
    quoted = quote(store, settings, now, job)
    return {"job": job, "example": EXAMPLES[job], "sent": False,
            "to": "Nobody: the rules run on this PC." if saved["kind"] == "rules" else f"{route['name']} · {route['model']}" if route else "Nobody",
            "worst": quoted["worst"] / purse.MICRO, "blocked": WHY[code] if code else "",
            "result": EXAMPLES[job]["result"]}

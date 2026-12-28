"""One control center for models, runtimes and money: which route a Growth job may use, and why not.

A role (triage, code review...) has an ordered list of routes the owner chose. `decide` walks that
list and says which route may be used and, for every other one, the one reason it was skipped;
`simulate` is the same look for the window, with nothing held. The local rules ("rules") are always
allowed and are the answer when nothing else is.

Nothing here talks to anybody: it decides and explains. The caller builds each route as a plain dict
(from the saved services, the price list and the programs it found) and does the sending itself,
through its own gates: `models.REMOTE_ENABLED` is never read, changed or loosened here, and a result
with "leaves_pc" still has to pass it. Normal chat and voice routing are never read or written.

Money is whole millionths of a dollar, as in purse.py. Token prices are dollars per million tokens
(input, output, cache_read, cache_write, reasoning); image, request, search, plugins and nested are
dollars for one. A price of None is unknown, and unknown is never free.
"""
import hashlib
import json
import math
from decimal import ROUND_CEILING, Decimal

from plugins.growth import catalog, purse

MICRO = purse.MICRO
RULES = "rules"
HANDOFF = "handoff"
ROLES = {
    "triage": {"title": "Triage", "about": "Sorts new findings into groups and says which matter first."},
    "code_review": {"title": "Code review", "about": "Reads what the rules found in Jarvis's code and suggests fixes."},
    "visual_review": {"title": "Visual review", "about": "Looks at made-up screens of Jarvis and says what is hard to use."},
    "research": {"title": "Research", "about": "Reads public documentation to check how something should work."},
    "patch_drafting": {"title": "Patch drafting", "about": "Writes a proposed change for you to read; it never applies one."},
    "evaluation": {"title": "Evaluation", "about": "Judges whether a proposed change did what it was meant to do."},
    "release_summary": {"title": "Release summary", "about": "Writes what changed between two versions in plain words."},
}
# In rising sensitivity. The last one can't be allowed, by anybody.
DATA_CLASSES = {
    "public_docs": "public documentation",
    "synthetic_interface": "made-up screens",
    "sanitized_facts": "facts with names and paths taken out",
    "private_code_excerpt": "excerpts of Jarvis's code",
    "external_document": "documents from outside",
    "screenshot": "screenshots",
    "prohibited": "recordings, vault contents, conversations, credentials and machine identifiers",
}
PROHIBITED = "prohibited"
CLOUD_ALLOWED = ()  # what may leave this PC before the owner allowed anything: nothing
PERIODS = ("run", "day", "month")
PRICE_PARTS = ("input", "output", "cache_read", "cache_write", "reasoning", "image", "request", "search",
               "plugins", "nested")
PER_ONE = ("image", "request", "search", "plugins", "nested")
OVERHEAD = Decimal("1.1")  # another tokenizer can count 10% more tokens than ours
MOST_ROUTES = 10
MOST_MONEY = 999_999 * MICRO
MOST_TOKENS = 10_000_000
DEFAULT_CONTEXT = 9000
QUOTAS = ("attempts_day", "tokens_day", "tokens_in", "tokens_out", "retries", "active_runs")
# Nothing off this PC until the owner enters the two daily numbers.
DEFAULT_QUOTAS = {"attempts_day": 0, "tokens_day": 0, "tokens_in": 8000, "tokens_out": 1000, "retries": 1,
                  "active_runs": 1}
# Examples for testing only: 10 attempts a day off this PC, 50,000 tokens a day, 8,000 in and 1,000 out
# for a simple review, one retry (it counts as an attempt), one run at a time. They are nobody's
# allowance: what a service really gives is in its own answer, never in this file.
EXAMPLE_QUOTAS = {"attempts_day": 10, "tokens_day": 50_000, "tokens_in": 8000, "tokens_out": 1000, "retries": 1,
                  "active_runs": 1}
STARTER = {
    "title": "Starter",
    "about": "Costs nothing: $0 per run, per day and per month.",
    "rules": [
        "The local rules are always allowed.",
        "A model that runs fully on this PC, once you approved it.",
        "An online route with a verified price of zero, only after you switch that on.",
        "Routes are tried in the order you gave. Nothing else is ever used in their place: "
        "not Claude, not GPT, not another service, not a paid tool.",
        "Usage included in a subscription is not free. It has its own switch, off until you turn it on. "
        "Electricity for a model on this PC is not counted.",
    ],
}
ECONOMY = {
    "title": "Economy",
    "about": "Paid routes within limits you typed yourself. It has no numbers of its own.",
    "needs": ("run", "day", "month", "tokens_day", "requests_day", "busy_secs", "retries"),
}
PROFILES = {"starter": STARTER, "economy": ECONOMY}
SWITCHES = ("subscription", "zero_price")
CHANGES = {"account": "account", "endpoint": "address", "model": "model", "price": "price",
           "consent": "permission to send", "binary": "program version"}
MARK_PARTS = ("account", "endpoint", "model", "price", "consent", "binary")
WAS_FREE = "This route was free when you chose it and has a price now."
ALWAYS = "The local checks run on this PC, cost nothing and are always allowed."


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS assignments (role TEXT PRIMARY KEY, body TEXT, changed REAL)")
    store.execute("CREATE TABLE IF NOT EXISTS route_profile (id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT, "
                  "body TEXT, changed REAL)")


def _whole(value, name: str, most: int) -> int:
    if type(value) is not int or not 0 <= value <= most:
        raise ValueError(f"{name} must be a whole number from 0 to {most:,}.")
    return value


def _role(role):
    if role not in ROLES:
        raise ValueError("Choose one of Growth's roles.")


def _dollars(amount: int) -> str:
    return "$" + (f"{amount / MICRO:,.4f}".rstrip("0").rstrip(".") or "0")


def _listed(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


# Marks: what a route was when the owner chose it.

def price_digest(price) -> str:
    """ "free" when every part is zero, "unknown" when a part is missing, else a short digest."""
    parts = _parts(price)
    if parts is None or None in parts.values():
        return "unknown"
    if not any(parts.values()):
        return "free"
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]


def mark_of(route: dict, consent: str = "") -> str:
    """account|endpoint|model|price digest|consent|binary version: saved with the choice, compared
    before every run. `consent` is the caller's own word for what the owner allowed to be sent."""
    values = (route.get("account"), route.get("endpoint"), route.get("model"), price_digest(route.get("price")),
              consent, route.get("binary_version"))
    return "|".join(str(value or "").replace("|", "/") for value in values)


def changed(saved: str, current: str) -> list[str]:
    """Which parts of a mark differ, in the owner's words ("address", "price"...)."""
    before, after = saved.split("|"), current.split("|")
    if len(before) != len(MARK_PARTS) or len(after) != len(MARK_PARTS):
        return ["details"]
    return [CHANGES[part] for part, old, new in zip(MARK_PARTS, before, after, strict=True) if old != new]


def _parts(price) -> dict | None:
    """Every part of a price as a plain amount or None. None when there is no price at all."""
    if not isinstance(price, dict):
        return None
    return {part: None if isinstance(price.get(part), bool) else catalog.amount(price.get(part))
            for part in PRICE_PARTS}


# Assignments: the owner's own list for each role.

def _defaults(role: str) -> dict:
    return {"role": role, "routes": [], "marks": {}, "max_context": DEFAULT_CONTEXT,
            "data_classes": list(CLOUD_ALLOWED), "budget": dict.fromkeys(PERIODS, 0),
            "quotas": dict(DEFAULT_QUOTAS), "paused": [], "changed": None}


def assignment(store, role: str) -> dict:
    """What the owner chose for one role; without a choice, the local rules only and nothing allowed."""
    _role(role)
    row = store.execute("SELECT body, changed FROM assignments WHERE role=?", (role,)).fetchone()
    if not row:
        return _defaults(role)
    return _defaults(role) | json.loads(row[0]) | {"changed": row[1]}


def _save(store, now: float, saved: dict):
    body = {key: value for key, value in saved.items() if key not in ("role", "changed")}
    store.execute("INSERT OR REPLACE INTO assignments VALUES (?, ?, ?)", (saved["role"], json.dumps(body), now))


def assign(store, now: float, role: str, value) -> dict:
    """Save the owner's choice for one role: the routes in their order with each one's mark, the longest
    context, what may leave this PC, the budgets (millionths) and the quotas. What is left out gets its
    default; a route that waits for a second look keeps waiting."""
    _role(role)
    known = ("routes", "marks", "max_context", "data_classes", "budget", "quotas")
    if not isinstance(value, dict) or set(value) - set(known):
        raise ValueError("A role's choice has routes, marks, max_context, data_classes, budget and quotas.")
    new = _defaults(role)
    order = value.get("routes", [])
    if not isinstance(order, list) or len(order) > MOST_ROUTES or len(set(map(str, order))) != len(order) \
            or any(not isinstance(one, str) or not one or one == HANDOFF for one in order):
        raise ValueError(f"Give up to {MOST_ROUTES} different routes, in the order to try them.")
    marks = value.get("marks", {})
    for route_id in order:
        mark = marks.get(route_id) if isinstance(marks, dict) else None
        if route_id != RULES and (not isinstance(mark, str) or len(mark.split("|")) != len(MARK_PARTS)):
            raise ValueError("Every route needs its mark from the moment you chose it.")
    new["routes"] = order
    new["marks"] = {route_id: marks[route_id] for route_id in order if route_id != RULES}
    new["max_context"] = _whole(value.get("max_context", DEFAULT_CONTEXT), "The longest context", MOST_TOKENS)
    classes = value.get("data_classes", list(CLOUD_ALLOWED))
    if not isinstance(classes, list) or any(one not in DATA_CLASSES for one in classes):
        raise ValueError("Choose what may leave this PC from the list.")
    if PROHIBITED in classes:
        raise ValueError("Recordings, vault contents, conversations, credentials and machine identifiers "
                         "can never be allowed to leave this PC.")
    new["data_classes"] = [one for one in DATA_CLASSES if one in classes]
    budget = value.get("budget", {})
    if not isinstance(budget, dict) or set(budget) - set(PERIODS):
        raise ValueError("A budget has an amount per run, per day and per month.")
    for period in PERIODS:
        new["budget"][period] = _whole(budget.get(period, 0), f"The budget per {period}", MOST_MONEY)
    if not new["budget"]["run"] <= new["budget"]["day"] <= new["budget"]["month"]:
        raise ValueError("One run can't be allowed more than a day, or a day more than a month.")
    quotas = value.get("quotas", {})
    if not isinstance(quotas, dict) or set(quotas) - set(QUOTAS):
        raise ValueError("Quotas are attempts and tokens per day, tokens in and out per review, retries "
                         "and runs at once.")
    for name in QUOTAS:
        new["quotas"][name] = _whole(quotas.get(name, DEFAULT_QUOTAS[name]), f"The quota {name}", MOST_TOKENS)
    if new["quotas"]["active_runs"] > 1:
        raise ValueError("Only one run at a time.")
    new["paused"] = [one for one in assignment(store, role)["paused"] if one["route"] in order]
    _save(store, now, new)
    return assignment(store, role)


# Profiles: how much money there is at all.

def profile(store) -> dict:
    """The active profile with its ceilings (millionths). Starter until the owner chose another."""
    row = store.execute("SELECT name, body, changed FROM route_profile WHERE id=1").fetchone()
    name, body, at = (row[0], json.loads(row[1]), row[2]) if row else ("starter", {}, None)
    return {"name": name, "title": PROFILES[name]["title"], "about": PROFILES[name]["about"],
            "limits": body.get("limits", dict.fromkeys(PERIODS, 0)), "quotas": body.get("quotas", {}),
            "subscription": bool(body.get("subscription")), "zero_price": bool(body.get("zero_price")),
            "changed": at}


def set_profile(store, now: float, name: str, limits=None) -> dict:
    """Choose a profile. Starter takes only its two switches ("subscription", "zero_price"). Economy
    takes nothing for granted: dollars per run, day and month, and tokens_day, requests_day, busy_secs
    and retries, each typed by the owner."""
    if name not in PROFILES:
        raise ValueError("Choose Starter or Economy.")
    limits = {} if limits is None else limits
    needs = ECONOMY["needs"] if name == "economy" else ()
    if not isinstance(limits, dict) or set(limits) - set(needs) - set(SWITCHES):
        raise ValueError("Starter has no limits to set: it costs nothing." if name == "starter"
                         else "Economy takes dollar limits per run, day and month, and limits for tokens, "
                              "requests, busy time and retries.")
    missing = [one for one in needs if one not in limits]
    if missing:
        raise ValueError("Economy has no numbers of its own. Enter the most per run, per day and per month "
                         "in dollars, and the tokens, requests, busy seconds and retries a day may take. "
                         f"Missing: {_listed(missing)}.")
    if any(type(limits.get(switch, False)) is not bool for switch in SWITCHES):
        raise ValueError("A switch is on or off.")
    body = {switch: limits.get(switch, False) for switch in SWITCHES}
    if name == "economy":
        try:
            body["limits"] = {period: purse.micro(limits[period]) for period in PERIODS}
        except purse.Refused:
            raise ValueError("Enter each dollar limit as an amount from $0 up.") from None
        if not body["limits"]["run"] <= body["limits"]["day"] <= body["limits"]["month"]:
            raise ValueError("One run can't be allowed more than a day, or a day more than a month.")
        body["quotas"] = {one: _whole(limits[one], f"The limit {one}", MOST_TOKENS)
                          for one in ("tokens_day", "requests_day", "busy_secs", "retries")}
    store.execute("INSERT OR REPLACE INTO route_profile VALUES (1, ?, ?, ?)", (name, json.dumps(body), now))
    return profile(store)


def _limits(saved: dict, active: dict) -> dict:
    """What counts for one run: the smaller of the role's and the profile's numbers. Starter is $0."""
    if active["name"] == "starter":
        cash = dict.fromkeys(PERIODS, 0)
    else:
        cash = {period: min(saved["budget"][period], active["limits"][period]) for period in PERIODS}
    quotas = dict(saved["quotas"])
    for mine, theirs in (("attempts_day", "requests_day"), ("tokens_day", "tokens_day"), ("retries", "retries")):
        if theirs in active["quotas"]:
            quotas[mine] = min(quotas[mine], active["quotas"][theirs])
    return cash | {"free_only": min(cash.values()) == 0, "profile": active["name"], "quotas": quotas,
                   "busy_secs": active["quotas"].get("busy_secs"), "max_context": saved["max_context"]}


# One route.

def where(route: dict) -> tuple[str, str]:
    """("this_pc" | "cloud" | "unknown", why it is unknown). A program on this PC can still ask a model
    somewhere else, and a local address that passes things on is the place it passes them to."""
    if route.get("runner") == RULES:
        return "this_pc", ""
    if route.get("proxy_to_cloud") or route.get("inference") == "cloud":
        return "cloud", ""
    if route.get("inference") != "this_pc":
        return "unknown", "Jarvis can't tell where this route runs its model. Check its address in Models & API keys."
    if route.get("redirects"):
        return "unknown", "This local address sends requests on to another address, so it does not count as this PC."
    if not route.get("loopback_verified"):
        return "unknown", "This address has not been checked to be this PC. Test the connection first."
    return "this_pc", ""


def _packet(packet) -> dict:
    if not isinstance(packet, dict) or not isinstance(packet.get("data_classes"), list) \
            or any(one not in DATA_CLASSES for one in packet["data_classes"]):
        raise ValueError("A packet says which kinds of data it holds.")
    for name in ("tokens_in", "max_out"):
        if _whole(packet.get(name), f"The packet's {name}", MOST_TOKENS) == 0:
            raise ValueError(f"The packet's {name} must be above zero.")
    more = {name: _whole(packet.get(name, 0), f"The packet's {name}", 100) for name in ("images", "tool_turns", "retries")}
    return {"data_classes": packet["data_classes"], "tokens_in": packet["tokens_in"], "max_out": packet["max_out"],
            "hash": packet.get("hash", "")} | more


def estimate(route: dict, packet: dict) -> int:
    """The most this packet can cost on this route, in millionths, rounded up: every tool turn and
    every retry at the full input (plus 10% for another tokenizer) and the full output, each at the
    dearest price that could apply, plus the fees for one request, its pictures, search, plugins and
    calls the service makes for itself. Raises ValueError when any part of the price is unknown."""
    price = _parts(route.get("price"))
    if price is None or None in price.values():
        raise ValueError("That route's price is not fully known.")
    packet = _packet(packet)
    calls = (1 + packet["tool_turns"]) * (1 + packet["retries"])
    tokens_in = (Decimal(packet["tokens_in"]) * OVERHEAD).to_integral_value(ROUND_CEILING)
    dearest_in = max(price["input"], price["cache_read"], price["cache_write"])
    dearest_out = max(price["output"], price["reasoning"])
    fees = price["request"] + price["image"] * packet["images"] + price["search"] + price["plugins"] + price["nested"]
    one = (Decimal(str(dearest_in)) * tokens_in + Decimal(str(dearest_out)) * packet["max_out"]
           + Decimal(str(fees)) * MICRO)
    return int((one * calls).to_integral_value(ROUND_CEILING))


def _no(why: str, **more) -> dict:
    return {"verdict": "no", "why": why, "cost": 0} | more


def _by_hand(why: str) -> dict:
    return {"verdict": HANDOFF, "why": why + " Jarvis only prepares the text for you to send yourself.", "cost": 0}


def _look(now: float, role: str, saved: dict, active: dict, limits: dict, route: dict, packet: dict, facts: dict) -> dict:
    """One route against every rule, in a fixed order: privacy, the owner's choice, program and sign-in,
    price, size, the cap, the exact model, a fresh session, changes since the choice, quotas, budgets.
    The first rule that says no is the answer: {"verdict": "ok" | "no" | "handoff", "why", "cost"}."""
    title = ROLES[role]["title"]
    place, unsure = where(route)
    local = place == "this_pc"

    if facts.get("private"):
        return _no("Private chat is on. Nothing goes to a model until you leave it.")
    if PROHIBITED in packet["data_classes"]:
        return _no("This holds recordings, vault contents, conversations, credentials or machine identifiers. "
                   "Those never go to a model.")
    if unsure:
        return _no(unsure)
    if not local:
        for one in packet["data_classes"]:
            if one not in saved["data_classes"]:
                return _no(f"You have not allowed {DATA_CLASSES[one]} to leave this PC for {title}. "
                           "Allow it for this role, or use a route on this PC.")
            if not (facts.get("consent") or {}).get(one):
                return _no(f"Your yes to sending {DATA_CLASSES[one]} is missing. Give it again to use this route.")

    if route["id"] not in saved["routes"]:
        return _no(f"You have not chosen this route for {title}. Add it to the role's list to use it.")
    waiting = next((one for one in saved["paused"] if one["route"] == route["id"]), None)
    if waiting:
        return _no(f"Paused: {waiting['why']} Look at it and confirm it again.")

    if route.get("runner") == "cli" and not route.get("binary_version"):
        return _no("The program for this route is not installed. Install it, then choose the route again.")
    if route.get("signed_in") is False or route.get("status") == 401:
        return _no("This route refused the sign-in (401). Sign in again, or check its key in Models & API keys."
                   if route.get("status") == 401 else "You are not signed in to this route. Sign in, then try again.")
    if route.get("status") == 402:
        return _no("This account has no credit left (402). Nothing is sent until you add credit or choose another route.")
    if route.get("handoff_only"):
        return _by_hand("This program's terms allow only your own hands at it.")
    if not local and not facts.get("online", True):
        return _no("This PC is offline and this route needs the internet.")

    cost = 0
    subscription = route.get("quota_class") == "subscription"
    if subscription and not active["subscription"]:
        return _no("Usage included in a subscription is switched off in your profile, and it is not counted "
                   "as free. Switch it on to use this route.")
    if not local:
        price = _parts(route.get("price"))
        if not subscription:
            if price is None:
                return _no("This model has no price in the service's list any more. Refresh the list or choose another model.")
            unknown = [part for part in PRICE_PARTS if price[part] is None]
            if unknown:
                named = str(route.get("model", "")).lower().endswith("free")
                return _no(("A model name that ends in \"free\" is no proof. " if named else "")
                           + f"The price list does not say what {_listed(unknown)} cost. Unknown is not free: "
                             "refresh the list or choose another route.")
            charged = [part for part in PRICE_PARTS if price[part] > 0]
            fetched = route.get("price_fetched")
            fresh = fetched is not None and 0 <= now - fetched <= catalog.STALE_SECS
            if limits["free_only"] and charged:
                if saved["marks"].get(route["id"], "").split("|")[3:4] == ["free"]:
                    return _no(WAS_FREE, note=f"{route.get('title') or route['id']}: {WAS_FREE}")
                return _no(f"Your limit is $0 and this route charges for {_listed(charged)}. "
                           "Raise the limit yourself, or choose a route that is free in every part.")
            if limits["free_only"] and not active["zero_price"]:
                return _no("Free online routes are switched off in your profile. Switch them on to use this one.")
            if not fresh and not (limits["free_only"] and route.get("provider_zero_control")):
                return _no("The price list is more than a week old. Refresh it first.")
            cost = estimate(route, packet)
        if limits["free_only"]:
            if route.get("auto_recharge") or (route.get("auto_recharge") is None and route.get("team")):
                return _by_hand("This account can top itself up, or nobody can tell whether it does, "
                                "so a free route could still charge.")
            if route.get("can_spend_invisibly"):
                return _by_hand("This route can spend money that Jarvis would not see.")

    context = min(route.get("context") or 0, limits["max_context"])
    if packet["tokens_in"] + packet["max_out"] > context:
        return _no(f"This needs {packet['tokens_in'] + packet['max_out']:,} tokens and "
                   + (f"the route takes {route.get('context') or 0:,}." if context < limits["max_context"]
                      else f"you allow {limits['max_context']:,} for {title}.") + " Send less, or choose another route.")
    if packet["images"] and not route.get("images"):
        return _no("This has a picture and that model takes none. Choose a model that takes pictures.")

    if cost and facts.get("unknown_charges"):
        return _no(purse.UNRESOLVED)
    if cost > limits["run"]:
        return _no(f"This could cost up to {_dollars(cost)} and one run may cost {_dollars(limits['run'])} at most. "
                   "Send less or raise the limit per run.")

    wanted = str(route.get("requested_model") or "").strip()
    if wanted.lower() in ("", "auto"):
        return _no("Choose an exact model. \"auto\" lets the service pick, also a paid one.")
    if wanted != route.get("model"):
        return _no(f"The service would answer with {route.get('model') or 'another model'}, not the {wanted} you chose. "
                   "Nothing goes to a model you did not choose.")

    if route.get("isolated") is False:
        return _no("This program would go on from an earlier session. Growth needs a fresh one for every run.")

    differs = changed(saved["marks"].get(route["id"], ""), route.get("mark") or mark_of(route))
    if differs:
        return _no(f"The {_listed(differs)} of this route changed since you chose it. Look at it and confirm it again.",
                   reconfirm=True)

    quotas = limits["quotas"]
    if (route.get("retry_after") or 0) > now:
        minutes = math.ceil((route["retry_after"] - now) / 60)
        return _no(f"The service asked to wait. Try again in {minutes} minute{'s' if minutes != 1 else ''}.")
    if route.get("status") == 429 or route.get("quota_left") == 0:
        return _no("The service says this route's quota is used up (429). Try again later or choose another route.")
    if facts.get("active_runs", 0) >= quotas["active_runs"]:
        return _no("Another Growth run is still going. One at a time.")
    if packet["retries"] > quotas["retries"]:
        return _no(f"This job wants {packet['retries']} retries and you allow {quotas['retries']}.")
    if packet["tokens_in"] > quotas["tokens_in"] or packet["max_out"] > quotas["tokens_out"]:
        return _no(f"One review may take {quotas['tokens_in']:,} tokens in and {quotas['tokens_out']:,} out. "
                   "This one is larger: send less or raise the quota.")
    if not local:
        attempts = 1 + packet["retries"]
        if facts.get("attempts_today", 0) + attempts > quotas["attempts_day"]:
            return _no(f"Today's {quotas['attempts_day']} attempts off this PC are used up for {title}. "
                       "More tomorrow, or raise the number.")
        tokens = (packet["tokens_in"] + packet["max_out"]) * attempts * (1 + packet["tool_turns"])
        if facts.get("tokens_today", 0) + tokens > quotas["tokens_day"]:
            return _no(f"This would pass today's {quotas['tokens_day']:,} tokens off this PC for {title}. "
                       "More tomorrow, or raise the number.")
        if limits["busy_secs"] is not None and facts.get("busy_secs", 0) >= limits["busy_secs"]:
            return _no("Today's busy time for Growth is used up. More tomorrow, or raise it in your profile.")

    for period, said in (("run", "This run"), ("day", "Today"), ("month", "This month")):
        left = limits[period] - facts.get(f"spent_{period}", 0)
        if cost > left:
            return _no(f"{said} has {_dollars(max(left, 0))} left and this could cost up to {_dollars(cost)}. "
                       f"Wait, send less, or raise the limit per {period}.")
    return {"verdict": "ok", "why": "", "cost": cost, "leaves_pc": not local}


# The decision.

def decide(store, now: float, role: str, packet: dict, candidates: list[dict], facts: dict) -> dict:
    """Which route this job may use, and for each other one the reason it was skipped.

    The owner's list is walked in its order. The first route that passes every rule is chosen; a
    route that may only be used by the owner's own hands gives "handoff" when no other passes; else
    the local rules, with `fallback_reason` when a model was wanted. "rules" in the list ends the
    walk there. Nothing is written or held here: `reserve_micro` is what the caller must hold
    (purse.reserve) before it sends anything, and `reconfirm` lists the routes to pause (on_change)."""
    _role(role)
    packet = _packet(packet)
    saved, active = assignment(store, role), profile(store)
    limits = _limits(saved, active)
    by_id = {one["id"]: one for one in candidates}
    decisions, notes, reconfirm = [], [], []
    chosen = by_hand = None
    cost, leaves, ended, wanted = 0, False, False, False
    for route_id in saved["routes"]:
        if route_id == RULES:
            ended = True
            continue
        wanted = True
        if route_id not in by_id:
            decisions.append({"route": route_id, "outcome": "skipped",
                              "why": "This route is no longer there. Connect it again or take it off the list."})
            continue
        found = _look(now, role, saved, active, limits, by_id[route_id], packet, facts)
        if found.get("note"):
            notes.append(found["note"])
        if found.get("reconfirm"):
            reconfirm.append(route_id)
        why = found["why"]
        if ended:
            why = "Not tried: the local checks come before it in your order."
        elif found["verdict"] == "ok" and chosen is None:
            chosen, cost, leaves = route_id, found["cost"], found["leaves_pc"]
            decisions.append({"route": route_id, "outcome": "chosen", "why": "It passed every rule and comes first in your order."})
            continue
        elif found["verdict"] == "ok":
            why = "It could be used, but an earlier route in your order comes first."
        elif found["verdict"] == HANDOFF and by_hand is None:
            by_hand = route_id
        decisions.append({"route": route_id, "outcome": "skipped", "why": why})
    for route_id, route in by_id.items():
        if route_id not in saved["routes"] and route_id != RULES:
            decisions.append({"route": route_id, "outcome": "skipped",
                              "why": _look(now, role, saved, active, limits, route, packet, facts)["why"]})
    fallback = ""
    if chosen is None and by_hand is None and wanted:
        fallback = ("Free unavailable: no route you chose can be used at no cost right now, so the local checks were done."
                    if limits["free_only"] else
                    "No route you chose can be used right now, so the local checks were done.")
    answer = chosen or (HANDOFF if by_hand else RULES)
    decisions.append({"route": RULES, "outcome": "chosen" if answer == RULES else "skipped",
                      "why": ALWAYS if answer == RULES else "The local checks still run; they are not the only answer this time."})
    return {"role": role, "chosen": answer, "decisions": decisions, "reserve_micro": cost,
            "limits": limits, "fallback_reason": fallback, "handoff_route": None if chosen else by_hand,
            "digest_notes": notes, "reconfirm": reconfirm, "leaves_pc": leaves, "packet": packet["hash"]}


def simulate(store, now: float, role: str, packet: dict, candidates: list[dict], facts: dict) -> dict:
    """The route simulator for the window: what decide would say, with nothing sent and nothing to hold."""
    found = decide(store, now, role, packet, candidates, facts)
    return found | {"sent": False, "would_reserve_micro": found["reserve_micro"], "reserve_micro": 0}


# When a route changes or goes away.

def _pause(store, now: float, route_id: str, why: str) -> list[str]:
    roles = []
    for role in ROLES:
        saved = assignment(store, role)
        if route_id not in saved["routes"] or route_id == RULES:
            continue
        roles.append(role)
        if not any(one["route"] == route_id for one in saved["paused"]):
            saved["paused"].append({"route": route_id, "why": why, "at": now})
            _save(store, now, saved)
    return roles


def on_change(store, now: float, route_id: str, what: str) -> list[str]:
    """A route's account, endpoint, model, price, consent or binary changed: every role that lists it
    waits until the owner looked again. Returns those roles."""
    if what not in CHANGES:
        raise ValueError("Say what changed: " + _listed(list(CHANGES)) + ".")
    return _pause(store, now, route_id, f"Its {CHANGES[what]} changed.")


def removed(store, now: float, route_id: str) -> list[str]:
    """A route or its account is gone. The roles that listed it wait and are returned; the caller gives
    back what was held and not sent. Nothing takes the route's place, and old receipts stay where they are."""
    return _pause(store, now, route_id, "It was removed or its account was disconnected.")


def reconfirm(store, now: float, role: str, route_id: str, mark: str) -> dict:
    """The owner looked at the route as it is now and said yes: the new mark is kept and the wait ends."""
    saved = assignment(store, role)
    if route_id not in saved["routes"] or route_id == RULES:
        raise ValueError("That route is not in this role's list.")
    if not isinstance(mark, str) or len(mark.split("|")) != len(MARK_PARTS):
        raise ValueError("Every route needs its mark from the moment you chose it.")
    saved["marks"][route_id] = mark
    saved["paused"] = [one for one in saved["paused"] if one["route"] != route_id]
    _save(store, now, saved)
    return assignment(store, role)


def overview(store, now: float, candidates: list[dict], facts: dict) -> dict:
    """For the window: the profile with its ceilings, and each role with its routes in order and what waits."""
    by_id = {one["id"]: one for one in candidates}
    active = profile(store)
    roles = []
    for role, words in ROLES.items():
        saved = assignment(store, role)
        waiting = {one["route"]: one["why"] for one in saved["paused"]}
        listed = []
        for route_id in saved["routes"]:
            route = by_id.get(route_id, {})
            differs = [] if route_id == RULES or not route else \
                changed(saved["marks"].get(route_id, ""), route.get("mark") or mark_of(route))
            listed.append({"id": route_id, "title": "Local rules" if route_id == RULES else route.get("title") or route_id,
                           "where": "this_pc" if route_id == RULES else where(route)[0] if route else "",
                           "missing": route_id != RULES and not route, "paused": waiting.get(route_id, ""),
                           "changed": differs, "mark": saved["marks"].get(route_id, "")})
        limits = _limits(saved, active)
        roles.append({"role": role, "title": words["title"], "about": words["about"],
                      "routes": listed or [{"id": RULES, "title": "Local rules", "where": "this_pc", "missing": False,
                                            "paused": "", "changed": []}],
                      "paused": saved["paused"], "data_classes": saved["data_classes"], "budget": saved["budget"],
                      "quotas": saved["quotas"], "max_context": saved["max_context"],
                      "ceilings": {period: limits[period] for period in PERIODS}, "free_only": limits["free_only"]})
    notes = []
    if facts.get("private"):
        notes.append("Private chat is on. Nothing goes to a model until you leave it.")
    if not facts.get("online", True):
        notes.append("This PC is offline. Only routes on this PC can be used.")
    if facts.get("unknown_charges"):
        notes.append(purse.UNRESOLVED)
    return {"profile": active | {"rules": PROFILES[active["name"]].get("rules", [])}, "roles": roles, "notes": notes,
            "at": now}

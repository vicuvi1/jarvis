"""What the Growth room reads and may ask for beyond the review itself: receipts, versions, connections,
sources, the schedule and the mode. One door (`act`), a fixed list of actions (ui/growth.py), plain values in
and out. Nothing here takes a program, an absolute path of the page's choosing, SQL or shell text: a folder
comes from Windows' own picker, a version by its digest, a run by its id.

A command may carry `operation_id`: the same id a second time gives the first answer back and does nothing.
It may carry `expected_revision` (of the owner's Growth decisions): when that is no longer the current one
the command is refused with the new revision, so a click on an old page changes nothing.

Nothing in this file starts a coding tool or sends anything to a model. Detecting installed tools runs their
version and help commands only, on the owner's click. The watchlist asks GitHub only when the owner switched
it on.
"""
import json
import shutil
import time

from core import build, paths
from plugins.growth import (
    candidates,
    catalog,
    evaluate,
    grants,
    ideas,
    learn,
    ledger,
    models,
    modes,
    planner,
    purse,
    reviewer,
    reviews,
    routes,
    runtimes,
    versions,
    watchlist,
)
from plugins.growth import since as away  # `since` is also a time in several functions here

FOLDER = paths.DATA_DIR / "growth"
DETECT_SECS = 600  # a look at the installed tools is shown this long before it is called old
READS = ("overview", "runs", "receipt", "spend", "export", "connections", "versions", "schedule", "pack_active", "route_preview")
COMMANDS = ("seen", "detect", "agent_check", "assign", "profile", "source_add", "source_revoke", "source_share", "watch_toggle", "watch_add",
            "watch_remove", "watch_check", "mode", "stop", "go_on", "rules", "pause_until_tomorrow", "resume", "pack_try",
            "pack_undo", "pack_running", "settle_attempt", "unfreeze", "adapter_enable", "apply_learning", "undo_learning")
ACTIONS = (*READS, *COMMANDS)
LOCAL = "This PC"


def create(store):
    for module in (ledger, modes, planner, routes, runtimes, versions, watchlist, grants, candidates, evaluate):
        module.create(store)
    away.create(store)
    store.execute("CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, action TEXT, result TEXT, at REAL)")
    store.execute("CREATE TABLE IF NOT EXISTS detected (id INTEGER PRIMARY KEY CHECK(id=1), at REAL, tools TEXT, backend TEXT)")
    store.execute("INSERT OR IGNORE INTO detected VALUES (1, NULL, '[]', '{}')")


def start(store, now: float) -> dict:
    """At every start, before anything else of Growth: a change that was being switched on when Jarvis
    closed ends as exactly the old or the new version, and one that never showed it is healthy is undone."""
    folder = FOLDER / "versions"
    folder.mkdir(parents=True, exist_ok=True)
    back = versions.recover(store, now, folder)
    if back.get("reverted"):
        modes.freeze(store, now, "A change was undone at start because it never showed it was healthy. Auto waits until you have looked.")
    candidates.recover(store, now)
    return back


def detected(store) -> dict:
    at, tools, backend = store.execute("SELECT at, tools, backend FROM detected").fetchone()
    return {"at": at, "tools": json.loads(tools), "backend": json.loads(backend)}


def mode_facts(store) -> dict:
    """What the modes above Observe need, as far as it was looked for. No tool may work unattended yet and no
    start-up check outside Growth exists, so those two are said plainly, never assumed."""
    return {"backend": detected(store)["backend"] or {"verified": False, "why": "Not looked for yet: open Connections and choose Detect."},
            "connector": False, "launcher": False}


# The one small job a coding tool would be given first: read a made-up file and name what is wrong with it.
# Nothing of it is the owner's; it stands in the brief word for word, so the brief needs no folder.
SAMPLE_JOB = """Read-only review. Change nothing, run nothing, open no other file and no web page.

This made-up Python file has one mistake:

    def average(numbers):
        total = 0
        for number in numbers:
            total += number
        return total / len(numbers)

Answer with one JSON object and nothing else:
{"where": "the function", "observed": "what goes wrong, in one sentence", "proposal": "the smallest change, in one sentence"}
"""


def agent_check(store, now: float, name: str) -> dict:
    """Would a read-only review by this coding tool start right now? Every condition, each with its own
    sentence, and the brief the owner can paste into the tool themselves. Asking starts nothing and sends
    nothing: it only reads what Detect found. "would_start" is true only when every condition holds."""
    adapter = runtimes.known(name)
    found = detected(store)
    tool = next((one for one in found["tools"] if one["name"] == name), None)
    fresh = bool(found["at"]) and now - found["at"] <= DETECT_SECS
    if not tool or not fresh:
        installed = (False, "Not looked for in the last ten minutes: choose Detect first.")
    elif tool["state"] == "missing":
        installed = (False, f"{adapter['title']} isn't installed on this PC (no program named {' or '.join(adapter['executables'])} was found).")
    elif tool["state"] == "needs_sign_in":
        installed = (False, f"{adapter['title']} is installed ({tool['version']}) but nobody is signed in to it.")
    elif tool["state"] in ("installed", "policy_blocked"):
        installed = (False, f"{adapter['title']} is installed but can't be used as it is: {' '.join(tool['blockers']) or 'its version is unknown.'}")
    else:
        installed = (True, f"{adapter['title']} {tool['version']} was found. That is all that is known: it was never given a job.")
    backend = found["backend"] if fresh and found["backend"] else {"verified": False, "why": "Not looked for: choose Detect first."}
    go = modes.may_go(store)
    gates = [
        {"gate": "The tool", "ok": installed[0], "why": installed[1]},
        {"gate": "A closed-off place to run it", "ok": backend.get("verified") is True,
         "why": f"Found ({backend.get('kind')})." if backend.get("verified") is True else str(backend.get("why"))},
        {"gate": "A cost Jarvis can hold at $0", "ok": adapter["unattended"] is True,
         "why": "Its cost can be held at $0." if adapter["unattended"] else adapter["why_not"]},
        {"gate": "A confined launcher in this build", "ok": mode_facts(store)["launcher"] is True,
         "why": "This build has no launcher that starts a coding tool confined. It can only write the brief."},
        {"gate": "Your go-ahead", "ok": not go, "why": go or "Growth isn't stopped. A run would still ask you first, every time."},
    ]
    return {"name": name, "title": adapter["title"], "would_start": all(one["ok"] for one in gates), "gates": gates,
            "handoff": runtimes.brief(adapter, "review", "choose one exact model in the tool", SAMPLE_JOB)}


def route_list(store, settings: dict, now: float) -> list[dict]:
    """Every saved model and detected tool as the route simulator wants it. Prices come from the service's
    own list when it was fetched; a part that list doesn't name is unknown, except the parts a plain request
    without tools can't have (search, plug-ins, nested calls), which are zero for a model reached directly."""
    found = []
    for one in models.routes(settings):
        address = one.get("address", "")
        listed, _ = catalog.price(store, address, one["model"], now) if address else (None, "")
        fetched = catalog.find(store, address, one["model"])[0] if address else None
        price = dict.fromkeys(routes.PRICE_PARTS)
        if one["local"]:
            price = dict.fromkeys(routes.PRICE_PARTS, 0)
        elif listed:
            price |= {"input": listed["prompt"], "output": listed["completion"], "reasoning": listed.get("internal_reasoning", 0),
                      "image": listed.get("image", 0), "request": listed.get("request", 0), "cache_read": listed["prompt"],
                      "cache_write": listed["prompt"], "search": 0, "plugins": 0, "nested": 0}
        can = catalog.can(store, address, one["model"]) if address else {}
        made = {"id": one["mark"], "title": f"{one['name']} · {one['model']}", "runner": "api", "runner_location": "this_pc",
                "inference": "this_pc" if one["local"] else "cloud", "account": one["account"], "model": one["model"],
                "requested_model": one["model"], "endpoint": address or "Anthropic", "loopback_verified": one["local"],
                "redirects": False, "proxy_to_cloud": False, "price": price, "price_fetched": fetched,
                "provider_zero_control": False, "auto_recharge": None, "can_spend_invisibly": False, "context": 0,
                "images": can.get("images") in ("advertised", "observed"), "tools": [], "binary_version": "",
                "signed_in": models.has_key(one["account"]) or one["local"], "status": None, "retry_after": None, "handoff_only": False,
                "quota_class": "local" if one["local"] else "free" if listed and not any(listed.get(part) for part in catalog.PRICE_PARTS) else "paid"}
        found.append(made | {"mark": routes.mark_of(made)})
    for tool in detected(store)["tools"]:
        if tool["state"] == "missing":
            continue
        made = {"id": f"cli:{tool['name']}", "title": tool["title"], "runner": "cli", "runner_location": "this_pc", "inference": "unknown",
                "account": tool["name"], "model": "", "requested_model": "", "endpoint": tool["name"], "loopback_verified": False,
                "redirects": False, "proxy_to_cloud": False, "price": dict.fromkeys(routes.PRICE_PARTS), "price_fetched": None,
                "provider_zero_control": False, "auto_recharge": None, "can_spend_invisibly": True, "context": 0, "images": False,
                "tools": [], "binary_version": tool.get("version") or "", "signed_in": None, "status": None, "retry_after": None,
                "handoff_only": True, "quota_class": "subscription"}
        found.append(made | {"mark": routes.mark_of(made)})
    return found


def route_facts(watcher, now: float) -> dict:
    store, db = watcher.ctx.store, watcher.ctx.main_db
    month = ledger.report(store, now, "month")["total"]
    today = ledger.report(store, now, "today")["total"]
    return {"online": True, "private": watcher.ctx.is_private(), "spent_run": 0,
            "spent_day": today["cash_microusd"] + today["held_microusd"] + today["unresolved_microusd"],
            "spent_month": month["cash_microusd"] + month["held_microusd"] + month["unresolved_microusd"],
            "attempts_today": today["attempts"], "tokens_today": today["tokens"], "active_runs": int(reviews.state(store)["stage"] != "idle"),
            "unknown_charges": bool(purse.balance(db, store, now)["unknown"]), "consent": reviewer.allowed(store)}


def overview(watcher, now: float) -> dict:
    """The room's first screen in one answer: the mode, what happens next and why not now, what the last
    review could and could not look at, what is new since the owner last looked, and the month's bottom line."""
    store = watcher.ctx.store
    at = reviews.state(store)
    last = reviews.last_run(store)
    news = ledger.since_seen(store)
    since_when = min((one["utc"] for one in news["items"]), default=now - 86400)
    month = ledger.report(store, now, "month")
    held = watcher.not_now()
    return {
        "lane": modes.current(store, watcher.enabled(), bool(at["auto"])), "modes": modes.picker(store, watcher.enabled(), bool(at["auto"]), mode_facts(store)),
        "stopped": bool(modes.state(store)["stopped"]), "frozen": modes.state(store)["frozen"], "policy_revision": modes.state(store)["revision"],
        "next_due": at["retry"] or at["due"], "blocks": [held[1]] if held and held[1] else [],
        "paused_until": planner.rules(store) and store.execute("SELECT paused_until FROM planner").fetchone()[0],
        "coverage": {"words": reviews.coverage_words(last), "sources": last["coverage"] if last else [],
                     "whole": bool(last and last["complete"] and last["outcome"] == "done")},
        "last": last and {"ended": last["ended"], "outcome": last["outcome"], "run_id": last["run_id"], "build": last["build"]},
        "since_seen": news, "morning": modes.morning(store, since_when, now),
        "since": away.since_left(store, now, lambda key: ideas.is_hidden(store, key, now)),
        "totals": month["total"] | {"legacy": ledger.legacy(watcher.ctx.main_db, month["since"], month["until"])},
        "paid_frozen": purse.frozen(store), "unsettled": purse.open_holds(store),
        "pulse": learn.pulse_metrics(watcher.ctx.main_db, now=now),
        "proposals": learn.propose_rules(watcher.ctx.main_db, watcher.settings()),
        "learned": learn.learned_rules(watcher.settings())}


def connections(watcher, now: float) -> dict:
    store, settings = watcher.ctx.store, watcher.settings()
    found = detected(store)
    listed = route_list(store, settings, now)
    return {
        "accounts": [{"id": one["id"], "title": one["title"], "inference": one["inference"], "runner": one["runner"],
                      "signed_in": one["signed_in"], "price_class": one["quota_class"], "price_fetched": one["price_fetched"],
                      "handoff_only": one["handoff_only"]} for one in listed],
        "tools": found["tools"], "detected_at": found["at"], "detect_old": bool(found["at"] and now - found["at"] > DETECT_SECS),
        "backend": found["backend"],
        "assignments": routes.overview(store, now, listed, route_facts(watcher, now)),
        "sources": grants.listing(store, now),
        "watchlist": {"on": watchlist.enabled(store), "entries": watchlist.listing(store, now)},
        "allowed": reviewer.allowed(store), "budget": purse.balance(watcher.ctx.main_db, store, now)}


def versions_page(watcher, now: float) -> dict:
    store, folder, running = watcher.ctx.store, FOLDER / "versions", build.build_id()
    active = versions.active(folder, running)
    return {
        "running": running, "pinned": versions.pinned(store, running), "records": versions.records(store)[:40],
        "active": active, "undo": versions.rollback_preview(store, folder),
        "tokens": {name: {"low": low, "high": high, "default": default, "now": default} for name, (low, high, default) in versions.TOKENS.items()}
        | ({} if not active else {name.removeprefix("--"): {"low": versions.TOKENS[name.removeprefix("--")][0],
                                                              "high": versions.TOKENS[name.removeprefix("--")][1],
                                                              "default": versions.TOKENS[name.removeprefix("--")][2],
                                                              "now": int(value.removesuffix("px"))} for name, value in active["css"].items()}),
        "candidates": candidates.listing(store)[:20], "evaluations": evaluate.records(store)[:20]}


def schedule(watcher, now: float) -> dict:
    """The test-run scheduler: what would start in the next 24 hours if the PC stayed as it is now, and the
    review queue's own next times. Nothing is written or started by asking."""
    store = watcher.ctx.store
    facts = watcher.pc_facts(now)
    at = reviews.state(store)
    day = [one for one in planner.simulate(store, now, facts) if one["type"] in (*DISPATCHED, "idle")]
    coming = next((one for one in day if one["type"] != "idle"), None)
    return {"rules": planner.rules(store), "limits": planner.LIMITS,  # only what the minute timer really starts is shown
            "next": coming or {"at": None, "type": "", "why": day[-1]["why"]}, "day": day,
            "held": [one for one in planner.held(store, now, facts) if one["type"] in DISPATCHED],
            "review": {"auto": bool(at["auto"]), "due": at["due"], "retry": at["retry"], "waiting": at["waiting"], "why": at["why"]},
            "active_ms_today": planner.active_today(store, now), "jobs": planner.listing(store, 12)}


def try_pack(watcher, now: float, value: dict) -> dict:
    """The owner tries one spacing value from this PC: staged, approved by this click for exactly that
    digest, switched on, and waiting for the page to say it shows it. Their own click is the approval."""
    store, folder, running = watcher.ctx.store, FOLDER / "versions", build.build_id()
    if not isinstance(value, dict) or value.get("token") not in versions.TOKENS or type(value.get("px")) not in (int, float):
        raise ValueError("Choose one spacing value.")
    active = versions.active(folder, running)
    tokens = {name.removeprefix("--"): int(px.removesuffix("px")) for name, px in (active["css"].items() if active else ())}
    tokens[value["token"]] = value["px"]
    pack = versions.validate({"schema": versions.SCHEMA, "parent": running, "tokens": tokens, "strings": {}})
    digest = versions.digest(pack)
    busy = [watcher.busy(True)] if watcher.busy(True) else []
    free = shutil.disk_usage(folder).free
    versions.approve(store, now, digest, digest, running, "owner-preview", str(modes.state(store)["revision"]), "desktop")
    wrong = versions.preflight(store, now, folder, pack, running, running, busy, free, approved=True)
    if wrong:
        raise ValueError(" ".join(wrong))
    if not versions.lock(folder, "growth", now):
        raise ValueError("Another change or an update is in progress. Try again in a moment.")
    try:
        versions.stage(store, now, folder, pack, {"summary": "; ".join(versions.changes(pack)), "reason": "You tried a spacing value.",
                                                    "decisions": [{"who": "owner", "what": "approved this exact pack", "at": now}]})
        made = versions.activate(store, now, folder, digest)
    finally:
        versions.unlock(folder, "growth")
    return {"pack": versions.active(folder, running), "pending": made}


def act(watcher, action: str, value, now: float) -> dict:
    """One action of the room. The caller holds the watcher's lock and has checked private chat."""
    store, db = watcher.ctx.store, watcher.ctx.main_db
    value = value if isinstance(value, dict) else {} if value is None else {"value": value}
    operation, expected = value.pop("operation_id", None), value.pop("expected_revision", None)
    if action in COMMANDS and operation:
        again = store.execute("SELECT result FROM operations WHERE id=?", (str(operation),)).fetchone()
        if again:
            return json.loads(again[0]) | {"repeat": True}
    if action in COMMANDS and expected is not None and expected != modes.state(store)["revision"]:
        return {"conflict": True, "policy_revision": modes.state(store)["revision"], "error": "Growth's settings changed. Look again."}
    result = _do(watcher, action, value, now, store, db)
    if action in COMMANDS and operation:
        store.execute("INSERT OR IGNORE INTO operations VALUES (?,?,?,?)", (str(operation)[:64], action, json.dumps(result, default=str), now))
        store.execute("DELETE FROM operations WHERE at < ?", (now - 7 * 86400,))
    return result


def _do(watcher, action, value, now, store, db) -> dict:
    settings, folder = watcher.settings(), FOLDER / "versions"
    if action == "overview":
        return overview(watcher, now)
    if action == "runs":
        since, until = ledger.period(now, value.get("range") or "all")
        return ledger.runs_page(store, str(value.get("cursor") or ""), since, until, value.get("filters"), 20)
    if action == "receipt":
        found = ledger.receipt(store, str(value.get("run_id")), int(value.get("after_seq") or 0))
        if not found:
            raise ValueError("That run is no longer kept.")
        return found
    if action == "spend":
        made = ledger.report(store, now, value.get("range") or "month", value.get("by") or "model")
        return made | {"legacy": ledger.legacy(db, made["since"], made["until"]), "budget": purse.balance(db, store, now)}
    if action == "export":
        since, until = ledger.period(now, value.get("range") or "all")
        return {"csv": ledger.export_csv(store, since, until), "name": f"growth-{value.get('range') or 'all'}.csv"}
    if action == "seen":  # the owner's own word moves the cursors; looking never does
        if value.get("upto") is not None:
            ledger.acknowledge(store, value.get("upto"))
        if value.get("events") is not None:
            away.acknowledge(store, now, value.get("events"))
        return overview(watcher, now)
    if action == "detect":  # version and help commands only; no prompt is sent anywhere
        tools = runtimes.connections(store, shutil.which, runtimes.run_quiet)
        store.execute("UPDATE detected SET at=?, tools=?, backend=?", (now, json.dumps(tools), json.dumps(candidates.backend())))
    if action == "agent_check":
        return connections(watcher, now) | {"agent": agent_check(store, now, str(value.get("name")))}
    if action == "adapter_enable":
        runtimes.enable(store, str(value.get("name")), now)
    if action == "assign":
        routes.assign(store, now, value.get("role"), value.get("value") or {})
    if action == "profile":
        routes.set_profile(store, now, value.get("name"), value.get("limits"))
    if action == "source_add":
        if not value.get("path"):
            return connections(watcher, now)  # nothing was picked
        grants.add(store, now, value["path"], alias=str(value.get("alias") or ""))
    if action == "source_revoke":
        grants.revoke(store, str(value.get("id")), now)
    if action == "source_share":
        grants.set_share(store, str(value.get("id")), value.get("on"), now)
    if action == "watch_toggle":
        watchlist.set_enabled(store, value.get("on"), now)
    if action == "watch_add":
        watchlist.add(store, now, str(value.get("repo") or ""), str(value.get("feature") or ""))
    if action == "watch_remove":
        watchlist.remove(store, value.get("id"))
    if action == "watch_check":
        if not watchlist.enabled(store):
            raise ValueError("The watchlist is off.")
        watchlist.check(store, value.get("id"), now)
    if action in ("detect", "adapter_enable", "assign", "profile", "source_add", "source_revoke", "source_share", "watch_toggle",
                  "watch_add", "watch_remove", "watch_check", "connections"):
        return connections(watcher, now)
    if action == "route_preview":
        if value.get("role") not in routes.ROLES:
            raise ValueError("Choose a role.")
        packet = {"data_classes": ["sanitized_facts"], "tokens_in": 8000, "max_out": 1000, "images": 0, "tool_turns": 0, "retries": 1,
                  "hash": "preview"}
        return routes.simulate(store, now, value["role"], packet, route_list(store, settings, now), route_facts(watcher, now))
    if action == "mode":
        name = value.get("name")
        modes.set_mode(store, now, name, mode_facts(store), bool(value.get("confirmed")))
        watcher.apply_mode(name, now)
    if action == "stop":
        modes.stop(store, now)
        planner.stop(store, now)
        watcher.review_action("review_stop", None, now)
    if action == "go_on":
        modes.go_on(store, now)
        planner.resume(store)
    if action == "unfreeze":
        modes.unfreeze(store, now)
        purse.unfreeze(store)
    if action == "settle_attempt":
        cash = purse.micro(value.get("dollars"))
        if not purse.resolve(db, store, now, value.get("id"), value.get("dollars")):
            raise ValueError("That request is already settled.")
        ledger.reconcile(store, now, str(value.get("id")), cash)
    if action in ("mode", "stop", "go_on", "unfreeze", "settle_attempt"):
        return overview(watcher, now)
    if action == "rules":
        planner.set_rules(store, value.get("values") or {})
    if action == "pause_until_tomorrow":
        planner.pause(store, now, planner.tomorrow(now))
    if action == "resume":
        planner.resume(store)
    if action in ("rules", "pause_until_tomorrow", "resume", "schedule"):
        return schedule(watcher, now)
    if action == "pack_active":
        return {"pack": versions.active(folder, build.build_id())}
    if action == "pack_running":  # the page says it shows this exact pack and still works
        ok = versions.running(store, now, folder, str(value.get("digest")), {name: value.get(name) is True for name in ("rendered", "health", "recovery")})
        if ok:
            modes.rollback_shown(store, now) if value.get("after_undo") else None
        return {"verified": ok}
    if action == "pack_try":
        return try_pack(watcher, now, value) | {"versions": versions_page(watcher, now)}
    if action == "apply_learning":
        res = learn.apply_rule(settings, value.get("rule") or value, now=now)
        return res | {"overview": overview(watcher, now)}
    if action == "undo_learning":
        res = learn.undo_rule(settings, str(value.get("id") or ""))
        return res | {"overview": overview(watcher, now)}
    if action == "pack_undo":
        versions.rollback(store, now, folder, "You chose Undo.")
        modes.rollback_shown(store, now)
    return versions_page(watcher, now)


DISPATCHED = ("watchlist", "changed_files")  # the planner's job types that tick() really starts


def tick(watcher, now: float) -> list[str]:
    """Once a minute, after the review queue: the watchlist when the owner switched it on, and a review of
    what changed in the source Jarvis runs from. Returns what it did, in words, for the log."""
    store, did = watcher.ctx.store, []
    if modes.may_go(store) or watcher.not_now():
        return did
    facts = watcher.pc_facts(now)
    for job in planner.due(store, now, facts):
        if job["type"] not in DISPATCHED:
            continue  # the other kinds are the review queue's own (first, weekly, a new build, one area a day)
        made = planner.enqueue(store, now, job)
        if made["reused"]:
            continue
        claimed = planner.claim(store, watcher.owner, now, only=[job["type"]])
        if not claimed:
            continue
        began = time.monotonic()
        if job["type"] == "watchlist":
            checked = [watchlist.check(store, entry, now) for entry in watchlist.due(store, now)] if watchlist.enabled(store) else []
            outcome, result = ("done" if any(one["changed"] for one in checked) else "no_change"), {"checked": len(checked)}
        else:
            reviews.change(store, nudge=1)
            outcome, result = "done", {"asked": "a review of what changed"}
        planner.finish(store, claimed["job"]["id"], claimed["fence"], now, outcome, round((time.monotonic() - began) * 1000), result)
        did.append(job["type"])
    return did

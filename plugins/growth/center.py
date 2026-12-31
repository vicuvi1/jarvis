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
import base64
import json
import re
import shutil
import time

from core import build, growth_start, latency, paths
from core.settings import Settings
from plugins.growth import (
    candidates,
    catalog,
    coordinator,
    evaluate,
    grants,
    ideas,
    learn,
    ledger,
    matrix,
    models,
    modes,
    planner,
    prepare,
    promotion,
    purse,
    reviewer,
    reviews,
    routes,
    runner,
    runtimes,
    screens,
    source_watch,
    versions,
    voice_health,
    watchlist,
)

FOLDER = paths.DATA_DIR / "growth"
DETECT_SECS = 600  # a look at the installed tools is shown this long before it is called old
READS = ("voice_status", "overview", "runs", "receipt", "spend", "export", "connections", "versions", "schedule", "pack_active", "route_preview", "candidate", "evidence")
COMMANDS = ("seen", "detect", "assign", "profile", "source_add", "source_revoke", "source_share", "watch_toggle", "watch_add",
            "watch_remove", "watch_check", "mode", "stop", "go_on", "rules", "pause_until_tomorrow", "resume", "pack_try",
            "pack_undo", "pack_running", "settle_attempt", "unfreeze", "adapter_enable", "candidate_export", "candidate_decline",
            "workshop_image", "apply_learning", "undo_learning", "refuse_learning")
ACTIONS = (*READS, *COMMANDS)
LOCAL = "This PC"
PICTURE, RUN = re.compile(r"journey-\d{2}\.png"), re.compile(r"g[0-9a-f]{12}")
UNDONE_AT_START = "A change was undone at start because it never showed it was healthy. Auto waits until you have looked."


def create(store):
    for module in (ledger, modes, planner, routes, runtimes, versions, watchlist, grants, candidates, evaluate, matrix, coordinator):
        module.create(store)
    store.execute("CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, action TEXT, result TEXT, at REAL)")
    store.execute("CREATE TABLE IF NOT EXISTS detected (id INTEGER PRIMARY KEY CHECK(id=1), at REAL, tools TEXT, backend TEXT)")
    store.execute("INSERT OR IGNORE INTO detected VALUES (1, NULL, '[]', '{}')")


def start(store, now: float) -> dict:
    """At every start, before anything else of Growth: a change that was being switched on when Jarvis
    closed ends as exactly the old or the new version, and one that never showed it is healthy is undone."""
    folder = FOLDER / "versions"
    folder.mkdir(parents=True, exist_ok=True)
    checked = growth_start.result()  # the real app looked at the files before any plugin was loaded
    back = checked if checked is not None else versions.recover(store, now, folder)
    left = versions.adopt(store, now, folder)
    if back.get("reverted") or back.get("disable_auto") or left:
        modes.freeze(store, now, UNDONE_AT_START)
        ledger.notice(store, now, "reverted", UNDONE_AT_START)
    candidates.recover(store, now)
    return back


def detected(store) -> dict:
    at, tools, backend = store.execute("SELECT at, tools, backend FROM detected").fetchone()
    return {"at": at, "tools": json.loads(tools), "backend": json.loads(backend)}


def mode_facts(watcher, now: float) -> dict:
    """What the modes above Observe need, as it is now (coordinator.facts): nothing is assumed."""
    return coordinator.facts(watcher, now)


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


def voice_status(watcher, now):
    db = watcher.ctx.main_db
    if not watcher.enabled():
        return {"voice_routes": [], "pulse": None, "voice_health": None, "voice_trial": None}
    return {"voice_routes": latency.why_slow(db, spoken_only=True),
            "voice_health": voice_health.diagnose(voice_health.recent(db, now)),
            "voice_trial": Settings(db).get(voice_health.TRIAL), "pulse": learn.pulse_metrics(db, now=now)}


def refused(store, now: float):
    """What the owner doesn't want to be offered again, as learn.propose_rules asks for it."""
    return lambda key: ideas.is_hidden(store, key, now)


def carried_out(store) -> tuple:
    """The planner's kinds of work that this app really does now. The room promises no others."""
    return tuple(kind for kind in RUNS if kind != "watchlist" or watchlist.enabled(store))


def next_job(watcher, now: float) -> dict:
    """What really starts next: the review queue's own or a job of the minute timer, whichever comes first."""
    store = watcher.ctx.store
    job = planner.next_due(store, now, watcher.pc_facts(now), carried_out(store))
    review = reviews.coming(reviews.state(store), now)
    if planner.paused(store, now) or modes.may_go(store):
        return job | {"at": None, "type": ""}
    return review if review and (job["at"] is None or review["at"] <= job["at"]) else job


def overview(watcher, now: float) -> dict:
    """The room's first screen in one answer: the mode, what happens next and why not now, what the last
    review could and could not look at, what is new since the owner last looked, and the month's bottom line."""
    store = watcher.ctx.store
    at = reviews.state(store)
    last = reviews.last_run(store)
    settings = Settings(watcher.ctx.main_db)
    news = ledger.since_seen(store)
    since = ledger.report_start(store, now - 86400)
    month = ledger.report(store, now, "month")
    held = watcher.not_now()
    return {
        "lane": modes.current(store, watcher.enabled(), bool(at["auto"])), "modes": modes.picker(store, watcher.enabled(), bool(at["auto"]), mode_facts(watcher, now)),
        "stopped": bool(modes.state(store)["stopped"]), "frozen": modes.state(store)["frozen"], "policy_revision": modes.state(store)["revision"],
        "next_due": at["retry"] or at["due"], "blocks": [held[1]] if held and held[1] else [],
        "paused_until": planner.rules(store) and store.execute("SELECT paused_until FROM planner").fetchone()[0],
        "coverage": {"words": reviews.coverage_words(last), "sources": last["coverage"] if last else [],
                     "whole": bool(last and last["complete"] and last["outcome"] == "done")},
        "last": last and {"ended": last["ended"], "outcome": last["outcome"], "run_id": last["run_id"], "build": last["build"]},
        "since_seen": news, "morning": modes.morning(store, since, now),
        "matrix": {"words": matrix.words(store, now), "rows": matrix.table(store, now), "noisy": matrix.rules_table(store)[:5]},
        "tested": screens.tested(last["checked"] if last else []), "heartbeat": watcher.heartbeat, "source": source_watch.shown(store), "next_job": next_job(watcher, now),
        "totals": month["total"] | {"legacy": ledger.legacy(watcher.ctx.main_db, month["since"], month["until"])},
        "paid_frozen": purse.frozen(store), "unsettled": purse.open_holds(store),
        **voice_status(watcher, now),
        "proposals": learn.propose_rules(watcher.ctx.main_db, settings, now, refused(store, now)) if watcher.enabled() else [],
        "learned": learn.learned_rules(settings)}


def connections(watcher, now: float) -> dict:
    store, settings = watcher.ctx.store, watcher.settings()
    found = detected(store)
    listed = route_list(store, settings, now)
    return {
        "accounts": [{"id": one["id"], "title": one["title"], "inference": one["inference"], "runner": one["runner"],
                      "signed_in": one["signed_in"], "price_class": one["quota_class"], "price_fetched": one["price_fetched"],
                      "handoff_only": one["handoff_only"], "mark": one["mark"]} for one in listed],
        "tools": found["tools"], "detected_at": found["at"], "detect_old": bool(found["at"] and now - found["at"] > DETECT_SECS),
        "backend": coordinator.place(watcher), "workshop_image": coordinator.image(watcher),
        "worker": coordinator.worker_words(watcher),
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
        "candidates": candidates.listing(store)[:20], "evaluations": evaluate.records(store)[:20],
        "prepared": prepare.listing(store)[:20], "prepare_why": coordinator.may_prepare(watcher, now)}


def schedule(watcher, now: float) -> dict:
    """The test-run scheduler: what would start in the next 24 hours if the PC stayed as it is now, and the
    review queue's own next times. Nothing is written or started by asking."""
    store = watcher.ctx.store
    facts = watcher.pc_facts(now)
    at = reviews.state(store)
    return {"rules": planner.rules(store), "limits": planner.LIMITS, "next": next_job(watcher, now),
            "day": planner.simulate(store, now, facts, only=carried_out(store)),
            "held": planner.held(store, now, facts, carried_out(store)),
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
    versions.approve(store, now, digest, digest, running, digest, str(modes.state(store)["revision"]), versions.OWNER)
    story = {"summary": "; ".join(versions.changes(pack)), "reason": "You tried a spacing value.",
             "decisions": [{"who": "owner", "what": "approved this exact pack", "at": now}]}
    try:
        made = promotion.promote(store, now, folder, pack, "owner", promotion_facts(watcher, now), story)
    except promotion.Refused as refused:
        raise ValueError(" ".join(refused.reasons)) from refused
    return {"pack": versions.active(folder, running), "pending": made["pending"]}


def promotion_facts(watcher, now: float) -> dict:
    """What the promotion controller is told about this moment. It checks the rest itself."""
    folder = FOLDER / "versions"
    folder.mkdir(parents=True, exist_ok=True)
    busy = watcher.busy(True)
    return {"running_build": build.build_id(), "busy": [busy] if busy else [], "free_bytes": shutil.disk_usage(folder).free,
            "revision": modes.state(watcher.ctx.store)["revision"]}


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
    if action == "voice_status":
        return voice_status(watcher, now)
    folder = FOLDER / "versions"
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
    if action == "seen":
        ledger.acknowledge(store, value.get("upto"))
        return overview(watcher, now)
    if action == "detect":  # version and help commands only; no prompt is sent anywhere
        tools = runtimes.connections(store, shutil.which, runtimes.run_quiet)
        store.execute("UPDATE detected SET at=?, tools=?, backend=?", (now, json.dumps(tools), json.dumps(candidates.backend())))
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
        return routes.simulate(store, now, value["role"], packet, route_list(store, watcher.settings(), now), route_facts(watcher, now))
    if action == "mode":
        name = value.get("name")
        modes.set_mode(store, now, name, mode_facts(watcher, now), bool(value.get("confirmed")))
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
    if action == "candidate":
        run = store.execute("SELECT run FROM prepared WHERE candidate=?", (str(value.get("id")),)).fetchone()
        return prepare.card(store, str(value.get("id")), FOLDER / "work") | {"run_id": run[0] if run else ""}
    if action == "evidence":  # one picture of a walk, by the run, the side and the picture's own name
        run, side, name = str(value.get("run_id")), str(value.get("side")), str(value.get("name"))
        if not PICTURE.fullmatch(name) or side not in ("base", "candidate") or not RUN.fullmatch(run):
            raise ValueError("That picture is not kept.")
        try:
            raw = (FOLDER / "evidence" / run / side / name).read_bytes()
        except OSError as error:
            raise ValueError("That picture is not kept.") from error
        return {"image": "data:image/png;base64," + base64.b64encode(raw).decode()}
    if action in ("candidate_export", "candidate_decline"):
        made = coordinator.decide(watcher, now, str(value.get("id")), action.removeprefix("candidate_"))
        return versions_page(watcher, now) | {"decided": made}
    if action == "workshop_image":  # the exact Docker image for Python candidates; Jarvis never downloads one
        chosen = str(value.get("image") or "").strip()
        if chosen and not runner.PINNED.match(chosen):
            raise ValueError("Give the exact image: name@sha256: and its 64 characters.")
        store.execute("UPDATE workshop SET image=?", (chosen,))
        return connections(watcher, now)
    if action == "pack_active":
        return {"pack": versions.active(folder, build.build_id())}
    if action == "pack_running":  # the page says it shows this exact pack and still works
        ok = versions.running(store, now, folder, str(value.get("digest")), {name: value.get(name) is True for name in ("rendered", "health", "recovery")})
        if ok:
            modes.rollback_shown(store, now) if value.get("after_undo") else None
        return {"verified": ok}
    if action == "pack_try":
        return try_pack(watcher, now, value) | {"versions": versions_page(watcher, now)}
    if action == "refuse_learning":  # "Never suggest": the names or the setting, whatever they are offered with later
        prefs = Settings(db)
        rule = next((one for one in learn.propose_rules(db, prefs, now, refused(store, now)) if one["id"] == value.get("id")), None)
        if not rule:
            raise ValueError("This suggestion changed. Refresh Growth and review it again.")
        store.executemany("INSERT OR REPLACE INTO ideas VALUES (?, NULL)", [(key,) for key in learn.refusals(rule)])
        return {"refused": rule["id"]}
    if action in ("apply_learning", "undo_learning"):
        prefs = Settings(db)
        applying = action == "apply_learning"
        if applying and watcher.halted():
            raise ValueError("Resume Growth before applying a new rule.")
        requested = value.get("rule") if applying else value
        choices = learn.propose_rules(db, prefs, now, refused(store, now)) if applying else learn.learned_rules(prefs)
        rule = next((item for item in choices if isinstance(requested, dict) and item["id"] == requested.get("id")), None)
        if not rule or (applying and rule != requested):
            raise ValueError("This suggestion changed. Refresh Growth and review it again.")
        key = voice_health.KEYS.get(rule["id"], "custom_words")
        before = prefs.get(key)
        if applying:
            learn.apply_rule(prefs, rule, now=now)
        else:
            learn.undo_rule(prefs, rule["id"])
        if key != "custom_words":
            current = prefs.get(voice_health.TRIAL) or {}
            if applying:
                prefs.set(voice_health.TRIAL, voice_health.baseline(voice_health.recent(db, now), now, rule["id"]))
            elif current.get("rule", voice_health.SPEED) == rule["id"]:
                prefs.set(voice_health.TRIAL, None)
        return {"applied": applying, "undone": not applying, "changed": key if before != prefs.get(key) else ""}
    if action == "pack_undo":
        versions.rollback(store, now, folder, "You chose Undo.")
        modes.rollback_shown(store, now)
    return versions_page(watcher, now)


RUNS = ("watchlist", "changed_files", "candidate")  # the job kinds the minute timer carries out itself


def plan(watcher, now: float) -> list[dict]:
    """With the watcher's lock: jobs whose time ran out go back to the queue, what is due is queued, and one
    waiting job is taken. A job that was queued before a crash, or whose lease ran out, is taken like any
    other: it needs no new reason to exist. Returns what was claimed, with the decisions it was planned under."""
    store = watcher.ctx.store
    if modes.may_go(store) or watcher.not_now():
        return []
    facts = watcher.pc_facts(now)
    planner.expire(store, now)
    for job in planner.due(store, now, facts):
        # the other kinds are the review queue's own (first, weekly, a new build, one area a day)
        if job["type"] == "changed_files" or (job["type"] == "watchlist" and watchlist.enabled(store)):
            planner.enqueue(store, now, job)
    if not coordinator.may_prepare(watcher, now) and not planner.blocked(store, now, facts, "candidate"):
        finding = coordinator.next_finding(watcher, now)
        if finding:  # one finding is one job, whatever else changes: its fingerprint is the job's period
            planner.enqueue(store, now, {"type": "candidate", "target": finding["fingerprint"], "period": finding["fingerprint"][:24],
                                         "source": facts["source_digest"], "why": "A verified finding can be tried as a candidate"})
    free = [kind for kind in RUNS if not planner.blocked(store, now, facts, kind)]
    claimed = planner.claim(store, watcher.owner, now, lease=coordinator.LEASE, only=free)
    return [claimed | {"revision": modes.state(store)["revision"]}] if claimed else []


def carry_out(watcher, claimed: dict) -> tuple[str, dict]:
    """Without the lock. Between two requests it asks again whether it may go on: Stop, private chat and a
    changed decision all end it before the next one."""
    store, job = watcher.ctx.store, claimed["job"]
    if job["type"] == "watchlist":
        checked = []
        for entry in watchlist.due(store, watcher.clock()) if watchlist.enabled(store) else []:
            if watcher.halted(claimed["revision"]):
                return "cancelled", {"checked": len(checked), "why": "Stopped before the next request."}
            checked.append(watchlist.check(store, entry, watcher.clock()))
        return ("done" if any(one["changed"] for one in checked) else "no_change"), {"checked": len(checked)}
    if job["type"] == "candidate":
        return coordinator.run(watcher, claimed)
    found = watcher.source_root()
    seen = watcher.source.observe(store, watcher.clock(), found["root"] if found else None, verify=True, stop=lambda: watcher.closed)
    if not seen["complete"]:
        return "no_change", {"why": "The source could not be read whole. It is looked at again in a minute."}
    if seen["changed"] or seen["observed"] != job["source"]:
        return "no_change", {"why": "The source changed again. The review waits until it stays the same."}
    reviews.change(store, nudge=1)
    return "done", {"asked": "a review of what changed", "source": seen["observed"][:12]}


def finished(watcher, claimed: dict, now: float, outcome: str, active_ms: int, result: dict):
    planner.finish(watcher.ctx.store, claimed["job"]["id"], claimed["fence"], now, outcome, active_ms, result)


def tick(watcher, now: float) -> list[str]:
    """plan, carry_out and finished in one go, for callers that hold no lock of their own."""
    did = []
    for claimed in plan(watcher, now):
        began = time.monotonic()
        outcome, result = carry_out(watcher, claimed)
        finished(watcher, claimed, now, outcome, round((time.monotonic() - began) * 1000), result)
        did.append(claimed["job"]["type"])
    return did

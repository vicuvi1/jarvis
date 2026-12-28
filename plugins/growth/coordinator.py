"""From one finding to one tested candidate, started by the minute timer and by nothing else.

The steps are other files' work: prepare.py makes and judges the candidate, screens.py walks the screens
before and after, the ledger keeps the receipt. This file decides whether it may happen at all, picks the one
finding, hands the worker its one door to a model, and writes down how it ended.

Who the worker is: the reviewer the owner chose for that kind of work (Models & API keys), and only when it
runs on this PC. It gets text and gives text; it has no tools and starts nothing. A coding tool is never
started here: those stay hand-off only. A candidate changes nothing in Jarvis. When it is ready the owner
reads it and can export it as a patch file; saying no means it is never prepared again.

What each higher mode needs is worked out here from what is really there (`facts`), never from a constant:
a place to try a candidate, a worker that has already answered once on this PC, the start-up check, and for
Auto more than exists today.
"""
import json
import time
from pathlib import Path

from core import build, growth_start
from plugins.growth import (
    candidates,
    ideas,
    ledger,
    models,
    modes,
    prepare,
    purse,
    reviewer,
    runner,
    screens,
)

JOB_OF = {"screen": "ui_review", "python": "code_review"}
ABOVE_OBSERVE = ("prepare", "review", "auto")
MAX_TOKENS = 4000
LEASE = 600
PLACE_SECS = 60  # how long a look for Docker and the browser is believed
PATCHES = Path.home() / "Documents" / "Jarvis" / "Growth patches"
NOT_LOCAL = "The chosen reviewer is not on this PC. A worker that would send Jarvis's code elsewhere is not allowed."
NO_WORKER = "No model on this PC is chosen as the reviewer. Choose one for interface review in Models & API keys."
NEVER_ANSWERED = "The chosen model has not answered a review on this PC yet. Run one review with it first."
AUTO_NEEDS = ("Three candidates that were ready, the first of them at least a week ago", "An undo of a change that you have seen work on this PC",
              "No request whose cost is still unknown")
END_OF = {"ready": "awaiting_approval", "rejected": "rejected", "failed": "failed", "stopped": "cancelled", "no_change": "no_change"}
STEP_OF = {"proposed": "proposed", "preparing": "preparing", "evaluating": "evaluating", "tests": "check_finished",
           "screens": "check_finished"}


def kind_of(finding: dict) -> str:
    return "screen" if prepare.is_screen(finding) else "python"


def worker(watcher, kind: str) -> tuple[dict | None, str]:
    """(the model to ask, "") or (None, why there is none). Only one that runs on this PC."""
    store, settings = watcher.ctx.store, watcher.settings()
    saved, route, code = models.current(store, settings, JOB_OF[kind])
    if saved["kind"] == "rules":
        return None, NO_WORKER
    entry = reviewer.entry_of(settings, route)
    if code or not entry:
        return None, models.WHY.get(code) or NO_WORKER
    if not route["local"]:
        return None, NOT_LOCAL
    return {"job": JOB_OF[kind], "route": route, "entry": entry}, ""


def worker_words(watcher) -> dict:
    """For Connections: is there a worker, which model, and if not, why."""
    who, why = worker(watcher, "screen")
    if who and not answered(watcher.ctx.store, who["route"]["model"]):
        return {"ready": False, "model": who["route"]["model"], "why": NEVER_ANSWERED}
    return {"ready": bool(who), "model": who["route"]["model"] if who else "", "why": why}


def answered(store, model: str) -> bool:
    """Did this exact model ever answer a request from Growth on this PC? Read from the receipts."""
    return bool(store.execute("SELECT 1 FROM model_attempts WHERE runner='api' AND state='settled' AND (model=? OR requested_model=?) "
                              "AND COALESCE(retry, '') = '' LIMIT 1", (model, model)).fetchone())


def place(watcher, docker=None) -> dict:
    """Where a candidate can be tried: the browser walk for stylesheets, Docker for Python. As found now."""
    kept = getattr(watcher, "place_found", None)
    if kept and docker is None and time.monotonic() - kept[0] < PLACE_SECS:
        return kept[1]
    found = watcher.source_root()
    browser = screens.available(found["root"] if found else None)
    if not browser:
        made = {"verified": True, "kind": "browser", "why": "", "only": "stylesheets"}
    else:
        closed = candidates.backend(docker or runner.Docker(image(watcher)))
        made = closed if closed["verified"] else {"verified": False, "kind": "", "why": browser}
    watcher.place_found = (time.monotonic(), made)
    return made


def image(watcher) -> str:
    return str(watcher.ctx.store.execute("SELECT image FROM workshop").fetchone()[0] or "")


def create(store):
    prepare.create(store)
    store.execute("CREATE TABLE IF NOT EXISTS workshop (id INTEGER PRIMARY KEY CHECK(id=1), image TEXT)")
    store.execute("INSERT OR IGNORE INTO workshop VALUES (1, '')")


def facts(watcher, now: float) -> dict:
    """What the modes above Observe need, each as it is at this moment (modes.missing reads it)."""
    store = watcher.ctx.store
    who, why = worker(watcher, "screen")
    if who and not answered(store, who["route"]["model"]):
        who, why = None, NEVER_ANSWERED
    ready = [row[0] for row in store.execute("SELECT made FROM prepared WHERE stage='ready' ORDER BY made")]
    proven = [len(ready) >= 3 and now - ready[0] >= modes.SHADOW_SECS, bool(modes.state(store)["rollback_shown"]),
              not purse.balance(watcher.ctx.main_db, store, now)["unknown"]]
    return {"backend": place(watcher), "connector": bool(who), "connector_why": why, "launcher": growth_start.result() is not None,
            "auto": [need for need, there in zip(AUTO_NEEDS, proven, strict=True) if not there]}


def may_prepare(watcher, now: float) -> str:
    """ "" when a candidate may be prepared now, else why not."""
    store = watcher.ctx.store
    mode = modes.current(store, watcher.enabled(), True)
    if mode not in ABOVE_OBSERVE:
        return "Growth only observes. Candidates are made from the mode Prepare on."
    missing = modes.missing(mode, facts(watcher, now))
    return " ".join(missing)


def open_findings(watcher, now: float) -> list[dict]:
    store = watcher.ctx.store
    found = [json.loads(body) for (body,) in store.execute("SELECT body FROM findings ORDER BY found")]
    return [one for one in found if one.get("confidence") == "verified" and not one.get("stale") and not one["rule"].startswith("ai.")
            and not ideas.is_hidden(store, one["fingerprint"], now)]


def next_finding(watcher, now: float) -> dict | None:
    """The one finding to prepare next: verified by a check that ran, not hidden by the owner, not prepared
    before, and of a kind this PC can try. The oldest first."""
    can = place(watcher)
    for one in open_findings(watcher, now):
        kind = kind_of(one)
        if kind == "python" and can.get("only") == "stylesheets":
            continue
        if kind == "screen" and can.get("kind") != "browser":
            continue
        if not prepare.already(watcher.ctx.store, one["fingerprint"], now):
            return one
    return None


def styles(finding: dict, tree: Path) -> list[str]:
    """The stylesheets a finding is most likely about: the phone's own for a phone rule, else the window's
    sheets whose name is in the finding's words, then the main one."""
    if finding["rule"].startswith(("phone.", "calls.")):
        return ["plugins/companion/web/app.css"]
    words = " ".join(str(finding.get(key, "")) for key in ("rule", "component", "where", "observed")).lower()
    sheets = sorted(path.name for path in (Path(tree) / "ui" / "web").glob("*.css"))
    named = [name for name in sheets if name.removesuffix(".css") in words and name != "tokens.css"]
    return [f"ui/web/{name}" for name in dict.fromkeys([*named, "style.css"]) if name in sheets][:3]


def run(watcher, claimed: dict) -> tuple[str, dict]:
    """One candidate job, without the watcher's lock. Returns the planner's outcome and a small result."""
    store, clock, revision = watcher.ctx.store, watcher.clock, claimed["revision"]
    row = store.execute("SELECT body FROM findings WHERE fingerprint=?", (claimed["job"]["target"],)).fetchone()
    blocked = may_prepare(watcher, clock())
    if not row or blocked:
        return "blocked", {"why": blocked or "That finding is gone."}
    finding = json.loads(row[0])
    who, why = worker(watcher, kind_of(finding))
    if not who:
        return "blocked", {"why": why}
    root = watcher.source_root()["root"]
    run_id = ledger.open_run(store, clock(), "candidate", finding["rule"][:60], build.build_id(), requested=claimed["job"]["created"])
    began = time.monotonic()

    def note(what, payload=None, add=None):
        try:
            ledger.append(store, run_id, what, clock(), payload or {}, add=add, elapsed_ms=round((time.monotonic() - began) * 1000))
        except ledger.Invalid:
            pass  # a step out of order is not worth losing the work for; the receipt keeps the steps that fit

    def stop():
        return watcher.halted(revision) or bool(watcher.busy(False))

    def ask(messages, max_tokens=MAX_TOKENS):
        try:
            hold = watcher.permit(who["job"])
        except purse.Refused as error:
            return {"kind": "refused", "text": str(error)}
        scope = {"store": store, "db": watcher.ctx.main_db, "now": clock, "run_id": run_id, "stop": stop}
        payload = {"model": who["route"]["model"], "max_tokens": min(max_tokens, MAX_TOKENS), "temperature": 0, "messages": messages}
        answer = reviewer.transmit(scope, "patch_drafting", who["route"], who["entry"], payload, hold, {}, False)
        try:
            text = answer["body"]["choices"][0]["message"]["content"] if answer["kind"] == "ok" else ""
        except (KeyError, IndexError, TypeError):
            text = ""
        return {"kind": answer["kind"] if text or answer["kind"] != "ok" else "empty", "text": text or ""}

    def told(what, payload=None):
        if what in STEP_OF:
            note(STEP_OF[what], {key: value for key, value in (payload or {}).items() if key in ("kind", "side", "passed", "failed", "state")})

    note("claimed", {"why": "a verified finding", "finding": finding["fingerprint"][:12]},
         add={"queued_ms": round(max(0, clock() - claimed["job"]["created"]) * 1000)})
    note("inspecting", {"rule": finding["rule"]})
    pictures = watcher_folder() / "evidence" / run_id
    deps = {"repo": root, "work": watcher_folder() / "work", "docker": runner.Docker(image(watcher)), "ask": ask, "stop": stop,
            "note": told, "run_id": run_id, "agent": "a model on this PC", "model": who["route"]["model"], "styles": styles,
            "screens": lambda base, candidate, one, halt: screens.compare(base, candidate, one, halt, build.build_id(), pictures)}
    deps["work"].mkdir(parents=True, exist_ok=True)
    try:
        made = prepare.run(store, clock, finding, deps)
    except Exception as error:  # noqa: BLE001 - the receipt must end, whatever broke
        made = {"stage": "failed", "why": f"Preparing it failed ({type(error).__name__}).", "candidate": None}
    active = {"active_ms": round((time.monotonic() - began) * 1000)}
    end = END_OF.get(made["stage"], "failed")
    tell = {"tell": f"A tested candidate is ready for you to read: {prepare.title_of(finding)[:80]}."} if end == "awaiting_approval" else {}
    note(end, {"why": made["why"][:200], "candidate": made.get("candidate") or ""} | tell, add=active)
    store.execute("UPDATE prepared SET run=? WHERE candidate=? AND candidate IS NOT NULL", (run_id, made.get("candidate")))
    outcome = {"awaiting_approval": "done", "no_change": "no_change", "cancelled": "cancelled", "rejected": "rejected"}.get(end, "failed")
    return outcome, {"stage": made["stage"], "why": made["why"][:200], "run_id": run_id}


def watcher_folder() -> Path:
    from plugins.growth import center

    return center.FOLDER


def decide(watcher, now: float, candidate_id: str, what: str) -> dict:
    """The owner's word on a ready candidate: "export" writes it as a patch file to read and apply by hand,
    "decline" means never again. Either one ends the wait in its receipt."""
    store = watcher.ctx.store
    row = store.execute("SELECT run, changed FROM prepared WHERE candidate=?", (str(candidate_id),)).fetchone()
    if not row:
        raise ValueError("That candidate is no longer kept.")
    if what == "export":
        made = prepare.export(store, now, candidate_id, PATCHES)
        result = {"folder": "Documents › Jarvis › Growth patches", **made}
    elif what == "decline":
        prepare.decline(store, now, candidate_id)
        result = {"declined": True}
    else:
        raise ValueError("Choose Export or No.")
    if row[0]:
        try:
            ledger.append(store, row[0], "done" if what == "export" else "rejected", now, {"why": "You exported it." if what == "export" else "You said no."},
                          add={"human_wait_ms": round(max(0, now - (row[1] or now)) * 1000)})
        except ledger.Invalid:
            pass
    return result

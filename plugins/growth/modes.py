"""How far Growth may go by itself: the owner's own, lasting decision, checked by this code and by nothing a
model writes.

Off: nothing is collected or started; history and undo stay. Observe: the checks the owner allowed, findings
and a summary. Prepare: Observe plus disposable candidates and their tests; nothing is installed. Review:
Prepare plus a queue where the owner approves one exact change. Auto: Prepare plus switching a change on by
itself, only when the one rule below fits in every part.

"Review Jarvis automatically" from before this file is Observe and nothing more: an older setting never
becomes a permission to edit or to spend. A mode above Observe can only be chosen while what it needs is
really there (`missing`), so today Prepare, Review and Auto say what they wait for. A change of mode is
written down (ledger `audit`) and counts for queued work at once: `may_go` is asked right before every
dispatch and every activation.
"""
from plugins.growth import ledger, versions

MODES = {
    "off": ("Off", "Nothing is collected or started. History and undo stay."),
    "observe": ("Observe", "Runs the checks you allowed and shows what they found."),
    "prepare": ("Prepare", "Also makes disposable candidates and tests them. Installs nothing."),
    "review": ("Review", "Also queues one exact change at a time for your approval. No answer is never a yes."),
    "auto": ("Auto", "Also switches a change on by itself, only when your one rule fits completely."),
}
ORDER = tuple(MODES)
SHADOW_SECS = 7 * 86400  # Auto only watches for this long first
REHEARSALS = 3  # changes that would have been allowed, before the first real one
BETWEEN_SECS = 86400  # one activation in this long
OLDEST_SECS = 86400  # an evaluation older than this allows nothing
FAILED_IN_A_ROW = 2
# What no rule may ever switch on by itself, whatever file it is in. A change that touches one of these waits
# for the owner; the owner can still get it as a tested patch to hand on.
NEVER_BY_ITSELF = ("runtime code", "shell commands", "dependencies", "permissions", "keys", "privacy", "model routing",
                   "prompts", "OS control", "microphone", "phone pairing", "memory or vault", "billing", "startup",
                   "installer", "network", "signing", "schemas", "budgets", "tests or evaluator", "update controls",
                   "the automation itself")


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS mode (id INTEGER PRIMARY KEY CHECK(id=1), name TEXT, revision INTEGER, "
                  "changed REAL, stopped INTEGER DEFAULT 0, shadow_since REAL, rehearsals INTEGER DEFAULT 0, "
                  "rollback_shown INTEGER DEFAULT 0, last_activation REAL, failed INTEGER DEFAULT 0, frozen TEXT DEFAULT '', "
                  "auto_confirmed INTEGER DEFAULT 0)")
    store.execute("INSERT OR IGNORE INTO mode (id, name, revision) VALUES (1, '', 1)")


FIELDS = ("name", "revision", "changed", "stopped", "shadow_since", "rehearsals", "rollback_shown", "last_activation", "failed",
          "frozen", "auto_confirmed")


def state(store) -> dict:
    return dict(zip(FIELDS, store.execute(f"SELECT {', '.join(FIELDS)} FROM mode").fetchone(), strict=True))


def current(store, enabled: bool, auto: bool) -> str:
    """The mode in force. Before the owner ever chose one: Off when Growth is off, Observe when its reviews
    run by themselves, else Observe without a schedule, which the room shows as Observe too."""
    if not enabled:
        return "off"
    saved = state(store)["name"]
    return saved if saved in MODES and saved != "off" else "observe"


def missing(name: str, facts: dict) -> list[str]:
    """What a mode still needs before it can be chosen, in the owner's words; empty when it can.
    facts (coordinator.facts): {"backend": where a candidate can be tried, "connector": a worker that has answered
    on this PC, "connector_why", "launcher": the start-up check ran, "auto": what Auto still has to see}."""
    if name not in MODES:
        raise ValueError("Choose Off, Observe, Prepare, Review or Auto.")
    needs = []
    if ORDER.index(name) >= ORDER.index("prepare"):
        backend = facts.get("backend") or {}
        if not backend.get("verified"):
            needs.append("A place to run code Jarvis doesn't trust: " + (backend.get("why") or "none was found on this PC."))
        if not facts.get("connector"):
            needs.append("A worker: " + (facts.get("connector_why") or "a model on this PC that may draft a change. Coding tools stay hand-off only."))
    if ORDER.index(name) >= ORDER.index("review") and not facts.get("launcher"):
        needs.append("The start-up check that can undo a change even when Growth can't open. It runs when Jarvis is started as the app.")
    if name == "auto":
        needs.extend(f"Not shown on this PC yet: {need}." for need in facts.get("auto", ["a week of prepared candidates and an undo you have seen"]))
    return needs


def set_mode(store, now: float, name: str, facts: dict, confirmed: bool = False) -> dict:
    """The owner's choice, from this PC. Going down always works and at once. Auto needs its own yes after
    the preview (`confirmed`), and starts by only watching."""
    needs = missing(name, facts)
    before = state(store)
    going_up = before["name"] in MODES and ORDER.index(name) > ORDER.index(before["name"] or "observe")
    if needs and (going_up or before["name"] not in MODES or name != before["name"]) and ORDER.index(name) > ORDER.index("observe"):
        raise ValueError(f"{MODES[name][0]} is not available yet. " + " ".join(needs))
    if name == "auto" and not confirmed:
        raise ValueError("Look at the rule and what it would have done first, then switch Auto on.")
    store.execute("UPDATE mode SET name=?, revision=revision+1, changed=?, stopped=0, shadow_since=?, auto_confirmed=?",
                  (name, now, now if name == "auto" and before["name"] != "auto" else before["shadow_since"], int(name == "auto")))
    store.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (now, "mode", "growth", before["name"] or "observe", name, "owner"))
    return state(store)


def stop(store, now: float) -> dict:
    """The emergency stop: nothing new is dispatched or switched on from this moment, in any mode."""
    store.execute("UPDATE mode SET stopped=1, revision=revision+1, changed=?", (now,))
    store.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (now, "stop", "growth", "", "stopped", "owner"))
    return state(store)


def go_on(store, now: float) -> dict:
    store.execute("UPDATE mode SET stopped=0, revision=revision+1, changed=?", (now,))
    return state(store)


def may_go(store, revision: int | None = None) -> str:
    """Asked right before every dispatch and activation: "" or why not. A piece of work that was planned
    under an older decision (another revision) doesn't go: the newer decision wins."""
    at = state(store)
    if at["stopped"]:
        return "You stopped Growth."
    if revision is not None and revision != at["revision"]:
        return "Your Growth settings changed since this was planned."
    return ""


def forbidden(change: dict) -> list[str]:
    """Why a change can never be switched on by a rule: what it is, not where it lives. Only a pack of
    spacing numbers passes; a mixed change takes the strictest answer."""
    wrong = []
    if change.get("kind") != "pack":
        wrong.append("Only a pack of spacing values can be switched on by a rule; this is " + str(change.get("kind") or "something else") + ".")
    try:
        pack = versions.validate(change.get("pack"))
    except ValueError as error:
        return [*wrong, f"The pack is not valid: {error}"]
    if pack["strings"]:
        wrong.append("It changes words. Wording is a matter of taste and waits for you.")
    if len(pack["tokens"]) != 1:
        wrong.append("The first rule allows exactly one spacing value at a time.")
    return wrong


def eligible(store, now: float, change: dict, facts: dict) -> list[str]:
    """The first Auto rule, whole: every reason this change may not switch itself on now; empty when it may.
    change: {"kind", "pack", "parent", "revision" (of the mode when planned), "evaluated_at"};
    facts: {"running_build", "verdict" (evaluate.verdict(..., for_auto=True)), "checks" (evaluate.checks),
    "policy_ok", "unknown_cost", "rollback_tested", "idle", "busy": [..], "official_update": bool}."""
    at = state(store)
    wrong = forbidden(change)
    if at["name"] != "auto" or not at["auto_confirmed"]:
        wrong.append("Auto is not switched on.")
    if may_go(store, change.get("revision")):
        wrong.append(may_go(store, change.get("revision")))
    if at["frozen"]:
        wrong.append(at["frozen"])
    if at["shadow_since"] is None or now - at["shadow_since"] < SHADOW_SECS:
        wrong.append("Auto only watches during its first seven days.")
    if at["rehearsals"] < REHEARSALS:
        wrong.append(f"{at['rehearsals']} of {REHEARSALS} rehearsals are done.")
    if not at["rollback_shown"]:
        wrong.append("No undo has been demonstrated on this PC yet.")
    if at["last_activation"] and now - at["last_activation"] < BETWEEN_SECS:
        wrong.append("One change a day: the last one was less than 24 hours ago.")
    if change.get("parent") != facts.get("running_build"):
        wrong.append("It was made for another version than the one running.")
    if facts.get("official_update"):
        wrong.append("An update of Jarvis is waiting or running.")
    verdict, checks = facts.get("verdict") or {}, facts.get("checks") or {}
    if verdict.get("outcome") != "Improved" or verdict.get("blocked"):
        wrong.append("No measured improvement: " + str(verdict.get("outcome") or "it was not evaluated") + ".")
    if not checks.get("ok") or checks.get("blocks_auto"):
        wrong.append("A required test failed, was skipped or could not run here.")
    if not change.get("evaluated_at") or now - change["evaluated_at"] > OLDEST_SECS:
        wrong.append("Its evaluation is too old.")
    if not facts.get("policy_ok"):
        wrong.append("The independent policy check did not pass.")
    if facts.get("unknown_cost"):
        wrong.append("A cost is still unknown.")
    if not facts.get("rollback_tested"):
        wrong.append("Its undo was not tested.")
    if not facts.get("idle") or facts.get("busy"):
        wrong.append("The PC is in use.")
    return wrong


def rehearsed(store, now: float, would_go: bool):
    """In the watching days: a change that the rule would have allowed counts as one rehearsal."""
    if would_go:
        store.execute("UPDATE mode SET rehearsals=rehearsals+1")


def rollback_shown(store, now: float):
    """The owner saw an undo work on this PC (a rehearsal with a disposable pack)."""
    store.execute("UPDATE mode SET rollback_shown=1")


def activated(store, now: float):
    store.execute("UPDATE mode SET last_activation=?, failed=0", (now,))


def candidate_failed(store, now: float):
    """Two failed candidates in a row freeze Auto: no automatic 'fix the fixer'."""
    store.execute("UPDATE mode SET failed=failed+1")
    if state(store)["failed"] >= FAILED_IN_A_ROW:
        freeze(store, now, "Two candidates in a row failed. Auto waits until you have looked.")


def freeze(store, now: float, why: str):
    """After any rollback, or two failures: Auto promotes nothing more until the owner unfreezes it."""
    store.execute("UPDATE mode SET frozen=?, revision=revision+1, changed=?", (why[:200], now))
    store.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (now, "auto frozen", "growth", "", why[:200], "jarvis"))


def unfreeze(store, now: float):
    store.execute("UPDATE mode SET frozen='', failed=0, revision=revision+1, changed=?", (now,))


def picker(store, enabled: bool, auto: bool, facts: dict) -> list[dict]:
    """The room's mode picker: every mode, which one is on, and what an unavailable one waits for."""
    on = current(store, enabled, auto)
    return [{"name": name, "title": title, "about": about, "on": name == on, "missing": missing(name, facts)}
            for name, (title, about) in MODES.items()]


def minutes(ms: int) -> str:
    whole = round(ms / 60000)
    return "under a minute" if whole < 1 else f"{whole} minute{'s' if whole != 1 else ''}" if whole < 120 else f"{round(whole / 60)} hours"


def morning(store, since: float, now: float) -> dict:
    """What happened while the owner was away, from the receipts alone: counts, time worked and waited, tokens
    with how complete their report is, and money. No estimate of time saved."""
    runs = [ledger.run(store, run_id) for (run_id,) in store.execute(
        "SELECT run_id FROM runs WHERE requested >= ? AND requested <= ? ORDER BY requested", (since, now))]
    cost = ledger.add_up(ledger.attempts(store, "WHERE a.started >= ? AND a.started <= ?", (since, now)))
    voice = sum(run["kind"] in ("voice check", "voice trial") and run["outcome"] == "done" for run in runs)
    restored = sum(run["kind"] == "voice trial" and (run["why"] or "").endswith("rolled back") for run in runs)
    done = [run for run in runs if run["kind"] == "review" and run["outcome"] in ("done", "no_change", "incomplete", "verified")]
    worked = sum(run["active_ms"] for run in runs)
    waited = sum(run["queued_ms"] + run["blocked_ms"] + run["paused_ms"] + run["human_wait_ms"] for run in runs)
    installed = sum(run["outcome"] == "verified" for run in runs)
    waiting = sum(run["state"] == "awaiting_approval" for run in runs)
    count = lambda n, word: f"{n:,} {word}{'' if n == 1 else 's'}"
    # The same files are read again by each review: the largest look is how many files were looked at.
    files, walks = max((run["files_inspected"] for run in runs), default=0), sum(run["journeys"] for run in runs)
    if not runs and not cost["attempts"]:
        return {"since": since, "until": now, "runs": 0, "worked_ms": 0, "waited_ms": 0, "cost": cost, "installed": 0,
                "waiting": 0, "words": "While you were away nothing was due. Nothing was changed and nothing was spent."}
    did = [f"ran {count(len(done), 'review')}" if done else "", f"completed {count(voice, 'voice check')}" if voice else "",
           f"made {count(walks, 'screen walk')}" if walks else "", f"looked at {count(files, 'file')}" if files else ""]
    did = [one for one in did if one] or ["finished no review"]
    lines = [f"While you were away I {', '.join(did[:-1]) + ' and ' if did[1:] else ''}{did[-1]}.",
             f"{installed} change{'s' if installed != 1 else ''} switched on under your rule; {waiting} waiting for you."
             if installed or waiting else ("No update was installed." if restored else "Nothing was changed."),
             f"I worked {minutes(worked)}, waited {minutes(waited)}, "
             + (f"got {cost['tokens']:,} tokens reported by {cost['reported']} of {cost['attempts']} requests" if cost["attempts"]
                else "asked no model")
             + f" and used ${cost['cash_microusd'] / 1_000_000:.2f} in model charges"
             + (f", with ${cost['unresolved_microusd'] / 1_000_000:.2f} still unknown." if cost["unresolved_microusd"] else ".")]
    if restored:
        lines.insert(2, f"I restored {restored} voice setting{'s' if restored != 1 else ''} after slower replies.")
    return {"since": since, "until": now, "runs": len(runs), "worked_ms": worked, "waited_ms": waited, "cost": cost,
            "installed": installed, "waiting": waiting, "words": " ".join(lines)}

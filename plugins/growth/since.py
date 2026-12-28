"""Since you left: what Growth did since the owner last said "seen", in three short lines and one decision.

Everything here is read from Growth's own receipts (ledger.py: runs, their numbered events, model
attempts) and the review's own records, after a cursor that only the owner moves (the table `seen`:
the last event they acknowledged). Looking moves nothing. Every line names the runs it is about, so
each claim can be opened as a receipt.

What it never does: call a suggestion installed, count waiting as work, or write a zero where a
number was not reported.
"""
import json

from plugins.growth import evaluate, ledger, modes, planner, purse, reviews, source_watch

NOT_DONE = ("incomplete", "blocked", "failed", "interrupted", "cancelled", "deferred", "expired", "rejected")
MOST_RUNS = 200


def create(store):
    for name, kind in (("event", "INTEGER DEFAULT 0"), ("at", "REAL")):
        if name not in [row[1] for row in store.execute("PRAGMA table_info(seen)")]:
            store.execute(f"ALTER TABLE seen ADD COLUMN {name} {kind}")


def newest_event(store) -> int:
    return store.execute("SELECT COALESCE(MAX(rowid), 0) FROM run_events").fetchone()[0]


def acknowledge(store, now: float, upto) -> int:
    """The owner has seen everything up to this event (never further than what exists, never back)."""
    if type(upto) is not int or upto < 0:
        raise ValueError("Say which event you have seen.")
    store.execute("UPDATE seen SET event = MAX(event, MIN(?, ?)), at = ?", (upto, newest_event(store), now))
    return store.execute("SELECT event FROM seen").fetchone()[0]


def some(count: int, one: str, many: str = "") -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


def dollars(micro: int) -> str:
    return f"${micro / 1_000_000:.2f}"


def checks_line(store, runs: list[dict], waiting: str) -> dict:
    """Checked [completed] of [expected] checks. [skipped] could not run because [reason]."""
    reviewed = [run for run in runs if run["kind"] == "review" and run["finished"]]
    expected = done = left = 0
    reasons = []
    for run in reviewed:
        row = store.execute("SELECT coverage FROM review_runs WHERE run_id=?", (run["run_id"],)).fetchone()
        for part in json.loads(row[0]) if row and row[0] else []:
            expected += part["expected"]
            done += part["checked"] + part["reused"] + part["build"]
            left += part["skipped"] + part["incomplete"] + part["failed"]
            reasons += part.get("reasons", [])
    if not reviewed:
        text = "No review finished." + (f" One is waiting: {waiting}" if waiting else "")
    else:
        text = f"Checked {done} of {some(expected, 'check')} in {some(len(reviewed), 'review')}."
        if left:
            text += f" {left} could not run" + (f": {reasons[0].rstrip('.')}." if reasons else ".")
    return {"text": text, "runs": [run["run_id"] for run in reviewed]}


def changes_line(store, runs: list[dict], since_at: float | None) -> dict:
    """Changed [count] files in [candidate], installed [count]. [metric] moved from [baseline] to [candidate]
    across [samples] comparable trials. A change that waits for the owner is said to wait, never to be in."""
    about, parts = [], []
    installed = [run for run in runs if run["outcome"] == "verified"]
    waiting = [run for run in runs if run["state"] == "awaiting_approval"]
    reverted = [run for run in runs if run["outcome"] == "reverted"]
    proposed = [run for run in runs if run["files_changed"]]
    if proposed:
        parts.append(f"Changed {some(sum(run['files_changed'] for run in proposed), 'file')} in {some(len(proposed), 'candidate')}, "
                     f"installed {len(installed)}.")
        about += [run["run_id"] for run in proposed]
    elif installed:
        parts.append(f"Installed {some(len(installed), 'change')}.")
    if waiting:
        parts.append(f"{some(len(waiting), 'change waits', 'changes wait')} for your decision and "
                     f"{'is' if len(waiting) == 1 else 'are'} not installed.")
        about += [run["run_id"] for run in waiting]
    if reverted:
        parts.append(f"{some(len(reverted), 'change was', 'changes were')} taken back.")
        about += [run["run_id"] for run in reverted]
    new = gone = 0
    for run in runs:
        last = store.execute("SELECT payload FROM run_events WHERE run_id=? AND kind IN ('done', 'no_change', 'incomplete') "
                             "ORDER BY seq DESC LIMIT 1", (run["run_id"],)).fetchone()
        payload = json.loads(last[0]) if last and last[0] else {}
        new, gone = new + int(payload.get("new") or 0), gone + int(payload.get("gone") or 0)
        if payload.get("new") or payload.get("gone"):
            about.append(run["run_id"])
    if new or gone:
        parts.append(" and ".join(filter(None, [new and some(new, "new finding"), gone and f"{some(gone, 'finding')} no longer found"]))
                     .capitalize() + ".")
    for record in evaluate.records(store)[:3]:
        if since_at is not None and record["made"] <= since_at:
            continue
        numbers, spec = record["numbers"], evaluate.frozen(store, record["experiment"])
        base, candidate = numbers["base"], numbers["candidate"]
        if base.get("median") is None or candidate.get("median") is None:
            parts.append(f"{spec['metric'].capitalize()}: {record['outcome'].lower()}, not enough measured runs to give numbers.")
        else:
            parts.append(f"{spec['metric'].capitalize()} moved from {base['median']:g} to {candidate['median']:g} {spec['unit']} across "
                         f"{min(base['n'], candidate['n'])} comparable trials a side ({record['outcome']}).")
    return {"text": " ".join(parts) or "Nothing was changed and nothing was installed.", "runs": list(dict.fromkeys(about))}


def cost_line(store, runs: list[dict], next_check: float | None) -> dict:
    """[model] reported [tokens], [coverage] of [attempts]. Cash [confirmed], unresolved [held]. Active [time],
    waiting [time]. Next eligible check [when]. A count nobody reported is called not reported, never 0."""
    rows = [row for run in runs for row in ledger.attempts(store, "WHERE a.run_id = ?", (run["run_id"],))]
    cost = ledger.add_up(rows)
    names = sorted({row["model"] or row["requested_model"] for row in rows if row["runner"] != "local-rules"})
    if not cost["attempts"]:
        text = "No model was asked."
    else:
        said = (f"reported {cost['tokens']:,} tokens, {cost['reported']} of {some(cost['attempts'], 'request')}" if cost["reported"]
                else f"reported no token counts (0 of {some(cost['attempts'], 'request')})")
        text = (f"{', '.join(names) or 'A model'} {said}. Cash {dollars(cost['cash_microusd'])}, "
                f"unresolved {dollars(cost['unresolved_microusd'] + cost['held_microusd'])}.")
    worked = sum(run["active_ms"] for run in runs)
    waited = sum(run["queued_ms"] + run["blocked_ms"] + run["paused_ms"] + run["human_wait_ms"] for run in runs)
    text += f" Active {modes.minutes(worked)}, waiting {modes.minutes(waited)}." if runs else ""
    return {"text": text, "runs": list(dict.fromkeys(row["run_id"] for row in rows if row["runner"] != "local-rules")),
            "next_check": next_check}


def next_check(store, now: float) -> float | None:
    """When the next review could start by itself: the review queue's own time, or ten quiet minutes after
    the last change of a source that isn't reviewed yet. None: nothing is scheduled."""
    at = reviews.state(store)
    times = [at["retry"] or at["due"]] if at["auto"] and (at["retry"] or at["due"]) else []
    source = source_watch.state(store)
    if at["auto"] and source["seen"] and source["seen"] != source["reviewed"] and source["since"] is not None:
        times.append(source["since"] + planner.rules(store)["digest_stable_mins"] * 60)
    return max(now, min(times)) if times else None


def decision(store, runs: list[dict], hidden) -> dict | None:
    """The one thing that most needs the owner, by what is verified: a change that waits for them, a cost
    nobody knows, a new finding a check verified, then a review that could not finish. None: nothing does."""
    waiting = [run for run in runs if run["state"] == "awaiting_approval"]
    if waiting:
        return {"label": "Decide on the change", "open": "receipt", "run_id": waiting[-1]["run_id"],
                "why": "A change was measured and waits for you. It is not installed."}
    if purse.open_holds(store):
        return {"label": "Say what a request cost", "open": "activity", "run_id": "",
                "why": "A request was sent and its cost is unknown. Paid work waits until you settle it."}
    scans = {scan for run in runs for (scan,) in store.execute("SELECT scan FROM review_runs WHERE run_id=?", (run["run_id"],))}
    fresh = [one for one in reviews.findings(store, hidden) if one.get("confidence") == "verified" and not one.get("stale")
             and store.execute("SELECT scan FROM findings WHERE fingerprint=?", (one["fingerprint"],)).fetchone()[0] in scans]
    if fresh:
        return {"label": "Look at the new finding", "open": "finding", "run_id": "", "key": fresh[0]["fingerprint"],
                "why": fresh[0]["observed"][:200]}
    stuck = [run for run in runs if run["outcome"] in NOT_DONE]
    if stuck:
        return {"label": "See what could not be checked", "open": "receipt", "run_id": stuck[-1]["run_id"],
                "why": (stuck[-1]["why"] or f"A review ended {stuck[-1]['outcome']}.")[:200]}
    return None


def since_left(store, now: float, hidden=lambda key: False) -> dict:
    """What the Overview shows since the owner's last "seen". "upto" is the newest event shown: saying
    "seen" with it moves the cursor there and no further."""
    cursor, at = store.execute("SELECT event, at FROM seen").fetchone()
    upto = newest_event(store)
    touched = [run_id for (run_id,) in store.execute(
        "SELECT run_id FROM run_events WHERE rowid > ? GROUP BY run_id ORDER BY MAX(rowid) LIMIT ?", (cursor, MOST_RUNS))]
    runs = [ledger.run(store, run_id) for run_id in touched]
    state = reviews.state(store)
    upcoming = next_check(store, now)
    lines = [checks_line(store, runs, state["why"] if state["waiting"] or state["why"] else ""),
             changes_line(store, runs, at), cost_line(store, runs, upcoming)]
    ended = [run for run in runs if run["finished"]]
    return {"cursor": cursor, "upto": upto, "since": at, "nothing": not runs, "lines": lines, "next_check": upcoming,
            "outcomes": [{"run_id": run["run_id"], "kind": run["kind"], "outcome": run["outcome"] or run["state"],
                          "why": run["why"] or "", "ended": run["finished"]} for run in runs][-8:],
            "primary": decision(store, runs, hidden),
            "last_run": ended[-1]["run_id"] if ended else (runs[-1]["run_id"] if runs else ""),
            "compare": any(at is None or record["made"] > at for record in evaluate.records(store)[:3])}

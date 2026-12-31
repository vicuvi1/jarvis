"""The review queue: Jarvis is looked at on a schedule, whether or not its owner talked to it.

Off until the owner switches on "Review Jarvis automatically". Then: one quick first review, one a week
(Sunday morning), one after a new build, and while nothing else is due one area a day (AREAS, in turn).
Everything is local: the sources (`sources`) read Jarvis's own code and pages, never the microphone, the
talk log or the network, and they make no chat turn and spend nothing.

One row (`review`) holds what is due, what ran last and why a review didn't finish. A review is one unit of
work under a lease, so two windows, a restart or a changed clock never do it twice; weeks that were missed
while the PC was off are caught up once. Speech, calls, private chat and Stop come first: they are asked
before reading, between the sources and before anything is kept, and a review they cut leaves nothing behind.
A source keeps what it worked out in `review_cache` and doesn't work on unchanged input again.

What a review could not look at is said, never passed over (`coverage`): each check is "checked" (looked at
now), "reused" (unchanged since it was looked at), "build" (evidence that came with the app), "skipped" (it
could not run here, and why), "incomplete" (the review had to stop) or "failed" (the check broke). A source
that did not look at everything removes nothing it found before: those findings stay, marked stale.

The watcher (watcher.py) decides when and whether; this file is the bookkeeping, with the time handed in.
"""
import json
import secrets
import time as clock
from datetime import datetime, time, timedelta

from core.migrations import add_column
from plugins.growth import ledger, manifest

AREAS = ("setup", "phone calls", "voice", "growth", "other")
DAY = 86400
WEEK = 7 * DAY
WEEKDAY, HOUR = 6, 10  # Sunday, ten in the morning
LEASE_SECS = 15 * 60  # longer than a review may take
RETRY_SECS = 5 * 60  # after a review that was cut
SOURCE_SECS = 120  # the longest one source may work
RUNS_KEPT = 60
ZONE = None  # the PC's own time zone; tests name one
STOPPED = "You stopped it."
CLOSED = "Jarvis was closed during the review."
PC_REASONS = ("heavy work", "a low battery")
STATES = ("checked", "reused", "build", "skipped", "incomplete", "failed")
ENDED = ("done", "incomplete")  # a review that got to its end; "incomplete": a check broke or it had to stop

# A later brief puts a reviewer that asks a model here: (name, review). It is asked only after the watcher's
# permit (the owner's choice and the money held first), never by this file alone.
ai_source = None


def sources() -> list:
    """The local checks, as (name, review(scope)). One that can't be loaded is still in the list, as a check
    that fails: a review never looks complete because a part of it was missing."""
    found = []
    for name in ("code_review", "ui_review"):
        try:
            review = __import__(f"plugins.growth.{name}", fromlist=["review"]).review
        except Exception as error:  # noqa: BLE001 - whatever stops it from loading, the review says so
            review = _broken(error)
        found.append((name.removesuffix("_review"), review))
    return found


def _broken(error):
    def review(scope):
        raise error
    return review


def create(store):
    store.executescript("""
        CREATE TABLE IF NOT EXISTS review (
            id INTEGER PRIMARY KEY CHECK(id=1), auto INTEGER, due REAL, done REAL, stage TEXT, scan TEXT,
            input TEXT, retry REAL, why TEXT, waiting TEXT, lease TEXT, lease_until REAL, area INTEGER,
            build TEXT, asked INTEGER, stopped TEXT, idle REAL, source TEXT);
        INSERT OR IGNORE INTO review (id, auto, stage, area, asked, why, waiting, source)
            VALUES (1, 0, 'idle', 0, 0, '', '', '');
        CREATE TABLE IF NOT EXISTS review_cache (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS review_runs (
            scan TEXT PRIMARY KEY, started REAL, ended REAL, kind TEXT, area TEXT, build TEXT, outcome TEXT,
            why TEXT, input TEXT, found INTEGER, new INTEGER, rejected INTEGER, checked TEXT, evidence TEXT);
        CREATE TABLE IF NOT EXISTS findings (
            fingerprint TEXT PRIMARY KEY, source TEXT, found REAL, scan TEXT, body TEXT);
    """)
    add_column(store, "review", "wanted_at", "REAL")
    add_column(store, "review", "nudge", "INTEGER")
    for column, kind in (("coverage", "TEXT"), ("complete", "INTEGER"), ("run_id", "TEXT")):
        add_column(store, "review_runs", column, kind)


STATE = ("auto", "due", "done", "stage", "scan", "input", "retry", "why", "waiting", "lease", "lease_until", "area",
         "build", "asked", "stopped", "idle", "source", "wanted_at", "nudge")
RUN = ("scan", "started", "ended", "kind", "area", "build", "outcome", "why", "input", "found", "new", "rejected",
       "checked", "evidence", "coverage", "complete", "run_id")


def state(store) -> dict:
    return dict(zip(STATE, store.execute(f"SELECT {', '.join(STATE)} FROM review").fetchone(), strict=True))


def change(store, **values):
    store.execute(f"UPDATE review SET {', '.join(f'{key}=?' for key in values)}", tuple(values.values()))


def next_weekly(now: float) -> float:
    """The next Sunday at ten by the clock on the wall, also across the change to summer time."""
    local = datetime.fromtimestamp(now, ZONE)
    day = local.date() + timedelta(days=(WEEKDAY - local.weekday()) % 7)
    due = datetime.combine(day, time(HOUR), tzinfo=ZONE)
    if due.timestamp() <= now:
        due = datetime.combine(day + timedelta(days=7), time(HOUR), tzinfo=ZONE)
    return due.timestamp()


def set_auto(store, on: bool, now: float):
    change(store, auto=int(on), due=next_weekly(now) if on else None, retry=None, waiting="", why="", asked=0, wanted_at=None)


def wanted_again(store, scan: str) -> dict:
    """What puts a cut review back in the queue. The kinds that go by a date are still due by themselves; the
    owner's "Review now" and a changed source are only known from their mark, which `begin` took away."""
    row = store.execute("SELECT kind FROM review_runs WHERE scan=?", (scan,)).fetchone()
    return {"now": {"asked": 1}, "changed": {"nudge": 1}}.get(row[0] if row else "", {})


def left_behind(store, at: dict, now: float, owner: str) -> bool:
    """The review of another start of Jarvis, without a sign of life for a while: that Jarvis is closed."""
    row = store.execute("SELECT r.heartbeat FROM review_runs v JOIN runs r ON r.run_id = v.run_id WHERE v.scan=?",
                        (at["scan"],)).fetchone()
    return bool(owner and at["lease"] != owner and row and row[0] < now - ledger.STALE_SECS)


def tidy(store, now: float, owner: str = "") -> dict:
    """Before anything is decided: a review that a crash or a closed Jarvis cut (its lease ran out, or it was
    left behind) is caught up once; times that a wrong clock left far in the future are set right."""
    at = state(store)
    held = (at["lease"] and at["lease_until"] and now <= at["lease_until"] <= now + 2 * LEASE_SECS
            and not left_behind(store, at, now, owner))
    if at["stage"] != "idle" and not held:
        store.execute("UPDATE review_runs SET outcome='interrupted', why=?, ended=? WHERE scan=? AND outcome='running'",
                      (CLOSED, now, at["scan"]))
        change(store, stage="idle", lease=None, lease_until=None, why=CLOSED, retry=None, **wanted_again(store, at["scan"]))
    behind = at["done"] is not None and at["done"] > now  # the clock went back: wait, never work twice
    if at["auto"] and (at["due"] is None or (at["due"] > now + WEEK + DAY and not behind)):
        change(store, due=next_weekly(now))
    if at["retry"] and at["retry"] > now + WEEK + DAY and not behind:
        change(store, retry=None)
    return state(store)


def wanted(at: dict, now: float, build_id: str) -> tuple[str, str] | None:
    """The one review that is due now, as (kind, area): "now" (the owner asked), "first", "build" (another
    build than the last one reviewed), "weekly" (however many weeks were missed: one), "changed" (the source
    changed), "idle" (the next area)."""
    if at["stage"] != "idle":
        return None
    if at["asked"]:
        return "now", "all"
    if not at["auto"] or (at["retry"] and now < at["retry"]):
        return None
    if at["done"] is None:
        return "first", "all"
    if at["build"] != build_id:
        return "build", "all"
    if at["due"] is not None and now >= at["due"]:
        return "weekly", "all"
    if at["nudge"]:
        return "changed", "all"  # the source Jarvis runs from changed and stayed so for a while (center.tick)
    if now - (at["idle"] or at["done"]) >= DAY:
        return "idle", AREAS[at["area"] % len(AREAS)]
    return None


def coming(at: dict, now: float) -> dict | None:
    """The next review as the owner may expect it: {"at", "type", "why"}, or None when none comes by itself."""
    if at["asked"]:
        return {"at": now, "type": "review", "why": "You asked for it"}
    if not at["auto"] or at["due"] is None:
        return None
    if at["retry"] and at["retry"] > now:
        return {"at": at["retry"], "type": "review", "why": "The last one was cut short"}
    if at["done"] is None:
        return {"at": now, "type": "review", "why": "The first one"}
    area = (at["idle"] or at["done"]) + DAY
    if area < at["due"]:
        return {"at": max(now, area), "type": "review", "why": "The daily look at one area"}
    return {"at": max(now, at["due"]), "type": "review", "why": "The weekly one"}


def claim(store, owner: str, now: float) -> bool:
    """The lease for one review: only one window of one installation gets it."""
    taken = store.execute(
        "UPDATE review SET lease=?, lease_until=? WHERE lease IS NULL OR lease_until < ? OR lease_until > ?",
        (owner, now + LEASE_SECS, now, now + 2 * LEASE_SECS))
    return taken.rowcount == 1


def begin(store, now: float, kind: str, area: str, build_id: str, identity: str) -> str:
    scan = secrets.token_hex(8)
    recheck = state(store)["asked"] == 2
    if recheck:
        store.execute("DELETE FROM review_cache")
    change(store, stage="running", scan=scan, input=identity, why="", waiting="", asked=0, stopped=None, nudge=0)
    store.execute("INSERT INTO review_runs (scan, started, kind, area, build, outcome, input) VALUES (?,?,?,?,?,?,?)",
                  (scan, now, kind, area, build_id, "running", identity))
    return scan


class Cache:
    """What the sources keep between reviews (scope["cache"]): key → a value that goes into JSON."""

    def __init__(self, store):
        self.store = store

    def __contains__(self, key):
        return bool(self.store.execute("SELECT 1 FROM review_cache WHERE key=?", (str(key),)).fetchone())

    def __getitem__(self, key):
        row = self.store.execute("SELECT value FROM review_cache WHERE key=?", (str(key),)).fetchone()
        if not row:
            raise KeyError(key)
        return json.loads(row[0])

    def __setitem__(self, key, value):
        self.store.execute("INSERT OR REPLACE INTO review_cache VALUES (?, ?)", (str(key), json.dumps(value)))

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default


def state_of(entry: dict) -> str:
    """How one check went. A check that says nothing about it was looked at now, or reused."""
    return entry["state"] if entry.get("state") in STATES else "reused" if entry.get("reused") else "checked"


def covered(name: str, entries: list[dict], failed: str = "") -> dict:
    """One source's part of a review in numbers: what was expected of it and what became of each check."""
    made = {"source": name, "expected": len(entries)} | {state: sum(state_of(one) == state for one in entries) for state in STATES}
    if failed:
        made |= {"expected": max(1, len(entries)), "failed": max(1, made["failed"])}
    made["reasons"] = ([failed] if failed else []) + [one["what"][:160] for one in entries
                                                      if state_of(one) in ("skipped", "incomplete", "failed")][:6]
    made["complete"] = not (made["skipped"] or made["incomplete"] or made["failed"])
    return made


def work(scope: dict, checks: list) -> dict:
    """Asks each source in turn, until scope["stop"] says no. A source that breaks is noted and the others go
    on. Returns {"by": [(name, findings)], "checked", "rejected", "evidence", "coverage"}; nothing is kept here.
    scope["note"](kind, payload, add), when given, gets a line for the run's receipt per source."""
    result = {"by": [], "checked": [], "rejected": 0, "evidence": "runtime", "coverage": []}
    note = scope.get("note") or (lambda kind, payload, add=None: None)
    for name, review in checks:
        if scope["stop"]():
            result["coverage"].append(covered(name, [], "The review had to stop before this check.") | {"failed": 0, "incomplete": 1})
            continue
        scope["found"] = [one for _, good in result["by"] for one in good]  # what the checks before this one found
        scope["gaps"] = [one | {"kind": "code" if one["check"].count(".") else "ui"} for one in result["checked"]
                         if state_of(one) in ("skipped", "incomplete")]
        began = clock.monotonic()
        note("source_started", {"source": name})
        try:
            answer = review(scope)
        except Exception as error:  # noqa: BLE001 - one broken check doesn't end the review
            what = f"This check failed ({type(error).__name__})"
            result["checked"].append({"check": name, "what": what, "reused": False, "state": "failed"})
            result["coverage"].append(covered(name, [], what))
            note("source_finished", {"source": name, "result": "failed"}, {"worker_ms": round((clock.monotonic() - began) * 1000)})
            continue
        given = answer.get("findings", []) if isinstance(answer, dict) else []
        good = [one for one in given if manifest.fits(one)]
        result["rejected"] += len(given) - len(good)
        result["by"].append((name, good))
        entries = [one for one in (answer.get("checked", []) if isinstance(answer, dict) else [])
                   if isinstance(one, dict) and {"check", "what", "reused"} <= set(one)]
        result["checked"] += entries
        part = covered(name, entries)
        result["coverage"].append(part)
        note("source_finished", {"source": name, "result": "complete" if part["complete"] else "partial",
                                 **{state: part[state] for state in STATES}, "found": len(good)},
             {"worker_ms": round((clock.monotonic() - began) * 1000), "files_inspected": int(answer.get("files", 0)) if isinstance(answer, dict) else 0,
              "journeys": int(answer.get("journeys", 0)) if isinstance(answer, dict) else 0})
    return result


def keep(store, scan: str, now: float, area: str, result: dict, built: list | None) -> tuple[int, int]:
    """Writes a finished review's findings: (how many, how many of them new). A source that looked at
    everything replaces what it said before, so a finding that is gone goes. One that skipped a check, had
    to stop or broke removes nothing: what it found before stays, marked stale since now. built: the findings
    that came with the app (build evidence), None when the source itself was looked at or no manifest is usable."""
    earlier = {key: (found, first) for key, found, first in store.execute("SELECT fingerprint, found, scan FROM findings")}
    before = set(earlier)
    whole = {part["source"] for part in result.get("coverage", []) if part["complete"]}
    groups = [(name, "runtime", good, name in whole or "coverage" not in result) for name, good in result["by"]]
    if area == "all":
        groups.append(("build", "build", built or [], built is not None))
    found = set()
    for name, evidence, good, complete in groups:
        if area == "all" and complete:
            store.execute("DELETE FROM findings WHERE source=?", (name,))
        for one in good:
            if one["fingerprint"] in found:
                continue
            found.add(one["fingerprint"])
            first = earlier.get(one["fingerprint"], (now, scan))
            store.execute("INSERT OR REPLACE INTO findings VALUES (?,?,?,?,?)",
                          (one["fingerprint"], name, first[0], first[1],
                           json.dumps(one | {"evidence_kind": evidence})))
        if area == "all" and not complete:
            for key, body in store.execute("SELECT fingerprint, body FROM findings WHERE source=?", (name,)).fetchall():
                if key not in found and "stale" not in json.loads(body):
                    store.execute("UPDATE findings SET body=? WHERE fingerprint=?", (json.dumps(json.loads(body) | {"stale": now}), key))
    return len(found), len(found - before)


def finish(store, scan: str, now: float, kind: str, area: str, build_id: str, result: dict, counts: tuple[int, int]) -> str:
    """The review got to its end: "done", or "incomplete" when a check broke or it had to stop on the way."""
    at = state(store)
    coverage = result.get("coverage", [])
    outcome = "incomplete" if any(part["failed"] or part["incomplete"] for part in coverage) else "done"
    store.execute("UPDATE review_runs SET ended=?, outcome=?, found=?, new=?, rejected=?, checked=?, evidence=?, coverage=?, "
                  "complete=? WHERE scan=?",
                  (now, outcome, counts[0], counts[1], result["rejected"], json.dumps(result["checked"]), result["evidence"],
                   json.dumps(coverage), int(all(part["complete"] for part in coverage)), scan))
    change(store, stage="idle", lease=None, lease_until=None, done=now, idle=now, build=build_id, retry=None, why="",
           waiting="", wanted_at=None, due=next_weekly(now) if at["auto"] else None,
           area=at["area"] + 1 if kind == "idle" else at["area"])
    store.execute("DELETE FROM review_runs WHERE scan NOT IN (SELECT scan FROM review_runs ORDER BY started DESC LIMIT ?)",
                  (RUNS_KEPT,))
    return outcome


def cut(store, scan: str, now: float, why: str, waiting: str, build_id: str, again: bool = True):
    """A review that didn't finish: nothing of it is kept. One the owner stopped isn't tried again before
    the next week; any other is tried once more: after a few minutes, or as soon as it is quiet when the owner
    asked for it. again=False: it broke, or Growth was switched off, so what was asked isn't asked again."""
    stopped = why == STOPPED
    again = again and state(store)["stopped"] != scan
    store.execute("UPDATE review_runs SET ended=?, outcome=?, why=? WHERE scan=?",
                  (now, "stopped" if stopped else "interrupted", why, scan))
    change(store, stage="idle", lease=None, lease_until=None, why=why, waiting="" if stopped else waiting,
           retry=next_weekly(now) if stopped else now + RETRY_SECS, stopped=None,
           **({"build": build_id} if stopped else wanted_again(store, scan) if again else {}))


def waiting_words(reason: str) -> str:
    return "Waiting for the PC" if reason in PC_REASONS else "Waiting for a quiet moment"


def last_run(store, ended: bool = True) -> dict | None:
    """The newest review that got to its end (ENDED), or the newest of any kind."""
    row = store.execute(f"SELECT {', '.join(RUN)} FROM review_runs" + (" WHERE outcome IN ('done', 'incomplete')" if ended else "") +
                        " ORDER BY started DESC LIMIT 1").fetchone()
    if not row:
        return None
    run = dict(zip(RUN, row, strict=True))
    run["checked"] = json.loads(run["checked"] or "[]")
    run["coverage"] = json.loads(run["coverage"] or "[]")
    return run


def coverage_words(run: dict | None) -> str:
    """What the last review looked at, each kind apart: "12 checked now, 3 reused, 4 skipped"."""
    if not run or not run["coverage"]:
        return ""
    names = {"checked": "checked now", "reused": "unchanged, reused", "build": "from the build", "skipped": "skipped",
             "incomplete": "not finished", "failed": "failed"}
    counts = {state: sum(part[state] for part in run["coverage"]) for state in STATES}
    return ", ".join(f"{counts[state]} {names[state]}" for state in STATES if counts[state])


def findings(store, hidden) -> list[dict]:
    """What is open now, the newest first. hidden(key): the owner said Later or Never."""
    newest = (last_run(store) or {}).get("scan")
    rows = store.execute("SELECT fingerprint, found, scan, body FROM findings ORDER BY found DESC, fingerprint").fetchall()
    return [json.loads(body) | {"key": key, "found": found, "new": scan == newest}
            for key, found, scan, body in rows if not hidden(key)]


def status(at: dict, last: dict | None, shown: list[dict], private: bool = False) -> str:
    """One plain line about the reviews. What a review can see (build evidence only, another source
    version) is said apart, in the coverage."""
    if private:
        return "Paused in Private"
    if at["stage"] != "idle":
        return "Reviewing now"
    if at["waiting"]:
        return at["waiting"]
    if not at["auto"] and not last:
        return "Reviews are off"
    if not last:
        return "Review scheduled"
    new = sum(one["new"] for one in shown)
    if new:
        return f"{new} new issue{'s' if new != 1 else ''}"
    if shown:
        return f"{len(shown)} open issue{'s' if len(shown) != 1 else ''}"
    whole = last.get("complete") in (1, None) and last["outcome"] == "done"
    return "No new issues" if whole else "No new issues in what could be checked"

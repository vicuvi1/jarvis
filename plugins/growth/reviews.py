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

The watcher (watcher.py) decides when and whether; this file is the bookkeeping, with the time handed in.
"""
import json
import secrets
from datetime import datetime, time, timedelta

from plugins.growth import manifest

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

# A later brief puts a reviewer that asks a model here: (name, review). It is asked only after the watcher's
# permit (the owner's choice and the money held first), never by this file alone.
ai_source = None


def sources() -> list:
    """The local checks, as (name, review(scope)). The ones that aren't there yet are left out."""
    found = []
    for name in ("code_review", "ui_review"):
        try:
            module = __import__(f"plugins.growth.{name}", fromlist=["review"])
        except ImportError:
            continue
        found.append((name.removesuffix("_review"), module.review))
    return found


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


STATE = ("auto", "due", "done", "stage", "scan", "input", "retry", "why", "waiting", "lease", "lease_until", "area",
         "build", "asked", "stopped", "idle", "source")
RUN = ("scan", "started", "ended", "kind", "area", "build", "outcome", "why", "input", "found", "new", "rejected",
       "checked", "evidence")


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
    change(store, auto=int(on), due=next_weekly(now) if on else None, retry=None, waiting="", asked=0)


def tidy(store, now: float) -> dict:
    """Before anything is decided: a review whose lease ran out was cut by a crash or a closed Jarvis and is
    caught up once; times that a wrong clock left far in the future are set right."""
    at = state(store)
    held = at["lease"] and at["lease_until"] and now <= at["lease_until"] <= now + 2 * LEASE_SECS
    if at["stage"] != "idle" and not held:
        store.execute("UPDATE review_runs SET outcome='interrupted', why=?, ended=? WHERE scan=? AND outcome='running'",
                      (CLOSED, now, at["scan"]))
        change(store, stage="idle", lease=None, lease_until=None, why=CLOSED, retry=None)
    behind = at["done"] is not None and at["done"] > now  # the clock went back: wait, never work twice
    if at["auto"] and (at["due"] is None or (at["due"] > now + WEEK + DAY and not behind)):
        change(store, due=next_weekly(now))
    if at["retry"] and at["retry"] > now + WEEK + DAY and not behind:
        change(store, retry=None)
    return state(store)


def wanted(at: dict, now: float, build_id: str) -> tuple[str, str] | None:
    """The one review that is due now, as (kind, area): "now" (the owner asked), "first", "build" (another
    build than the last one reviewed), "weekly" (however many weeks were missed: one), "idle" (the next area)."""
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
    if now - (at["idle"] or at["done"]) >= DAY:
        return "idle", AREAS[at["area"] % len(AREAS)]
    return None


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
    change(store, stage="running", scan=scan, input=identity, why="", waiting="", asked=0, stopped=None)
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


def work(scope: dict, checks: list) -> dict:
    """Asks each source in turn, until scope["stop"] says no. A source that breaks is noted and the others go
    on. Returns {"by": [(name, findings)], "checked", "rejected", "evidence"}; nothing is kept here."""
    result = {"by": [], "checked": [], "rejected": 0, "evidence": "runtime"}
    for name, review in checks:
        if scope["stop"]():
            break
        scope["found"] = [one for _, good in result["by"] for one in good]  # what the checks before this one found
        try:
            answer = review(scope)
        except Exception as error:  # noqa: BLE001 - one broken check doesn't end the review
            result["checked"].append({"check": name, "what": f"This check failed ({type(error).__name__})", "reused": False})
            continue
        given = answer.get("findings", []) if isinstance(answer, dict) else []
        good = [one for one in given if manifest.fits(one)]
        result["rejected"] += len(given) - len(good)
        result["by"].append((name, good))
        result["checked"] += [one for one in (answer.get("checked", []) if isinstance(answer, dict) else [])
                              if isinstance(one, dict) and {"check", "what", "reused"} <= set(one)]
    return result


def keep(store, scan: str, now: float, area: str, result: dict, built: list | None) -> tuple[int, int]:
    """Writes a finished review's findings: (how many, how many of them new). A source that looked at
    everything replaces what it said before, so a finding that is gone goes. built: the findings that came
    with the app (build evidence), None when the source itself was looked at or no manifest is usable."""
    earlier = {key: (found, first) for key, found, first in store.execute("SELECT fingerprint, found, scan FROM findings")}
    before = set(earlier)
    groups = [(name, "runtime", good) for name, good in result["by"]]
    if area == "all":
        groups.append(("build", "build", built or []))
    found = set()
    for name, evidence, good in groups:
        if area == "all":
            store.execute("DELETE FROM findings WHERE source=?", (name,))
        for one in good:
            if one["fingerprint"] in found:
                continue
            found.add(one["fingerprint"])
            first = earlier.get(one["fingerprint"], (now, scan))
            store.execute("INSERT OR REPLACE INTO findings VALUES (?,?,?,?,?)",
                          (one["fingerprint"], name, first[0], first[1],
                           json.dumps(one | {"evidence_kind": evidence})))
    return len(found), len(found - before)


def finish(store, scan: str, now: float, kind: str, area: str, build_id: str, result: dict, counts: tuple[int, int]):
    at = state(store)
    store.execute("UPDATE review_runs SET ended=?, outcome='done', found=?, new=?, rejected=?, checked=?, evidence=? WHERE scan=?",
                  (now, counts[0], counts[1], result["rejected"], json.dumps(result["checked"]), result["evidence"], scan))
    change(store, stage="idle", lease=None, lease_until=None, done=now, idle=now, build=build_id, retry=None, why="",
           waiting="", due=next_weekly(now) if at["auto"] else None,
           area=at["area"] + 1 if kind == "idle" else at["area"])
    store.execute("DELETE FROM review_runs WHERE scan NOT IN (SELECT scan FROM review_runs ORDER BY started DESC LIMIT ?)",
                  (RUNS_KEPT,))


def cut(store, scan: str, now: float, why: str, waiting: str, build_id: str):
    """A review that didn't finish: nothing of it is kept. One the owner stopped isn't tried again before
    the next week; any other is tried once more after a few minutes."""
    stopped = why == STOPPED
    store.execute("UPDATE review_runs SET ended=?, outcome=?, why=? WHERE scan=?",
                  (now, "stopped" if stopped else "interrupted", why, scan))
    change(store, stage="idle", lease=None, lease_until=None, why=why, waiting="" if stopped else waiting,
           retry=next_weekly(now) if stopped else now + RETRY_SECS, stopped=None,
           **({"build": build_id} if stopped else {}))


def waiting_words(reason: str) -> str:
    return "Waiting for the PC" if reason in PC_REASONS else "Waiting for a quiet moment"


def last_run(store, outcome: str | None = "done") -> dict | None:
    row = store.execute(f"SELECT {', '.join(RUN)} FROM review_runs" + (" WHERE outcome=?" if outcome else "") +
                        " ORDER BY started DESC LIMIT 1", (outcome,) if outcome else ()).fetchone()
    if not row:
        return None
    run = dict(zip(RUN, row, strict=True))
    run["checked"] = json.loads(run["checked"] or "[]")
    return run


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
    return f"{len(shown)} open issue{'s' if len(shown) != 1 else ''}" if shown else "No new issues"

"""The planner: the durable queue of Growth's longer jobs, and the rules that say what is due.

The scheduler is what stays; a model is only asked when a job needs one. Nothing here loops over a prompt and
nothing here runs a job: the caller asks `due`, puts the answer in the queue (`enqueue`), takes one job
(`claim`), does it somewhere else and reports back (`finish`). The review queue (reviews.py) keeps its own
lease; this file stands next to it and only borrows its time zone and its Sunday at ten.

What keeps the work from being done twice:
- a job has a key (project, source digest, evidence digest, rules revision, type, period). The same key again
  adds nothing, also after the job finished: unchanged evidence reuses the result;
- a claim has a fence, a number that grows with every claim. Whoever holds an older number can't extend,
  checkpoint or finish the job any more; its late result is only written down (`late`);
- a clock that went back makes the planner wait, and days that were missed are caught up once.

The planner never looks at the PC. The caller hands in `facts` (FACTS has the names) and the time as `now`.
"""
import json
from datetime import datetime, time, timedelta

from plugins.growth import reviews

TYPES = ("changed_files", "quick_check", "coverage", "deep", "watchlist", "exploration", "candidate", "visual")
ORDER = ("changed_files", "deep", "coverage", "watchlist", "quick_check", "exploration")  # what `due` offers, first to last
HEAVY = ("changed_files", "deep", "candidate", "visual")  # only on AC power, idle, nobody talking, with room
VISIBLE = ("visual",)  # shows something on the screen, so the PC must be unlocked
ONLINE = ("watchlist", "exploration")
ONCE_A_PERIOD = ("coverage", "deep", "watchlist")
USES_EVIDENCE = ("deep", "exploration")  # the evidence digest is part of the key only for these
STAGES = ("network", "process", "write", "activation")  # a checkpoint is saved before each of these
OUTCOMES = ("done", "no_change", "blocked", "failed", "rejected", "expired", "deferred", "cancelled")
ATTEMPTS = 3
LEASE_MAX = 3600
RETRY_SECS = 5 * 60  # after a job that was put off
STEP = 5 * 60  # how finely the test run walks through time
LOOK_AHEAD = 8 * reviews.DAY  # how far `next_due` looks: the weekly job is at most a week away
FAR = reviews.WEEK + reviews.DAY  # a time further ahead than this was left by a wrong clock
JOBS_KEPT = 500
CHECKPOINT_CHARS = 4000

RULES = {
    "digest_stable_mins": 10,  # changed files that stayed the same this long are reviewed
    "idle_mins": 15,  # an idle PC gets one quick check
    "coverage_per_day": 1,  # 0 switches the daily coverage job off
    "deep_per_week": 1,  # Sunday 10:00; 0 switches it off
    "watchlist_per_day": 1,  # reading GitHub; 0 switches it off
    "explorations_per_hour": 1,  # with a model, only on new evidence; 0 switches it off
    "active_jobs": 1,
    "external_calls": 1,  # for the caller: this many requests to a service at once
    "job_mins": 10,
    "active_mins_day": 30,
    "artifact_mb": 1024,
    "worker_memory_mb": 2048,
    "cpu_percent": 60,  # a busier PC has no room for a heavy job
    "review_quiet_from": 0, "review_quiet_until": 0,  # hours; the same hour twice = no quiet hours
    "sound_quiet_from": 0, "sound_quiet_until": 0,
}
LIMITS = {
    "digest_stable_mins": (1, 1440), "idle_mins": (1, 1440), "coverage_per_day": (0, 1), "deep_per_week": (0, 1),
    "watchlist_per_day": (0, 1), "explorations_per_hour": (0, 1), "active_jobs": (1, 4), "external_calls": (1, 4),
    "job_mins": (1, 60), "active_mins_day": (0, 1440), "artifact_mb": (16, 102400),
    "worker_memory_mb": (256, 65536), "cpu_percent": (10, 100), "review_quiet_from": (0, 23),
    "review_quiet_until": (0, 23), "sound_quiet_from": (0, 23), "sound_quiet_until": (0, 23),
}
# What the caller knows about the PC. A fact that is missing counts as the careful answer.
FACTS = {
    "project": "jarvis", "source_digest": "", "digest_since": None, "evidence_digest": "", "idle_secs": 0,
    "on_ac": None, "mic": False, "call": False, "locked": False, "online": False, "cpu": 0, "free_memory_mb": 0,
    "free_disk_mb": 0, "new_evidence": False, "coverage": {}, "private": False, "paused_until": None,
    "stopped": False, "active_ms_today": 0,
    # source_watch.py: the fingerprint whose review got to its end ("" = none yet) and which time round the
    # source has this fingerprint (A -> B -> A is the third), so a source that comes back is looked at again
    "reviewed_digest": "", "source_generation": "",
}
JOB = ("id", "key", "type", "project", "source", "evidence", "policy", "period", "target", "why", "status",
       "created", "next_due_utc", "owner", "fence", "claimed", "lease_until", "attempt", "reason", "forced",
       "started", "ended", "outcome", "active_ms", "stage", "checkpoint", "checkpoint_at", "result")


def create(store):
    store.executescript("""
        CREATE TABLE IF NOT EXISTS rules (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER, body TEXT);
        CREATE TABLE IF NOT EXISTS planner (
            id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER, paused_until REAL, stopped INTEGER);
        INSERT OR IGNORE INTO planner (id, paused, stopped) VALUES (1, 0, 0);
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT, type TEXT, project TEXT, source TEXT, evidence TEXT,
            policy INTEGER, period TEXT, target TEXT, why TEXT, status TEXT, created REAL, next_due_utc REAL,
            owner TEXT, fence INTEGER DEFAULT 0, claimed REAL, lease_until REAL, attempt INTEGER DEFAULT 0,
            reason TEXT DEFAULT '', forced INTEGER DEFAULT 0, started REAL, ended REAL, outcome TEXT,
            active_ms INTEGER DEFAULT 0, stage TEXT, checkpoint TEXT, checkpoint_at REAL, result TEXT);
        CREATE INDEX IF NOT EXISTS jobs_by_key ON jobs (key);
        CREATE TABLE IF NOT EXISTS periods (type TEXT PRIMARY KEY, period TEXT, done REAL);
        CREATE TABLE IF NOT EXISTS late (
            id INTEGER PRIMARY KEY AUTOINCREMENT, job_id INTEGER, fence INTEGER, ts REAL, note TEXT);
    """)
    store.execute("INSERT OR IGNORE INTO rules (id, revision, body) VALUES (1, 1, ?)", (json.dumps(RULES),))


def rules(store) -> dict:
    """The rules as they are now: RULES with the owner's changes."""
    return RULES | json.loads(store.execute("SELECT body FROM rules").fetchone()[0])


def revision(store) -> int:
    """Grows with every change of the rules. It is part of a job's key."""
    return store.execute("SELECT revision FROM rules").fetchone()[0]


def set_rules(store, values: dict) -> dict:
    """Changes the rules that are named, after checking each one. Returns all of them."""
    if type(values) is not dict:
        raise ValueError("Give the rules to change by name.")
    for name, value in values.items():
        if name not in LIMITS:
            raise ValueError(f"There is no rule named {name}.")
        low, high = LIMITS[name]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{name} is a whole number from {low} to {high}.")
    before = rules(store)
    after = before | values
    if after != before:
        store.execute("UPDATE rules SET revision=revision+1, body=?", (json.dumps(after),))
    return after


def quiet(rule: dict, now: float, which: str = "review") -> bool:
    """Whether the quiet hours for reviews, or the ones for sound, are on at this time."""
    start, end = rule[f"{which}_quiet_from"], rule[f"{which}_quiet_until"]
    hour = datetime.fromtimestamp(now, reviews.ZONE).hour
    if start == end:
        return False
    return start <= hour < end if start < end else hour >= start or hour < end


def tomorrow(now: float) -> float:
    """The next midnight by the clock on the wall: where "Pause until tomorrow" ends."""
    return _midnight(now, 1)


def _midnight(now: float, days: int = 0) -> float:
    day = datetime.fromtimestamp(now, reviews.ZONE).date() + timedelta(days=days)
    return datetime.combine(day, time(0), tzinfo=reviews.ZONE).timestamp()


def _period(kind: str, now: float) -> str:
    """The stretch of time a job of this type belongs to: a local day, hour or week. "" = none."""
    local = datetime.fromtimestamp(now, reviews.ZONE)
    if kind in ("coverage", "watchlist", "quick_check"):
        return local.date().isoformat()
    if kind == "exploration":
        return local.strftime("%Y-%m-%dT%H")
    if kind == "deep":
        coming = datetime.fromtimestamp(reviews.next_weekly(now), reviews.ZONE).date()
        year, week, _ = (coming - timedelta(days=7)).isocalendar()
        return f"{year}-W{week:02d}"
    return ""


def _key(job: dict) -> str:
    return "|".join(str(job[part]) for part in ("project", "source", "evidence", "policy", "type", "period"))


def _facts(facts) -> dict:
    if type(facts) is not dict:
        raise ValueError("The facts about the PC are missing.")
    return FACTS | facts


def _load(store, now: float, facts: dict) -> dict:
    """Everything `due` needs, read once, so a test run can go on with it in memory."""
    paused, until, stopped = store.execute("SELECT paused, paused_until, stopped FROM planner").fetchone()
    seen = ("type", "key", "period", "status", "created", "source", "evidence")
    rows = store.execute(f"SELECT {', '.join(seen)} FROM jobs WHERE status != 'cancelled'").fetchall()
    return {"rules": rules(store), "revision": revision(store), "paused": bool(paused), "paused_until": until,
            "stopped": bool(stopped), "rows": [dict(zip(seen, row, strict=True)) for row in rows],
            "periods": {kind: (period, done) for kind, period, done in store.execute("SELECT * FROM periods")},
            "active_ms": max(facts["active_ms_today"] or 0, active_today(store, now))}


def _candidates(state: dict, now: float, facts: dict) -> list[dict]:
    """What the rules alone ask for at this time, whether or not it was done already."""
    rule = state["rules"]
    asked = {}
    since = facts["digest_since"]
    if (facts["source_digest"] and facts["source_digest"] != facts["reviewed_digest"] and since is not None
            and now - since >= rule["digest_stable_mins"] * 60):
        asked["changed_files"] = (f"The changed files stayed the same for {rule['digest_stable_mins']} minutes", "")
    if facts["idle_secs"] >= rule["idle_mins"] * 60:
        asked["quick_check"] = (f"The PC has been idle for {rule['idle_mins']} minutes", "")
    if rule["coverage_per_day"] and facts["coverage"]:
        checked = facts["coverage"]
        oldest = min(sorted(checked), key=lambda name: checked[name] or 0)
        when = "was checked longest ago" if checked[oldest] else "has never been checked"
        asked["coverage"] = (f"The daily coverage check: {oldest} {when}", oldest)
    if rule["deep_per_week"]:
        asked["deep"] = ("The weekly comparison and summary (Sunday 10:00)", "")
    if rule["watchlist_per_day"]:
        asked["watchlist"] = ("The daily read of the GitHub watchlist", "")
    if rule["explorations_per_hour"] and facts["new_evidence"]:
        asked["exploration"] = ("There is new evidence to explore", "")
    found = []
    for kind in ORDER:
        if kind in asked:
            job = {"type": kind, "why": asked[kind][0], "project": facts["project"], "source": facts["source_digest"],
                   "evidence": facts["evidence_digest"] if kind in USES_EVIDENCE else "", "policy": state["revision"],
                   "period": str(facts["source_generation"]) if kind == "changed_files" else _period(kind, now),
                   "target": asked[kind][1]}
            found.append(job | {"key": _key(job)})
    return found


def _fresh(state: dict, now: float, job: dict) -> bool:
    """False when this work is in the queue or done already, or when the clock went back and it must wait."""
    kind = job["type"]
    mine = [row for row in state["rows"] if row["type"] == kind]
    if any(now < row["created"] <= now + FAR for row in mine):
        return False
    if any(row["key"] == job["key"] for row in mine):
        return False
    if kind in ONCE_A_PERIOD:
        period, done = state["periods"].get(kind, ("", 0))
        if period == job["period"] or now < done <= now + FAR:
            return False
        if any(row["period"] == job["period"] for row in mine):
            return False
    if kind == "quick_check" and any(row["status"] in ("queued", "claimed") for row in mine):
        return False
    if kind == "exploration":
        same = (job["source"], job["evidence"])
        if any((row["source"], row["evidence"]) == same or now - row["created"] < 3600 for row in mine):
            return False
    return True


def _pause_words(until: float | None, now: float) -> str:
    if until is None:
        return "Paused"
    if _midnight(now, 1) <= until < _midnight(now, 2):
        return "Paused until tomorrow"
    local = datetime.fromtimestamp(until, reviews.ZONE)
    return f"Paused until {local:%H:%M}" if until < _midnight(now, 1) else f"Paused until {local:%Y-%m-%d}"


def _blocked(state: dict, now: float, facts: dict, kind: str) -> str:
    if kind not in TYPES:
        raise ValueError("That is not a kind of Growth job.")
    rule = state["rules"]
    if state["stopped"] or facts["stopped"]:
        return "Stopped"
    if facts["private"]:
        return "Paused in Private"
    if state["paused"] and (state["paused_until"] is None or now < state["paused_until"]):
        return _pause_words(state["paused_until"], now)
    if facts["paused_until"] is not None and now < facts["paused_until"]:
        return _pause_words(facts["paused_until"], now)
    if state["active_ms"] >= rule["active_mins_day"] * 60000:
        return f"Today's {rule['active_mins_day']} active minutes are used"
    if quiet(rule, now, "review"):
        return f"Quiet hours until {rule['review_quiet_until']:02d}:00"
    if kind in ONLINE and not facts["online"]:
        return "Waiting for the internet" if facts["online"] is False else "Can't tell whether the PC is online"
    if kind in VISIBLE and facts["locked"] is not False:
        return "Waiting for the PC to be unlocked" if facts["locked"] else "Can't tell whether the PC is unlocked"
    if kind not in HEAVY:
        return ""
    if facts["call"]:
        return "A call is in progress"
    if facts["mic"]:
        return "The microphone is in use"
    if facts["on_ac"] is not True:
        return "Waiting for AC power"
    if facts["idle_secs"] < rule["idle_mins"] * 60:
        return "Waiting for idle"
    if facts["cpu"] > rule["cpu_percent"]:
        return "The PC is busy"
    if facts["free_memory_mb"] < rule["worker_memory_mb"]:
        return f"Not enough free memory: {rule['worker_memory_mb'] / 1024:g} GB needed"
    if facts["free_disk_mb"] < rule["artifact_mb"]:
        return f"Not enough free disk space: {rule['artifact_mb'] / 1024:g} GB needed"
    return ""


def _due(state: dict, now: float, facts: dict) -> tuple[list, list]:
    """(what may be queued now, what is due but has to wait and why)."""
    ready, held = [], []
    for job in _candidates(state, now, facts):
        if not _fresh(state, now, job):
            continue
        reason = _blocked(state, now, facts, job["type"])
        if reason:
            held.append({"type": job["type"], "key": job["key"], "why": reason})
        else:
            ready.append(job)
    return ready, held


def due(store, now: float, facts: dict) -> list[dict]:
    """The jobs to queue now, the most important first: {"type", "key", "why"} and the parts of the key, ready
    for `enqueue`. Work that is queued or done already, or that has to wait (see `held`), is not in it."""
    facts = _facts(facts)
    return _due(_load(store, now, facts), now, facts)[0]


def held(store, now: float, facts: dict) -> list[dict]:
    """What is due but can't start: {"type", "key", "why"}, with the missing thing in plain words."""
    facts = _facts(facts)
    return _due(_load(store, now, facts), now, facts)[1]


def blocked(store, now: float, facts: dict, job_type: str) -> str:
    """"" when a job of this type may start now, else what it waits for ("Waiting for AC power")."""
    facts = _facts(facts)
    return _blocked(_load(store, now, facts), now, facts, job_type)


def _walk(state: dict, now: float, facts: dict, until: float):
    """Steps through time on the state in memory: (time, what would start, what would wait). What started
    counts as done for the steps after it. Nothing is written."""
    day, at = _midnight(now), now
    while at <= until:
        if _midnight(at) != day:
            day, state["active_ms"] = _midnight(at), 0
        ready, waits = _due(state, at, facts)
        yield at, ready, waits
        for job in ready:
            state["rows"].append({"type": job["type"], "key": job["key"], "period": job["period"], "status": "done",
                                  "created": at, "source": job["source"], "evidence": job["evidence"]})
            state["periods"][job["type"]] = (job["period"], at)
        at += STEP


def _idle_why(state: dict, now: float, facts: dict, waits: list) -> str:
    everything = _blocked(state, now, facts, "quick_check")  # a light job: only what holds all work back
    if everything:
        return everything
    return waits[0]["why"] if waits else "Nothing is due"


def next_due(store, now: float, facts: dict) -> dict:
    """When something could be due next if the PC stays as it is: {"at", "type", "why"}. "at" is None when
    nothing comes within eight days; "why" then says what the planner waits for, and the caller goes idle."""
    facts = _facts(facts)
    state = _load(store, now, facts)
    waits = []
    for at, ready, waits in _walk(state, now, facts, now + LOOK_AHEAD):
        if ready:
            return {"at": at, "type": ready[0]["type"], "why": ready[0]["why"]}
    return {"at": None, "type": "", "why": _idle_why(state, now + LOOK_AHEAD, facts, waits)}


def simulate(store, now: float, facts: dict, hours: int = 24) -> list[dict]:
    """The test run of the scheduler: what would start in the coming hours if these facts stayed as they are,
    as {"at", "type", "why"}. The last line has type "idle" and says why nothing more is due. Writes nothing."""
    if type(hours) is not int or not 1 <= hours <= 24 * 8:
        raise ValueError("A test run covers 1 to 192 hours.")
    facts = _facts(facts)
    state = _load(store, now, facts)
    end = now + hours * 3600
    plan, waits = [], []
    for at, ready, waits in _walk(state, now, facts, end):
        plan += [{"at": at, "type": job["type"], "why": job["why"]} for job in ready]
    return [*plan, {"at": end, "type": "idle", "why": _idle_why(state, end, facts, waits)}]


def _job(row) -> dict:
    job = dict(zip(JOB, row, strict=True))
    for name in ("checkpoint", "result"):
        job[name] = json.loads(job[name]) if job[name] else None
    return job


def _jobs(store, where: str, values: tuple = ()) -> list[dict]:
    return [_job(row) for row in store.execute(f"SELECT {', '.join(JOB)} FROM jobs WHERE {where}", values)]


def one(store, job_id: int) -> dict | None:
    found = _jobs(store, "id=?", (job_id,))
    return found[0] if found else None


def enqueue(store, now: float, job: dict, force: bool = False) -> dict:
    """Puts a job in the queue and returns its row with "reused". The same key again adds nothing and gives
    the row that is there (reused: True), also when it finished: unchanged evidence reuses the result.
    force=True makes a new attempt for the same key and marks it `forced`. That is all it does: whether the
    job may start, be sent or cost money is still decided by `blocked` and by the caller's own checks."""
    if not isinstance(job, dict) or job.get("type") not in TYPES:
        raise ValueError("That is not a kind of Growth job.")
    new = {"project": "jarvis", "source": "", "evidence": "", "policy": revision(store),
           "period": _period(job["type"], now), "target": "", "why": ""} | job
    key = new.get("key") or _key(new)
    added = store.execute(
        "INSERT INTO jobs (key, type, project, source, evidence, policy, period, target, why, status, created, "
        "next_due_utc, forced) SELECT ?,?,?,?,?,?,?,?,?,'queued',?,?,? "
        "WHERE ? OR NOT EXISTS (SELECT 1 FROM jobs WHERE key=? AND status != 'cancelled')",
        (key, new["type"], new["project"], new["source"], new["evidence"], new["policy"], new["period"],
         new["target"], new["why"], now, now, int(bool(force)), int(bool(force)), key))
    found = _jobs(store, "key=? AND status != 'cancelled' ORDER BY id DESC LIMIT 1", (key,))[0]
    return found | {"reused": added.rowcount == 0}


def drop_stale_source(store, now: float, digest: str) -> int:
    """The source changed: a "changed_files" job still waiting for another source is about files that are
    gone. Returns how many were taken out of the queue."""
    gone = store.execute("UPDATE jobs SET status='cancelled', outcome='cancelled', ended=?, reason=? "
                         "WHERE status='queued' AND type='changed_files' AND source != ?",
                         (now, "The source changed before this started.", digest))
    return gone.rowcount


def catch_up(store, now: float, facts: dict | None = None) -> list[dict]:
    """After days asleep or a changed clock: the jobs still waiting from earlier days, hours or weeks become
    one job per type for the period that is now, which looks at today's inputs. Returns what was missed, as
    {"type", "missed", "period"}. Work that was never queued needs nothing: `due` asks for it once."""
    found = []
    for kind in TYPES:
        period = _period(kind, now)
        stale = _jobs(store, "type=? AND status='queued' AND period != '' AND period < ? ORDER BY id", (kind, period))
        if not stale:
            continue
        there = store.execute("SELECT 1 FROM jobs WHERE type=? AND period=? AND status != 'cancelled'",
                              (kind, period)).fetchone()
        for old in stale if there else stale[:-1]:
            store.execute("UPDATE jobs SET status='expired', outcome='expired', ended=?, reason='missed' "
                          "WHERE id=? AND status='queued'", (now, old["id"]))
        if not there:
            kept = stale[-1] | {"period": period}
            if facts is not None:
                kept |= {"source": _facts(facts)["source_digest"],
                         "evidence": _facts(facts)["evidence_digest"] if kind in USES_EVIDENCE else ""}
            store.execute("UPDATE jobs SET period=?, source=?, evidence=?, key=?, next_due_utc=?, reason=? "
                          "WHERE id=? AND status='queued'",
                          (period, kept["source"], kept["evidence"], _key(kept), now,
                           f"catch-up for {len(stale)} missed", kept["id"]))
        found.append({"type": kind, "missed": len(stale), "period": period})
    return found


def _controls(store, now: float) -> str:
    """Why no job may be taken now, from what the owner set here: "" or "stopped" / "paused"."""
    paused, until, stopped = store.execute("SELECT paused, paused_until, stopped FROM planner").fetchone()
    if stopped:
        return "stopped"
    return "paused" if paused and (until is None or now < until) else ""


def claim(store, owner: str, now: float, lease: float = 120, only=None) -> dict | None:
    """Takes the oldest waiting job for this owner: {"job", "fence"}, or None. Only while fewer jobs are
    claimed than the rules allow, never while stopped or paused, and never a job "from the future" (the
    clock went back). only: the types the caller found may start now. Two callers at once get different
    jobs, or one of them gets None."""
    if not owner:
        raise ValueError("A claim needs to say who takes the job.")
    if type(lease) not in (int, float) or not 0 < lease <= LEASE_MAX:
        raise ValueError("A lease lasts from 1 second to 1 hour.")
    expire(store, now)
    kinds = TYPES if only is None else tuple(only)
    if _controls(store, now) or not kinds:
        return None
    rule = rules(store)
    taken = store.execute(
        "UPDATE jobs SET status='claimed', owner=?, fence=fence+1, claimed=?, lease_until=?, "
        "started=COALESCE(started, ?) WHERE id = (SELECT id FROM jobs WHERE status='queued' AND created <= ? "
        f"AND COALESCE(next_due_utc, 0) <= ? AND type IN ({', '.join('?' * len(kinds))}) ORDER BY created, id "
        "LIMIT 1) AND status='queued' AND (SELECT COUNT(*) FROM jobs WHERE status='claimed') < ? "
        "RETURNING id, fence",
        (owner, now, now + min(lease, rule["job_mins"] * 60), now, now, now, *kinds, rule["active_jobs"])).fetchone()
    if not taken:
        return None
    return {"job": one(store, taken[0]), "fence": taken[1]}


def current(store, job_id: int, fence: int) -> bool:
    """True only for the newest claim of a job that is still claimed. Ask before every result, notification
    and commit."""
    return bool(store.execute("SELECT 1 FROM jobs WHERE id=? AND fence=? AND status='claimed'",
                              (job_id, fence)).fetchone())


def heartbeat(store, job_id: int, fence: int, now: float, lease: float = 120) -> bool:
    """Extends the lease of the current claim, at most to the longest time a job may take. It changes
    nothing else: no permit, hold or limit gets longer by it. False for an older fence or a job over time."""
    if type(lease) not in (int, float) or not 0 < lease <= LEASE_MAX:
        raise ValueError("A lease lasts from 1 second to 1 hour.")
    longest = rules(store)["job_mins"] * 60
    kept = store.execute("UPDATE jobs SET lease_until=MIN(?, claimed + ?) WHERE id=? AND fence=? "
                         "AND status='claimed' AND ? < claimed + ?",
                         (now + lease, longest, job_id, fence, now, longest))
    return kept.rowcount == 1


def expire(store, now: float) -> list[dict]:
    """Jobs whose lease ran out (a crash, a closed Jarvis, a job over its time) go back to the queue with one
    more attempt and the reason; after three attempts they have failed. Returns them as they are now."""
    longest = rules(store)["job_mins"] * 60
    back = []
    for old in _jobs(store, "status='claimed' AND (lease_until < ? OR lease_until > ?)", (now, now + 2 * LEASE_MAX)):
        attempt = old["attempt"] + 1
        failed = attempt >= ATTEMPTS
        over = old["lease_until"] - old["claimed"] >= longest
        reason = f"took longer than {longest // 60} minutes" if over else "interrupted"
        spent = int(max(0, min(now, old["lease_until"]) - old["claimed"]) * 1000)
        changed = store.execute(
            "UPDATE jobs SET status=?, outcome=?, ended=?, attempt=?, reason=?, owner=NULL, lease_until=NULL, "
            "next_due_utc=?, active_ms=active_ms+? WHERE id=? AND fence=? AND status='claimed'",
            ("failed" if failed else "queued", "failed" if failed else None, now if failed else None, attempt,
             reason, now, spent, old["id"], old["fence"]))
        if changed.rowcount == 1:
            back.append(one(store, old["id"]))
    return back


def checkpoint(store, job_id: int, fence: int, stage: str, data, now: float) -> bool:
    """Saves where a job is, before it talks to the network, starts a process, writes or activates
    (STAGES), so the next attempt can go on from there. False for an older fence: nothing is saved."""
    if stage not in STAGES:
        raise ValueError(f"A checkpoint is saved before one of these: {', '.join(STAGES)}.")
    try:
        text = json.dumps(data)
    except (TypeError, ValueError):
        raise ValueError("A checkpoint is plain data.") from None
    if len(text) > CHECKPOINT_CHARS:
        raise ValueError(f"A checkpoint is small: at most {CHECKPOINT_CHARS} characters.")
    saved = store.execute("UPDATE jobs SET stage=?, checkpoint=?, checkpoint_at=? WHERE id=? AND fence=? "
                          "AND status='claimed'", (stage, text, now, job_id, fence))
    return saved.rowcount == 1


def finish(store, job_id: int, fence: int, now: float, outcome: str, active_ms: int, result=None) -> bool:
    """Reports how the current claim ended (OUTCOMES). "deferred" puts the job back in the queue for a few
    minutes later; every other outcome ends it. False for an older fence: the job stays as it is, and the
    one who came late writes its note with `late`."""
    if outcome not in OUTCOMES:
        raise ValueError(f"A job ends as one of these: {', '.join(OUTCOMES)}.")
    if type(active_ms) is not int or active_ms < 0:
        raise ValueError("The active time is a whole number of milliseconds.")
    try:
        text = json.dumps(result)
    except (TypeError, ValueError):
        raise ValueError("A result is plain data.") from None
    again = outcome == "deferred"
    why = str(result.get("why") or "")[:200] if isinstance(result, dict) else ""
    ended = store.execute(
        "UPDATE jobs SET status=?, outcome=?, ended=?, active_ms=active_ms+?, result=?, owner=NULL, "
        "lease_until=NULL, reason=?, next_due_utc=? WHERE id=? AND fence=? AND status='claimed'",
        ("queued" if again else outcome, outcome, None if again else now, active_ms, text,
         (why or "deferred") if again else why, now + RETRY_SECS if again else None, job_id, fence))
    if ended.rowcount != 1:
        return False
    done = one(store, job_id)
    if outcome in ("done", "no_change") and done["period"]:
        store.execute("INSERT OR REPLACE INTO periods VALUES (?, ?, ?)", (done["type"], done["period"], now))
    store.execute("DELETE FROM jobs WHERE status NOT IN ('queued', 'claimed') AND id NOT IN "
                  "(SELECT id FROM jobs ORDER BY id DESC LIMIT ?)", (JOBS_KEPT,))
    return True


def late(store, job_id: int, fence: int, now: float, note: str) -> bool:
    """A result that came after its claim was taken over. It is only written down, so its sender can settle
    its own bill; the job and whoever works on it now are never touched."""
    store.execute("INSERT INTO late (job_id, fence, ts, note) VALUES (?, ?, ?, ?)", (job_id, fence, now, str(note)[:500]))
    return True


def late_notes(store, job_id: int) -> list[dict]:
    rows = store.execute("SELECT fence, ts, note FROM late WHERE job_id=? ORDER BY id", (job_id,))
    return [{"fence": fence, "ts": ts, "note": note} for fence, ts, note in rows]


def pause(store, now: float, until: float | None):
    """No new job starts until that time (None: until `resume`). A job that runs may reach its next
    checkpoint and finish; nothing is cancelled."""
    if until is not None and (type(until) not in (int, float) or until <= now):
        raise ValueError("Choose a time that is still to come.")
    store.execute("UPDATE planner SET paused=1, paused_until=?", (until,))


def resume(store):
    """Ends a pause and a stop."""
    store.execute("UPDATE planner SET paused=0, paused_until=NULL, stopped=0")


def _cancel_queued(store, now: float, reason: str) -> list[dict]:
    store.execute("UPDATE jobs SET status='cancelled', outcome='cancelled', ended=?, reason=? WHERE status='queued'",
                  (now, reason))
    return _jobs(store, "status='claimed' ORDER BY id")


def stop(store, now: float) -> list[dict]:
    """Stop: what waits is cancelled and nothing new is taken until `resume`. Returns the claimed jobs: the
    caller must end those and report them with `finish`."""
    store.execute("UPDATE planner SET stopped=1")
    return _cancel_queued(store, now, "stopped")


def private_on(store, now: float) -> list[dict]:
    """Private chat began: every job reads, sends or keeps something, so what waits is cancelled and the
    claimed jobs are returned for the caller to end. While facts say private, nothing new is due."""
    return _cancel_queued(store, now, "private")


def active_today(store, now: float) -> int:
    """The milliseconds jobs were at work since local midnight: the finished ones and the one running."""
    start = _midnight(now)
    spent = store.execute("SELECT COALESCE(SUM(active_ms), 0) FROM jobs WHERE COALESCE(ended, claimed) >= ?",
                          (start,)).fetchone()[0]
    for (claimed,) in store.execute("SELECT claimed FROM jobs WHERE status='claimed'"):
        spent += int(max(0, now - max(claimed, start)) * 1000)
    return spent


def counts(store) -> dict:
    """How many jobs are in each state, for the window."""
    found = dict.fromkeys(("queued", "claimed", *(one for one in OUTCOMES if one != "deferred")), 0)
    return found | dict(store.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status"))


def listing(store, limit: int = 50) -> list[dict]:
    """The jobs, the newest first."""
    return _jobs(store, "1 ORDER BY id DESC LIMIT ?", (limit,))

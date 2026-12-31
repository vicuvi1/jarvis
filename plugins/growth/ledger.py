"""Growth's receipts: what each run did, in order, and what each attempt to reach a model cost.

Who owns which row. Growth's own store has everything here: `runs` (one per scan or job, also one that
was deferred, cancelled, changed nothing or failed), `run_events` (append-only, numbered per run),
`model_attempts` (one per transmission), `notices` (what the room shows as new) and `audit` (what the
owner set by hand). The main database only gets one `usage` row per charged attempt, written by
purse.py under the attempt's id. Money is whole millionths of a dollar; times are UTC seconds, grouped
by the PC's own time zone when shown.

Empty means "not reported": a count nobody gave is never a zero, and totals add up known fields only.
Nothing a model wrote, no prompt, header or console text is kept: payloads are short plain values.
"""
import csv
import io
import json
import secrets
import threading
from datetime import UTC, datetime, timedelta

from plugins.growth import handoff

VERSION = 1  # of an event's payload
WORKING = ("claimed", "inspecting", "preparing", "evaluating")
LIVE = ("queued", *WORKING, "proposed", "awaiting_approval", "policy_eligible", "staged", "active_pending_health")
ENDS = ("done", "no_change", "incomplete", "verified", "reverted", "blocked", "failed", "rejected", "expired",
        "deferred", "cancelled", "interrupted")
ANY_END = ("blocked", "failed", "expired", "deferred", "cancelled", "interrupted")
NEXT = {
    "": ("queued",),
    "queued": ("claimed",),
    "claimed": ("inspecting",),
    "inspecting": ("proposed", "done", "no_change", "incomplete"),
    "proposed": ("preparing", "rejected"),
    "preparing": ("evaluating", "rejected"),
    "evaluating": ("awaiting_approval", "policy_eligible", "rejected", "no_change"),
    "awaiting_approval": ("staged", "rejected", "done"),  # done: the owner took it as a patch to apply by hand
    "policy_eligible": ("staged", "rejected"),
    "staged": ("active_pending_health",),
    "active_pending_health": ("verified", "reverted"),
}
NOTES = ("source_started", "source_finished", "attempt_sent", "attempt_settled", "read", "write", "check_finished",
         "note", "late_result")
AFTER_THE_END = ("attempt_settled", "late_result")  # a late answer may settle its own bill, nothing else
COUNTERS = ("active_ms", "queued_ms", "paused_ms", "human_wait_ms", "blocked_ms", "sleep_ms", "unknown_ms",
            "worker_ms", "model_ms", "files_inspected", "files_changed", "added", "removed", "journeys", "actions")
TOLD = ("verified", "reverted", "awaiting_approval", "failed", "incomplete", "blocked", "rejected")
WORDS = {
    "queued": "Asked for", "claimed": "Taken up", "inspecting": "Started looking", "source_started": "Started a check",
    "source_finished": "Finished a check", "attempt_sent": "Sent a request to a model",
    "attempt_settled": "A request's cost is known", "read": "Read approved files", "write": "Wrote a file",
    "check_finished": "Finished a test", "note": "Noted", "late_result": "A late answer arrived and was not used",
    "proposed": "Proposed a change", "preparing": "Preparing a candidate", "evaluating": "Testing the candidate",
    "awaiting_approval": "Waiting for your decision", "policy_eligible": "Allowed by your rule", "staged": "Staged",
    "active_pending_health": "Switched on, health check pending", "verified": "Verified", "reverted": "Reverted",
    "done": "Finished", "no_change": "Finished: nothing changed", "incomplete": "Finished, but not everything was checked",
    "blocked": "Blocked", "failed": "Failed", "rejected": "Rejected", "expired": "Expired", "deferred": "Put off",
    "cancelled": "Cancelled", "interrupted": "Interrupted"}
NEVER_KEPT = ("prompt", "thinking", "reasoning", "header", "authorization", "cookie", "console", "transcript", "secret",
              "password", "api_key")
STALE_SECS = 300  # a working run without a sign of life for this long was cut off
PERIODS = ("today", "yesterday", "week", "last_week", "month", "last_month", "all")
GROUPS = {"provider": "account", "model": "model", "role": "role", "build": "build"}
ZONE = None  # the PC's own time zone; tests name one
lock = threading.RLock()


class Invalid(ValueError):
    """An event that can't follow the run's last one."""


def create(store):
    store.executescript(f"""
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY, scan TEXT, kind TEXT, area TEXT, build TEXT, state TEXT, outcome TEXT, why TEXT,
            requested REAL, claimed REAL, started REAL, finished REAL, heartbeat REAL, seq INTEGER DEFAULT 0,
            {", ".join(f"{name} INTEGER DEFAULT 0" for name in COUNTERS)});
        CREATE TABLE IF NOT EXISTS run_events (
            run_id TEXT, seq INTEGER, operation_id TEXT, kind TEXT, utc REAL, elapsed_ms INTEGER,
            payload_version INTEGER, payload TEXT, UNIQUE(run_id, seq), UNIQUE(operation_id, kind));
        CREATE TABLE IF NOT EXISTS model_attempts (
            attempt_id TEXT PRIMARY KEY, run_id TEXT, parent TEXT, role TEXT, account TEXT, requested_model TEXT,
            model TEXT, runner TEXT, runner_version TEXT, quota TEXT, state TEXT, input INTEGER, output INTEGER,
            cache_read INTEGER, cache_write INTEGER, reasoning INTEGER, cache_in_input INTEGER, reasoning_in_output INTEGER,
            token_source TEXT, ref TEXT, currency TEXT, held INTEGER, price TEXT, cash INTEGER, charge_source TEXT,
            retry TEXT, started REAL, ended REAL, latency_ms INTEGER);
        CREATE TABLE IF NOT EXISTS notices (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, seq INTEGER, kind TEXT, utc REAL, words TEXT);
        CREATE TABLE IF NOT EXISTS seen (id INTEGER PRIMARY KEY CHECK(id=1), notice INTEGER);
        INSERT OR IGNORE INTO seen VALUES (1, 0);
        CREATE TABLE IF NOT EXISTS audit (utc REAL, what TEXT, about TEXT, before TEXT, after TEXT, who TEXT);
    """)


def safe(value, depth=0):
    """A payload as it may be kept: short plain values, nothing shaped like a key or a path of this PC,
    and no field that could hold a prompt, a header or what a model thought."""
    if isinstance(value, dict) and depth < 3:
        return {str(key)[:40]: safe(one, depth + 1) for key, one in list(value.items())[:24]
                if not any(word in str(key).lower() for word in NEVER_KEPT)}
    if isinstance(value, list | tuple) and depth < 3:
        return [safe(one, depth + 1) for one in value[:24]]
    if value is None or type(value) in (bool, int, float):
        return value
    return handoff.clean(value)[:300]


def open_run(store, now: float, kind: str, area: str = "all", build: str = "", scan: str = "", run_id: str | None = None,
             requested: float | None = None) -> str:
    """A new run, asked for at `requested` (when it became due; now if nobody waited)."""
    run_id = run_id or "g" + secrets.token_hex(6)
    store.execute("INSERT INTO runs (run_id, scan, kind, area, build, state, requested, heartbeat) VALUES (?,?,?,?,?,'',?,?)",
                  (run_id, scan, kind, area, build, min(requested or now, now), now))
    append(store, run_id, "queued", now, elapsed_ms=0)
    return run_id


def append(store, run_id: str, kind: str, now: float, payload=None, operation: str | None = None,
           elapsed_ms: int | None = None, add: dict | None = None) -> dict:
    """One event, the run's row and the room's notice in one transaction. The same operation and kind a
    second time changes nothing and gives the first event's number back."""
    payload = safe(payload or {})
    if add:
        payload["add"] = {name: int(amount) for name, amount in add.items() if name in COUNTERS and amount}
    operation = operation or (f"{run_id}-{kind}" if kind not in NOTES else f"{run_id}-{secrets.token_hex(4)}")
    with lock:
        again = store.execute("SELECT seq FROM run_events WHERE operation_id=? AND kind=?", (operation, kind)).fetchone()
        if again:
            return {"seq": again[0], "repeat": True}
        run = store.execute("SELECT state, seq, requested FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if not run:
            raise Invalid("That run is not known.")
        state, seq, requested = run
        moves = kind not in NOTES
        if moves and kind not in NEXT.get(state, ()) and not (state in LIVE and kind in ANY_END):
            raise Invalid(f"“{kind}” can't follow “{state or 'nothing'}”.")
        if not moves and state not in LIVE and kind not in AFTER_THE_END:
            raise Invalid(f"The run is over ({state}).")
        elapsed = max(0, round((now - requested) * 1000)) if elapsed_ms is None else int(elapsed_ms)
        store.execute("BEGIN IMMEDIATE")
        try:
            store.execute("INSERT INTO run_events VALUES (?,?,?,?,?,?,?,?)",
                          (run_id, seq + 1, operation, kind, now, elapsed, VERSION, json.dumps(payload, sort_keys=True)))
            _project(store, run_id, kind, now, payload, seq + 1)
            if kind in TOLD or payload.get("tell"):
                store.execute("INSERT INTO notices (run_id, seq, kind, utc, words) VALUES (?,?,?,?,?)",
                              (run_id, seq + 1, kind, now, str(payload.get("tell") or payload.get("why") or WORDS[kind])[:200]))
            store.execute("COMMIT")
        except Exception:
            store.execute("ROLLBACK")
            raise
    return {"seq": seq + 1, "repeat": False}


def _project(store, run_id, kind, now, payload, seq):
    """The run's row after this event. Everything here can be worked out again from the events (rebuild)."""
    sets = {"seq": seq, "heartbeat": now}
    if kind not in NOTES:
        sets["state"] = kind
    if kind == "claimed":
        sets["claimed"] = now
    if kind == "inspecting":
        sets["started"] = now
    if kind in ENDS:
        sets |= {"finished": now, "outcome": kind, "why": str(payload.get("why", ""))[:300]}
    store.execute(f"UPDATE runs SET {', '.join(f'{name}=?' for name in sets)} WHERE run_id=?", (*sets.values(), run_id))
    for name, amount in payload.get("add", {}).items():
        store.execute(f"UPDATE runs SET {name}={name}+? WHERE run_id=?", (amount, run_id))


def rebuild(store, run_id: str) -> dict:
    """The run's row worked out from its events alone, to compare with what is kept."""
    made = dict.fromkeys(COUNTERS, 0) | {"state": "", "outcome": None, "seq": 0}
    for seq, kind, payload in store.execute("SELECT seq, kind, payload FROM run_events WHERE run_id=? ORDER BY seq", (run_id,)):
        made["seq"] = seq
        if kind not in NOTES:
            made["state"] = kind
        if kind in ENDS:
            made["outcome"] = kind
        for name, amount in json.loads(payload).get("add", {}).items():
            made[name] += amount
    return made


def beat(store, run_id: str, now: float):
    """A sign of life. No event: a thousand of them would say nothing."""
    store.execute("UPDATE runs SET heartbeat=? WHERE run_id=?", (now, run_id))


def cut_off(store, now: float, before: float | None = None) -> int:
    """After a start: runs that were working and gave no sign of life since. What happened between the last
    sign and now is not known, and is written down as that, never as work. before: only runs asked for
    earlier than this, the ones that can't be this start's own."""
    stale = store.execute(f"SELECT run_id, heartbeat FROM runs WHERE state IN ({', '.join('?' * len(WORKING))}) AND heartbeat < ? AND requested <= ?",
                          (*WORKING, now - STALE_SECS, now if before is None else before)).fetchall()
    for run_id, heartbeat in stale:
        append(store, run_id, "interrupted", now, {"why": "Jarvis was closed or the PC slept in the middle."},
               add={"unknown_ms": round((now - heartbeat) * 1000)})
    return len(stale)


# Attempts: one row per transmission to a model


def counts(usage, shape: str = "openai") -> dict:
    """A service's own token counts as this ledger keeps them. A count that isn't a whole number from 0
    on is not reported; a cached or reasoning part that the service already counted inside its input or
    output is marked so, and never added a second time."""
    def whole(value):
        return value if type(value) is int and value >= 0 else None

    usage = usage if isinstance(usage, dict) else {}
    details_in = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
    details_out = usage.get("completion_tokens_details") if isinstance(usage.get("completion_tokens_details"), dict) else {}
    made = {"input": whole(usage.get("prompt_tokens")), "output": whole(usage.get("completion_tokens")),
            "cache_read": whole(details_in.get("cached_tokens")), "cache_write": whole(details_in.get("cache_write_tokens")),
            "reasoning": whole(details_out.get("reasoning_tokens")), "cache_in_input": 1, "reasoning_in_output": 1}
    known = (made["input"] is not None) + (made["output"] is not None)
    return made | {"token_source": ("missing", "partial", "reported")[known]}


def known_tokens(row: dict) -> int | None:
    """Input and output, plus the cached and reasoning parts only where they were counted apart."""
    parts = [row["input"], row["output"]]
    if not row["cache_in_input"]:
        parts += [row["cache_read"], row["cache_write"]]
    if not row["reasoning_in_output"]:
        parts.append(row["reasoning"])
    known = [part for part in parts if part is not None]
    return sum(known) if known else None


def attempt(store, now: float, run_id: str, role: str, account: str, model: str, runner: str, *, attempt_id: str | None = None,
            parent: str | None = None, runner_version: str = "", quota: str = "paid", held: int = 0, price: str = "listed") -> str:
    """A transmission that is about to happen, with what is held for it. runner "local-rules" is no model."""
    attempt_id = attempt_id or "a" + secrets.token_hex(6)
    store.execute("INSERT INTO model_attempts (attempt_id, run_id, parent, role, account, requested_model, runner, "
                  "runner_version, quota, state, currency, held, price, started) VALUES (?,?,?,?,?,?,?,?,?,'reserved','USD',?,?,?)",
                  (attempt_id, run_id, parent, role, handoff.clean(account)[:80], model[:120], runner, runner_version[:40], quota,
                   int(held), price, now))
    return attempt_id


def sent(store, attempt_id: str, now: float) -> bool:
    return store.execute("UPDATE model_attempts SET state='sent', started=? WHERE attempt_id=? AND state='reserved'",
                         (now, attempt_id)).rowcount == 1


def close(store, attempt_id: str, now: float, state: str, *, usage: dict | None = None, model: str = "", cash: int | None = None,
          charge_source: str = "unknown", retry: str = "", latency_ms: int | None = None, ref: str = "") -> bool:
    """How an attempt ended, once: released or refused (never sent), settled (the cost is known: cash, also
    a proven 0) or unknown (sent, no bill). A second end for the same attempt changes nothing."""
    before = {"released": ("reserved",), "refused": ("reserved",), "settled": ("sent",), "unknown": ("sent",)}[state]
    if state == "settled" and (type(cash) is not int or cash < 0):
        raise Invalid("A settled attempt needs its cost.")
    made = usage or counts(None)
    row = store.execute(
        f"UPDATE model_attempts SET state=?, input=?, output=?, cache_read=?, cache_write=?, reasoning=?, cache_in_input=?, "
        f"reasoning_in_output=?, token_source=?, model=?, cash=?, charge_source=?, retry=?, ended=?, latency_ms=?, ref=? "
        f"WHERE attempt_id=? AND state IN ({', '.join('?' * len(before))})",
        (state, made["input"], made["output"], made["cache_read"], made["cache_write"], made["reasoning"],
         made["cache_in_input"], made["reasoning_in_output"], made["token_source"], model[:120],
         cash if state == "settled" else None, charge_source if state == "settled" else "unknown", retry[:80], now,
         latency_ms, handoff.clean(ref)[:60], attempt_id, *before))
    return row.rowcount == 1


def reconcile(store, now: float, attempt_id: str, cash: int, who: str = "owner") -> bool:
    """The owner says what an attempt of unknown cost was charged. Written down with who said it."""
    if type(cash) is not int or cash < 0:
        raise Invalid("Say the cost as an amount from 0 on.")
    with lock:
        row = store.execute("SELECT run_id, held FROM model_attempts WHERE attempt_id=? AND state='unknown'", (attempt_id,)).fetchone()
        if not row:
            return False
        store.execute("UPDATE model_attempts SET state='settled', cash=?, charge_source=? WHERE attempt_id=?", (cash, who, attempt_id))
        store.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (now, "attempt cost", attempt_id, f"unknown, {row[1]} held", str(cash), who))
        append(store, row[0], "attempt_settled", now, {"attempt": attempt_id, "cash_microusd": cash, "by": who},
               operation=f"{attempt_id}-reconciled")
    return True


ATTEMPT = ("attempt_id", "run_id", "parent", "role", "account", "requested_model", "model", "runner", "runner_version", "quota",
           "state", "input", "output", "cache_read", "cache_write", "reasoning", "cache_in_input", "reasoning_in_output",
           "token_source", "ref", "currency", "held", "price", "cash", "charge_source", "retry", "started", "ended", "latency_ms")


def attempts(store, where: str = "", values: tuple = ()) -> list[dict]:
    rows = store.execute(f"SELECT {', '.join('a.' + name for name in ATTEMPT)}, r.build FROM model_attempts a "
                         f"LEFT JOIN runs r ON r.run_id = a.run_id {where} ORDER BY a.started, a.attempt_id", values)
    return [dict(zip((*ATTEMPT, "build"), row, strict=True)) for row in rows]


def add_up(rows: list[dict]) -> dict:
    """Totals of some attempts: known fields only. `reported` of `attempts` says how complete the counts are."""
    models = [row for row in rows if row["runner"] != "local-rules"]
    tokens = [known_tokens(row) for row in models if row["token_source"] == "reported"]
    return {"attempts": len(models), "reported": len(tokens), "tokens": sum(tokens),
            "cash_microusd": sum(row["cash"] for row in models if row["state"] == "settled" and row["cash"] is not None),
            "unresolved_microusd": sum(row["held"] for row in models if row["state"] == "unknown"),
            "held_microusd": sum(row["held"] for row in models if row["state"] in ("reserved", "sent")),
            "local_checks": len(rows) - len(models)}


def period(now: float, name: str) -> tuple[float, float]:
    """A named range as (from, until) in UTC seconds, cut at the owner's own midnight, Monday and first of the month."""
    if name not in PERIODS:
        raise ValueError("Choose today, yesterday, this week, last week, this month, last month or everything.")
    midnight = datetime.fromtimestamp(now, ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
    monday, first = midnight - timedelta(days=midnight.weekday()), midnight.replace(day=1)
    before = (first - timedelta(days=1)).replace(day=1)
    return {"today": (midnight.timestamp(), now), "yesterday": ((midnight - timedelta(days=1)).timestamp(), midnight.timestamp()),
            "week": (monday.timestamp(), now), "last_week": ((monday - timedelta(days=7)).timestamp(), monday.timestamp()),
            "month": (first.timestamp(), now), "last_month": (before.timestamp(), first.timestamp()), "all": (0.0, now)}[name]


def report(store, now: float, name: str = "month", by: str = "model") -> dict:
    """What a period cost, in all and per account, model, role or build. An attempt whose cost is still
    unknown counts in every period until it is settled, however long ago it was sent."""
    if by not in GROUPS:
        raise ValueError("Group by provider, model, role or build.")
    since, until = period(now, name)
    rows = attempts(store, "WHERE (a.started >= ? AND a.started <= ?) OR a.state = 'unknown'", (since, until))
    groups: dict[str, list] = {}
    for row in rows:
        groups.setdefault(row[GROUPS[by]] or row["requested_model"] or "unknown", []).append(row)
    return {"period": name, "by": by, "since": since, "until": until, "total": add_up(rows),
            "groups": sorted(({"name": key} | add_up(group) for key, group in groups.items()), key=lambda one: one["name"])}


def legacy(db, since: float, until: float) -> dict:
    """Growth rows of the main usage table from before attempts had ids: their dollars are kept as they
    are, and their token counts were never recorded (the zeros in them are not counts)."""
    rows, dollars = db.execute("SELECT COUNT(*), COALESCE(SUM(dollars), 0) FROM usage WHERE source='growth' AND event IS NULL "
                               "AND ts >= ? AND ts <= ?", (since, until)).fetchone()
    return {"rows": rows, "dollars": dollars, "tokens": "not recorded"}


CSV = ("attempt_id", "run_id", "utc", "role", "runner", "account", "requested_model", "model", "state", "input", "output",
       "cache_read", "cache_write", "reasoning", "known_tokens", "token_source", "cash_microusd", "held_microusd",
       "charge_source", "price", "retry", "build")


def export_csv(store, since: float = 0.0, until: float = float("inf")) -> str:
    """Every attempt of a range as text for a spreadsheet: the same numbers the room shows, in millionths
    of a dollar, empty where nothing was reported."""
    out = io.StringIO()
    sheet = csv.writer(out, lineterminator="\n")
    sheet.writerow(CSV)
    for row in attempts(store, "WHERE a.started >= ? AND a.started <= ?", (since, until)):
        row |= {"utc": datetime.fromtimestamp(row["started"], UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "known_tokens": known_tokens(row),
                "cash_microusd": row["cash"], "held_microusd": row["held"]}
        sheet.writerow(["" if row[name] is None else row[name] for name in CSV])
    return out.getvalue()


# What the room reads

RUN = ("run_id", "scan", "kind", "area", "build", "state", "outcome", "why", "requested", "claimed", "started", "finished",
       "heartbeat", "seq", *COUNTERS)


def run(store, run_id: str) -> dict | None:
    row = store.execute(f"SELECT {', '.join(RUN)} FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if not row:
        return None
    made = dict(zip(RUN, row, strict=True))
    end = made["finished"] or made["heartbeat"]
    return made | {"elapsed_ms": max(0, round((end - made["requested"]) * 1000))}


def runs_page(store, cursor: str = "", since: float = 0.0, until: float = float("inf"), filters: dict | None = None,
              limit: int = 30) -> dict:
    """Runs, the newest first, a page at a time. The cursor is the last row's own place, so rows that
    arrive meanwhile move nothing."""
    filters = filters or {}
    where, values = ["requested >= ? AND requested <= ?"], [since, until]
    if cursor:
        at, _, last = cursor.partition("|")
        where.append("(requested < ? OR (requested = ? AND run_id < ?))")
        values += [float(at), float(at), last]
    for name in ("kind", "area", "build", "outcome"):
        if filters.get(name):
            where.append(f"{name} = ?")
            values.append(str(filters[name]))
    if filters.get("paid") in ("free", "paid"):
        where.append(f"run_id {'IN' if filters['paid'] == 'paid' else 'NOT IN'} "
                     "(SELECT run_id FROM model_attempts WHERE quota = 'paid')")
    rows = store.execute(f"SELECT run_id FROM runs WHERE {' AND '.join(where)} ORDER BY requested DESC, run_id DESC LIMIT ?",
                         (*values, limit + 1)).fetchall()
    items = [run(store, run_id) | {"cost": add_up(attempts(store, "WHERE a.run_id = ?", (run_id,)))} for (run_id,) in rows[:limit]]
    more = len(rows) > limit
    every = attempts(store, "WHERE a.started >= ? AND a.started <= ?", (since, until))
    return {"items": items, "next_cursor": f"{items[-1]['requested']!r}|{items[-1]['run_id']}" if more else "",
            "reporting_coverage": {key: add_up(every)[key] for key in ("attempts", "reported")}}


def receipt(store, run_id: str, after_seq: int = 0) -> dict | None:
    """One run with its numbered events after `after_seq`, its attempts and the numbers that are missing."""
    snapshot = run(store, run_id)
    if not snapshot:
        return None
    events = [{"seq": seq, "kind": kind, "words": WORDS.get(kind, kind), "utc": utc, "elapsed_ms": elapsed, "v": version,
               "payload": json.loads(payload)}
              for seq, kind, utc, elapsed, version, payload in store.execute(
                  "SELECT seq, kind, utc, elapsed_ms, payload_version, payload FROM run_events WHERE run_id=? AND seq > ? ORDER BY seq",
                  (run_id, after_seq))]
    have = {seq for (seq,) in store.execute("SELECT seq FROM run_events WHERE run_id=?", (run_id,))}
    rows = attempts(store, "WHERE a.run_id = ?", (run_id,))
    return {"snapshot": snapshot, "events": events, "attempts": [row | {"known_tokens": known_tokens(row)} for row in rows],
            "cost": add_up(rows), "missing_ranges": [seq for seq in range(1, snapshot["seq"] + 1) if seq not in have]}


def notice(store, now: float, kind: str, words: str):
    """Something the owner should see that is not a step of a run (a change undone at start, a candidate ready)."""
    store.execute("INSERT INTO notices (run_id, seq, kind, utc, words) VALUES ('', 0, ?, ?, ?)", (kind, now, str(words)[:200]))


def report_start(store, fallback: float) -> float:
    """Include the work leading to each unread notice, even beyond the 50 visible notifications."""
    start = store.execute(
        "SELECT MIN(COALESCE(r.requested, n.utc)) FROM notices n LEFT JOIN runs r ON r.run_id=n.run_id "
        "WHERE n.id > (SELECT notice FROM seen)").fetchone()[0]
    return fallback if start is None else start


def since_seen(store) -> dict:
    """What happened since the owner last said they had seen it. Looking alone moves nothing."""
    cursor = store.execute("SELECT notice FROM seen").fetchone()[0]
    items = [dict(zip(("id", "run_id", "seq", "kind", "utc", "words"), row, strict=True)) for row in store.execute(
        "SELECT id, run_id, seq, kind, utc, words FROM notices WHERE id > ? ORDER BY id DESC LIMIT 50", (cursor,))]
    return {"cursor": cursor, "items": items}


def acknowledge(store, upto: int):
    """The owner has seen everything up to this notice."""
    if type(upto) is not int:
        raise ValueError("Say which notice you have seen.")
    store.execute("UPDATE seen SET notice = MAX(notice, MIN(?, (SELECT COALESCE(MAX(id), 0) FROM notices)))", (upto,))

"""Per-turn latency: time from releasing the talk key to transcript, first token, first audio."""
import json
import math
import sqlite3
import time
from collections import Counter
from statistics import median


def record_latency(db: sqlite3.Connection, stt: str, timings: dict):
    """timings: {"stt": ms, "llm": ms, "audio": ms}, as sent by the voice engine."""
    db.execute(
        "INSERT INTO latency (ts, stt, stt_ms, llm_ms, audio_ms) VALUES (?, ?, ?, ?, ?)",
        (time.time(), stt, timings.get("stt"), timings.get("llm"), timings.get("audio")),
    )


def recent_latency(db: sqlite3.Connection, limit: int = 20) -> list[dict]:
    rows = db.execute(
        "SELECT ts, stt, stt_ms, llm_ms, audio_ms FROM latency ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(zip(("ts", "stt", "stt_ms", "llm_ms", "audio_ms"), row, strict=True))
            for row in rows]


def average_latency(db: sqlite3.Connection, last: int = 20) -> dict:
    """Average timings over the last `last` turns."""
    row = db.execute(
        "SELECT AVG(stt_ms), AVG(llm_ms), AVG(audio_ms), COUNT(*) FROM "
        "(SELECT * FROM latency ORDER BY id DESC LIMIT ?)",
        (last,),
    ).fetchone()
    return {"stt": row[0], "llm": row[1], "audio": row[2], "turns": row[3]}


def record_performance(db: sqlite3.Connection, event: dict):
    """All milestones except endpoint are relative to key release or automatic turn end."""
    def duration(start, end):
        if event.get(start) is not None and event.get(end) is not None:
            return max(0, event[end] - event[start])
        return None

    db.execute(
        "INSERT INTO performance (ts, endpoint_ms, stt_ms, model_ms, tts_ms, output_ms, "
        "total_ms, cpu) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (time.time(), event.get("endpoint"), event["stt"], duration("request", "llm"),
         duration("synthesis", "audio"), duration("audio", "output"),
         event["output"] + (event.get("endpoint") or 0), event["cpu"]),
    )


def performance(db: sqlite3.Connection, limit: int = 20) -> dict:
    rows = db.execute(
        "SELECT endpoint_ms, stt_ms, model_ms, tts_ms, output_ms, total_ms, cpu "
        "FROM performance ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    keys = ("endpoint", "stt", "model", "tts", "output", "total", "cpu")
    counts = dict(db.execute(
        "SELECT kind, COUNT(*) FROM audio_events WHERE ts >= ? GROUP BY kind",
        (time.time() - 86400,)))
    return {"rows": [dict(zip(keys, row, strict=True)) for row in rows],
            "cuts": counts.get("cut", 0), "gaps": counts.get("gap", 0)}


def reliability(db, now=None):
    """Two consecutive seven-day windows. Unknown rates stay blank."""
    end = time.time() if now is None else now
    weeks = []
    for _ in range(2):
        start = end - 7 * 86400
        period = (start, end)
        total, instant, failures, missed = db.execute(
            "SELECT COUNT(*), SUM(answered_by LIKE 'instant:%'), "
            "SUM(error IS NOT NULL AND error != ''), "
            "SUM(how IN ('key','voice') AND COALESCE(text,'') = '') "
            "FROM turns WHERE ts>=? AND ts<? AND how != 'jarvis'", period).fetchone()
        mean = db.execute("SELECT AVG(total_ms) FROM performance WHERE ts>=? AND ts<?",
                          period).fetchone()[0]
        calls, ok = db.execute(
            "SELECT COUNT(*), SUM(status='ok') FROM tool_calls "
            "WHERE ts>=? AND ts<? AND status IN ('ok','error')", period).fetchone()
        background = db.execute(
            "SELECT COUNT(*) FROM turns WHERE ts>=? AND ts<? AND how='jarvis' "
            "AND COALESCE(error,'') != ''", period).fetchone()[0]
        background += db.execute(
            "SELECT COUNT(*) FROM service_errors WHERE ts>=? AND ts<?", period).fetchone()[0]
        cuts = db.execute("SELECT COUNT(*) FROM audio_events WHERE ts>=? AND ts<? "
                          "AND kind='false_cut'", period).fetchone()[0]
        weeks.append({"turns": total, "ms": round(mean) if mean is not None else None,
                      "instant": round(100 * (instant or 0) / total) if total else None,
                      "missed": missed or 0, "cuts": cuts, "errors": failures or 0,
                      "background": background, "success": round(100 * ok / calls) if calls else None})
        end = start
    return weeks


# What the latency report measures (roadmap phase 5), from the `turns` table. Every time counts
# from the end of the user's speech: for hands-free turns the wait for the turn's end is added.
SPOKEN = ("key", "voice")
NOT_AN_ANSWER = ("stop", "quiet", "backchannel", "confirmed", "declined")
REPORT = [
    # name, target p50 ms, target p90 ms, which turns, the time in ms
    ("Window shows it heard you", 150, None,
     lambda t: t["how"] in SPOKEN, lambda t: _plus_endpoint(t, t["ack_ms"])),
    ("Talking over Jarvis until it is silent", 250, None,
     lambda t: t["interrupt_ms"] is not None, lambda t: t["interrupt_ms"]),
    ("Instant reply, first sound", 500, None,
     lambda t: t["how"] in SPOKEN and (t["answered_by"] or "").startswith("instant"),
     lambda t: _plus_endpoint(t, t["output_ms"] or t["audio_ms"])),
    ("Claude reply, first sound", 1000, 1500,
     lambda t: t["how"] in SPOKEN and _by_ai(t),
     lambda t: _plus_endpoint(t, t["output_ms"] or t["audio_ms"])),
    ("Typed question, first sound", None, None,
     lambda t: t["how"] == "typed" and _by_ai(t), lambda t: t["output_ms"] or t["audio_ms"]),
    ("Waiting for the end of a hands-free turn", None, None,
     lambda t: t["how"] == "voice", lambda t: t["endpoint_ms"]),
    ("Speech recognition", None, None, lambda t: t["how"] in SPOKEN, lambda t: t["stt_ms"]),
    ("Claude's first word (from the end of the turn)", None, None,
     lambda t: _by_ai(t), lambda t: t["llm_ms"]),
]
REPORT_COLUMNS = ("how", "answered_by", "endpoint_ms", "ack_ms", "stt_ms", "router_ms", "llm_ms",
                  "audio_ms", "output_ms", "interrupt_ms")


def _plus_endpoint(turn: dict, ms):
    return None if ms is None else ms + (turn["endpoint_ms"] or 0)


def _by_ai(turn: dict) -> bool:
    who = turn["answered_by"] or ""
    return bool(who) and not who.startswith("instant") and who not in NOT_AN_ANSWER


def percentile(values: list[float], share: float) -> int | None:
    """Nearest rank: the smallest value that at least `share` of the values are at or below.
    Missing values (None) don't count. The tiny number undoes float noise (0.07 * 100 > 7)."""
    ordered = sorted(value for value in values if value is not None)
    if not ordered:
        return None
    return round(ordered[max(0, math.ceil(share * len(ordered) - 1e-9) - 1)])


def summary(values: list[float | None]) -> dict:
    """median is the conventional one (the mean of the two middle values when the count is
    even); p50, p90 and p95 are nearest rank, so always a value that was really measured."""
    measured = [value for value in values if value is not None]
    return {"turns": len(values), "count": len(measured), "missing": len(values) - len(measured),
            "median": round(median(measured)) if measured else None,
            "p50": percentile(measured, 0.5), "p90": percentile(measured, 0.9),
            "p95": percentile(measured, 0.95)}


def read_rows(db: sqlite3.Connection, table: str, columns: tuple, last: int) -> list[dict]:
    """The newest rows. A column (or table) that an older database doesn't have reads as None
    (or no rows), so a report never has to change the database first."""
    have = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
    if not have:
        return []
    fields = ", ".join(name if name in have else f"NULL AS {name}" for name in columns)
    rows = db.execute(f"SELECT {fields} FROM {table} ORDER BY id DESC LIMIT ?", (last,)).fetchall()
    return [dict(zip(columns, row, strict=True)) for row in rows]


def turn_report(db: sqlite3.Connection, last: int = 100) -> list[dict]:
    """Each REPORT time over the last `last` turns, with the targets. turns: how many the time
    applies to; count: how many of those were measured; missing: the rest."""
    turns = read_rows(db, "turns", REPORT_COLUMNS, last)
    return [{"name": name, **summary([time_of(turn) for turn in turns if which(turn)]),
             "p50_target": p50_target, "p90_target": p90_target}
            for name, p50_target, p90_target, which, time_of in REPORT]


OUTCOMES = ("instant reply", "model reply", "reply with a tool", "silent on purpose", "yes or no",
            "replied, no sound measured", "no reply (cancelled or lost)", "nothing understood",
            "failed")
OUTCOME_COLUMNS = ("how", "answered_by", "text", "reply", "error", "actions", "audio_ms",
                   "output_ms")


def outcome(turn: dict) -> str:
    """How one turn of the user ended: exactly one of OUTCOMES, the first that fits. The talk log
    doesn't say why a reply is missing, so cancelled and lost ones are one group."""
    who = turn["answered_by"] or ""
    if turn["error"]:
        return "failed"
    if who in ("stop", "quiet", "backchannel"):
        return "silent on purpose"
    if who in ("confirmed", "declined"):
        return "yes or no"
    if not turn["text"]:
        return "nothing understood"
    if not turn["reply"]:
        return "no reply (cancelled or lost)"
    if turn["audio_ms"] is None and turn["output_ms"] is None:
        return "replied, no sound measured"
    if who.startswith("instant"):
        return "instant reply"
    return "reply with a tool" if json.loads(turn["actions"] or "[]") else "model reply"


def outcomes(db: sqlite3.Connection, last: int = 100) -> dict:
    """How the last turns ended. Turns Jarvis began itself are counted apart: they are not in
    user_turns, the number the shares in a report are taken from."""
    turns = read_rows(db, "turns", OUTCOME_COLUMNS, last)
    asked = [turn for turn in turns if turn["how"] != "jarvis"]
    found = Counter(outcome(turn) for turn in asked)
    return {"user_turns": len(asked), "by_jarvis": len(turns) - len(asked),
            "counts": {name: found[name] for name in OUTCOMES}}

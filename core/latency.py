"""Per-turn latency: time from releasing the talk key to transcript, first token, first audio."""
import sqlite3
import time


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

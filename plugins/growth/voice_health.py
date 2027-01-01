"""Local voice diagnostics. No transcript, device identifier or model call is needed."""
from collections import Counter
from statistics import median

from core import build
from core.latency import ROUTE_TARGETS, useful_result
from voice.speech_plan import PLACE_NAMES

TRIAL = "growth_edge_trial"
SAMPLES = 20
DAY = 86400
SPEED = "voice_speed_10"
CLAUSE = "speech_first_clause"
UPDATED = "ended because Jarvis was updated"
KEYS = {SPEED: "edge_rate", CLAUSE: "speech_chunking"}


def recent(db, now):
    fields = ("id", "ts", "route", "build", "language", "tts_engine", "cache_hit", "fallback",
              "speech_chunking", "answer_text_ms", "endpoint_ms", "answer_ms", "answer_output_ms", "answer_synthesis_ms", "interrupt_ms", "error")
    rows = db.execute(f"""SELECT {', '.join(fields)} FROM turns WHERE ts BETWEEN ? AND ?
                      AND how='voice' AND text_kept=1 ORDER BY id DESC LIMIT 200""", (now - 7 * DAY, now))
    return [dict(zip(fields, row, strict=True)) for row in rows]


def diagnose(rows):
    """Count only speech-end to useful device writes. Never substitute an acknowledgement."""
    slow, times = Counter(), []
    failed = fallback = 0
    for row in rows:
        if row["interrupt_ms"] is not None:
            continue
        failed += bool(row["error"])
        fallback += bool(row["fallback"])
        if row["endpoint_ms"] is None or row["answer_ms"] is None or row["answer_output_ms"] is None:
            continue
        result = useful_result(row)
        if result["outcome"] != "timed":
            continue
        times.append(result["ms"])
        target = ROUTE_TARGETS.get(row["route"])
        if target and result["ms"] > target:
            slow[row["route"]] += 1
    findings = []
    if failed >= 3:
        findings.append(f"{failed} spoken requests ended with an error. The talk log (Ctrl+L) shows which.")
    if fallback >= 3:
        findings.append(f"{fallback} answers were spoken by a backup voice. Check the first voice's connection and quota.")
    for route, count in slow.most_common():
        if count >= 3:
            findings.append(f"{count} {route} replies exceeded {ROUTE_TARGETS[route]} ms. Compare the stages below.")
    return {"samples": len(times), "median": round(median(times)) if times else None,
            "p95": sorted(times)[-1 - len(times) // 20] if len(times) >= 20 else None,
            "findings": findings}


def sample(row, rule_id=SPEED, after=False):
    """Measure only the voice's own delay, excluding model time, interruptions and cached audio."""
    start, end = row["answer_synthesis_ms"], row["answer_output_ms"]
    if rule_id == CLAUSE:
        start = row["answer_text_ms"]
        if (row["speech_chunking"] != ("first_clause" if after else "current")
                or row["route"] != "model" or row["tts_engine"] not in PLACE_NAMES or row["tts_engine"] == "local"
                or start is None or row["answer_synthesis_ms"] is None or end is None
                or not start <= row["answer_synthesis_ms"] <= end):
            return None
    elif row["tts_engine"] != "edge":
        return None
    if (row["cache_hit"] or row["fallback"] or row["error"]
            or row["interrupt_ms"] is not None or not all((row["build"], row["route"], row["language"]))
            or start is None or end is None or not 0 <= start <= end):
        return None
    key = [row["build"], row["route"], row["language"]]
    if rule_id == CLAUSE:
        key.append(row["tts_engine"])
    return key, end - start


def baseline(rows, now, rule_id=SPEED):
    """The replies before a trial, all from the version that runs now: a trial can't be compared across an update."""
    groups, buffers = {}, {}
    for row in rows:
        pair = sample(row, rule_id)
        if pair and pair[0][0] == build.build_id():
            key, ms = pair
            group = groups.setdefault(tuple(key), [])
            group.append(ms)
            if rule_id == CLAUSE:
                buffers.setdefault(tuple(key), []).append(row["answer_synthesis_ms"] - row["answer_text_ms"])
            if len(group) == SAMPLES:
                if rule_id == CLAUSE and median(buffers[tuple(key)]) < 300:
                    continue
                return {"rule": rule_id, "group": key, "before": round(median(group)), "after": None, "n": 0,
                        "since": rows[0]["id"], "started": now, "status": "watching"}
    return {"rule": rule_id, "status": "Insufficient history for automatic rollback"}


def evaluate(trial, rows, now):
    values = [pair[1] for row in reversed(rows) if row["id"] > trial["since"] and row["ts"] >= trial["started"]
              and (pair := sample(row, trial.get("rule", SPEED), after=True)) and pair[0] == trial["group"]][:SAMPLES]
    result = trial | {"n": len(values), "after": round(median(values)) if values else None}
    if len(values) == SAMPLES:
        worse = result["after"] >= trial["before"] + max(200, trial["before"] * .30)
        result["status"] = "rolled back" if worse else "kept"
    elif trial["group"][0] != build.build_id():
        result["status"] = UPDATED
    elif now - trial["started"] > 7 * DAY:
        result["status"] = "Expired without enough matching replies"
    return result

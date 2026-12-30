"""Local voice diagnostics. No transcript, device identifier or model call is needed."""
from collections import Counter
from statistics import median

from core.latency import ROUTE_TARGETS, useful_result

TRIAL = "growth_edge_trial"
SAMPLES = 20
DAY = 86400


def recent(db, now):
    fields = ("id", "ts", "route", "build", "language", "tts_engine", "cache_hit", "fallback",
              "endpoint_ms", "answer_ms", "answer_output_ms", "answer_synthesis_ms", "interrupt_ms", "error")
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
        findings.append(f"{failed} voice errors. Check microphone and service health first.")
    if fallback >= 3:
        findings.append(f"{fallback} voice fallbacks. Check the first provider’s quota and connection.")
    for route, count in slow.most_common():
        if count >= 3:
            findings.append(f"{count} {route} replies exceeded {ROUTE_TARGETS[route]} ms. Compare the stages below.")
    return {"samples": len(times), "median": round(median(times)) if times else None,
            "p95": sorted(times)[-1 - len(times) // 20] if len(times) >= 20 else None,
            "findings": findings}


def sample(row):
    """Measure only the voice's own delay, excluding model time, interruptions and cached audio."""
    start, end = row["answer_synthesis_ms"], row["answer_output_ms"]
    if (row["tts_engine"] != "edge" or row["cache_hit"] or row["fallback"] or row["error"]
            or row["interrupt_ms"] is not None or not all((row["build"], row["route"], row["language"]))
            or start is None or end is None or not 0 <= start <= end):
        return None
    return [row["build"], row["route"], row["language"]], end - start


def baseline(rows, now):
    groups = {}
    for row in rows:
        pair = sample(row)
        if pair:
            key, ms = pair
            group = groups.setdefault(tuple(key), [])
            group.append(ms)
            if len(group) == SAMPLES:
                return {"group": key, "before": round(median(group)), "after": None, "n": 0,
                        "since": rows[0]["id"], "started": now, "status": "watching"}
    return {"status": "Insufficient history for automatic rollback"}


def evaluate(trial, rows, now):
    if now - trial["started"] > 7 * DAY:
        return trial | {"status": "Expired without enough matching replies"}
    values = [pair[1] for row in rows if row["id"] > trial["since"] and row["ts"] >= trial["started"]
              and (pair := sample(row)) and pair[0] == trial["group"]][:SAMPLES]
    result = trial | {"n": len(values), "after": round(median(values)) if values else None}
    if len(values) == SAMPLES:
        worse = result["after"] >= trial["before"] + max(200, trial["before"] * .30)
        result["status"] = "rolled back" if worse else "kept"
    return result

"""Per-turn latency: what each timing means, how it is stored and how it is explained.

Every turn marker is whole milliseconds on one clock (time.perf_counter) counted from the
turn's start: the talk key's release, the gate's automatic end of a hands-free turn, or the
moment a typed or phone question was sent. Only the first of each is kept (tool_done is the
last tool result). Two times use other clocks: "endpoint" is the silence the gate waited before
the start (end of speech to start, counted backwards; unknown for the key and typed questions),
and interrupt_ms runs from the moment the gate noticed the user talking over Jarvis until
Jarvis was silent. "output" is the first write to the sound device: when the listener hears it
is later and not measured. "answer_output" is that write for the useful answer's own sound: it
differs from "output" when an acknowledgement was spoken before a tool.
"""
import math
import re
import sqlite3
import statistics
import time
from collections import deque

MARKERS = {
    "ack": "the window drew its first sign of having heard",
    "stt": "the transcript was ready",
    "router": "an instant reply or a yes question was ready, without a model",
    "request": "the request left for the model",
    "llm": "the model's first text, a short acknowledgement included",
    "tool": "the first tool started",
    "tool_done": "the last tool result came back",
    "answer_text": "the first text of the useful answer (not an acknowledgement before a tool)",
    "synthesis": "the first request to make speech",
    "answer_synthesis": "the first request to make speech for the useful answer",
    "audio": "the first sound made (PCM), an acknowledgement included",
    "filler": "the first sound of an acknowledgement spoken before a tool",
    "answer": "the first sound of the useful answer",
    "output": "the first sound written to the sound device",
    "answer_output": "the first sound of the useful answer written to the sound device",
}
# Markers stored as columns <name>_ms of table turns since 2026-12-15 (older ones existed before).
NEW_TURN_MARKERS = ("request", "tool", "tool_done", "answer_text", "synthesis",
                    "answer_synthesis", "filler", "answer")
# What made the answer, also stored per turn: never text, secrets or device names.
TURN_DETAILS = (("route", "TEXT"), ("build", "TEXT"), ("tts_engine", "TEXT"),
                ("cache_hit", "INTEGER"), ("fallback", "TEXT"), ("language", "TEXT"))
PERFORMANCE_DETAILS = (("turn_id", "INTEGER"), ("route", "TEXT"), ("total_basis", "TEXT"),
                       ("invalid", "TEXT"))
# First sound of the useful answer, p50 in ms: local and model targets are separate.
ROUTE_TARGETS = {"instant": 500, "confirm": 500, "model": 1000, "model+tools": None}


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
    """One spoken turn's markers (see MARKERS). A duration is stored only when both ends exist
    and are in order: a missing end leaves it empty, ends out of order leave it empty and are
    named in `invalid`. total_ms keeps its old meaning, the first device write after the start
    plus the end-of-speech wait when known; total_basis says which of the two it is."""
    invalid = []

    def duration(start, end):
        if event.get(start) is None or event.get(end) is None:
            return None
        if event[end] < event[start]:
            invalid.append(f"{start}>{end}")
            return None
        return event[end] - event[start]

    endpoint = event.get("endpoint")
    db.execute(
        "INSERT INTO performance (ts, endpoint_ms, stt_ms, model_ms, tts_ms, output_ms, "
        "total_ms, cpu, turn_id, route, total_basis, invalid) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (time.time(), endpoint, event.get("stt"), duration("request", "llm"),
         duration("synthesis", "audio"), duration("audio", "output"),
         event["output"] + (endpoint or 0), event.get("cpu"), event.get("turn_id"),
         event.get("route"), "speech_end_to_write" if endpoint is not None else "release_to_write",
         ",".join(invalid) or None),
    )


def performance(db: sqlite3.Connection, limit: int = 20) -> dict:
    rows = db.execute(
        "SELECT endpoint_ms, stt_ms, model_ms, tts_ms, output_ms, total_ms, cpu, total_basis "
        "FROM performance ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    keys = ("endpoint", "stt", "model", "tts", "output", "total", "cpu", "basis")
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
            "SELECT COUNT(*), SUM(status IN ('ok','empty','unverified')) FROM tool_calls "
            "WHERE ts>=? AND ts<? AND status IN ('ok','empty','unverified','error')",
            period).fetchone()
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
# from the end of the user's speech: for hands-free turns the wait for the turn's end is added
# when it is known (a hands-free turn without it is counted from the gate's release and shown
# in "release_only"). All values are milliseconds.
SPOKEN = ("key", "voice")
NOT_AN_ANSWER = ("stop", "quiet", "backchannel", "confirmed", "declined", "joined", "echo", "noise", "phone")
REPORT = [
    # name, target p50 ms, target p90 ms, which turns, the time in ms
    ("Window shows it heard you", 150, None,
     lambda t: t["how"] in SPOKEN, lambda t: _plus_endpoint(t, t["ack_ms"])),
    ("Talking over Jarvis until it is silent", 250, None,
     lambda t: True, lambda t: t["interrupt_ms"]),
    ("Instant reply, first sound", 500, None,
     lambda t: t["how"] in SPOKEN and (t["answered_by"] or "").startswith("instant"),
     lambda t: _plus_endpoint(t, first_sound(t))),
    ("Claude reply, first sound", 1000, 1500,
     lambda t: t["how"] in SPOKEN and _by_ai(t),
     lambda t: _plus_endpoint(t, first_sound(t))),
    ("Claude reply, first sound of the useful answer", 1000, 1500,
     lambda t: t["how"] in SPOKEN and _by_ai(t), lambda t: _plus_endpoint(t, t["answer_ms"])),
    ("Useful answer sent to the speakers", None, None,
     lambda t: t["how"] in SPOKEN and _answered(t), lambda t: _plus_endpoint(t, useful_write(t))),
    ("Typed question, first sound", None, None,
     lambda t: t["how"] == "typed" and _by_ai(t), lambda t: first_sound(t)),
    ("Waiting for the end of a hands-free turn", None, None,
     lambda t: t["how"] == "voice", lambda t: t["endpoint_ms"]),
    ("Speech recognition", None, None, lambda t: t["how"] in SPOKEN, lambda t: t["stt_ms"]),
    ("Claude's first word (from the end of the turn)", None, None,
     lambda t: _by_ai(t), lambda t: t["llm_ms"]),
    ("Waiting for the model's text (tools included)", None, None,
     lambda t: _by_ai(t), lambda t: span(t, "request_ms", "answer_text_ms")),
    ("Using tools", None, None, lambda t: _by_ai(t) and t["tool_ms"] is not None,
     lambda t: span(t, "tool_ms", "tool_done_ms")),
    ("Waiting for a whole phrase", None, None,
     lambda t: _by_ai(t), lambda t: span(t, "answer_text_ms", "answer_synthesis_ms")),
    ("Making the voice", None, None, lambda t: _answered(t),
     lambda t: span(t, "answer_synthesis_ms", "answer_ms")),
    ("Sending the answer to the speakers", None, None, lambda t: _answered(t),
     lambda t: None if useful_write(t) is None or t["answer_ms"] is None
     or useful_write(t) < t["answer_ms"] else useful_write(t) - t["answer_ms"]),
]
REPORT_COLUMNS = ("how", "answered_by", "error", "endpoint_ms", "ack_ms", "stt_ms", "router_ms",
                  "llm_ms", "audio_ms", "output_ms", "interrupt_ms", "answer_output_ms",
                  *(f"{name}_ms" for name in NEW_TURN_MARKERS))


def span(turn: dict, start: str, end: str):
    """end - start in ms; None when either is missing or they are out of order."""
    if turn.get(start) is None or turn.get(end) is None or turn[end] < turn[start]:
        return None
    return turn[end] - turn[start]


def first_sound(turn: dict):
    """The first write to the sound device, else the first sound made. 0 is a real time."""
    return turn["output_ms"] if turn["output_ms"] is not None else turn["audio_ms"]


def useful_write(turn: dict):
    """When the useful answer's first sound was written to the sound device. The turn's first
    write counts only when no acknowledgement was spoken before the answer; else unknown."""
    if turn.get("answer_output_ms") is not None:
        return turn["answer_output_ms"]
    if turn.get("answer_ms") is not None and turn["answer_ms"] == turn.get("audio_ms"):
        return turn.get("output_ms")
    return None


def useful_result(turn: dict) -> dict:
    """The wait for the useful answer of one turn row, the one definition Speed, the talk log
    and Growth share. ms: from `start` until `end`, the end-of-speech wait added once when it is
    known; None when it was not measured (a missing time is never 0). end: "written" (sent to
    the sound device), "ready" (the sound was made, the write not recorded) or "first sound"
    (a row from before the answer markers: an acknowledgement may be in it). An acknowledgement
    alone is never an answer. outcome: timed, legacy, invalid (times out of order or negative),
    cancelled (talked over), timeout (a service took too long), failed, no_answer (nothing to
    wait for) or missing.
    first_sound: the first sound of any kind, for comparing with older figures."""
    def at(name):
        return turn.get(f"{name}_ms")

    endpoint, answer, written = at("endpoint"), at("answer"), at("answer_output")
    first = first_sound({"output_ms": at("output"), "audio_ms": at("audio")})
    found = {"ms": None, "end": None, "start": start_of(turn), "route": route_of(turn),
             "outcome": "missing", "first_sound": None if first is None else first + (endpoint or 0)}
    times = (endpoint, answer, written, at("audio"), at("output"))
    if (any(ms is not None and ms < 0 for ms in times) or span(turn, "answer_ms", "answer_output_ms") is None
            and None not in (answer, written) or span(turn, "audio_ms", "output_ms") is None
            and None not in (at("audio"), at("output"))):
        return found | {"outcome": "invalid", "first_sound": None}
    ms, end, outcome = useful_write(turn), "written", "timed"
    if ms is None and answer is not None:
        ms, end = answer, "ready"
    if ms is None and at("filler") is None and first is not None:
        ms, end, outcome = first, "first sound", "legacy"
    if ms is not None:
        return found | {"ms": ms + (endpoint or 0), "end": end, "outcome": outcome}
    if at("interrupt") is not None:
        return found | {"outcome": "cancelled"}
    if turn.get("error"):
        return found | {"outcome": "timeout" if TOOK_TOO_LONG.search(turn["error"]) else "failed"}
    return found | {"outcome": "missing" if _answered(turn) else "no_answer"}


TOOK_TOO_LONG = re.compile(r"too long|timed out|timeout", re.IGNORECASE)
NOT_TIMED = ("legacy", "missing", "invalid", "cancelled", "timeout", "failed")
PAUSE_SECS = 300  # the first answer after this long without one is not a warm one


def answer_table(turns: list[dict]) -> list[dict]:
    """The comparison table of a benchmark: one row per kind of reply, way of asking, language
    and warm / after a pause. Only timed answers are in p50 and p90; every other turn that
    wanted an answer is counted by why it has no time. Totals with different starts (end of
    speech, key, sent) are never in one row. turns: rows with the columns of WHY_COLUMNS plus
    ts, language and dollars where they exist, oldest first."""
    rows, before = {}, None
    for turn in turns:
        result = useful_result(turn)
        ts = turn.get("ts")
        paused = before is not None and ts is not None and ts - before >= PAUSE_SECS
        before = ts if ts is not None else before
        if result["outcome"] == "no_answer":
            continue
        key = (result["route"], turn.get("how") or "unknown", result["start"],
               turn.get("language") or "unknown", "after a pause" if paused else "warm")
        row = rows.setdefault(key, dict(zip(("route", "how", "start", "language", "state"), key, strict=True))
                              | {"times": [], "written": 0, "dollars": 0.0} | dict.fromkeys(NOT_TIMED, 0))
        row["dollars"] += turn.get("dollars") or 0
        if result["outcome"] != "timed":
            row[result["outcome"]] += 1
            continue
        row["times"].append(result["ms"])
        row["written"] += result["end"] == "written"
    table = []
    for row in rows.values():
        times = row.pop("times")
        table.append(row | {"n": len(times), "p50": percentile(times, 0.5), "p90": percentile(times, 0.9),
                            "dollars": round(row["dollars"], 4)})
    return sorted(table, key=lambda row: (row["route"], row["how"], row["language"], row["state"]))


ENOUGH_TO_COMPARE = 30


def better(before: dict, after: dict) -> tuple[bool, str]:
    """Whether `after` may replace `before` (two answer_table rows of the same kind): p90 at
    least 15 % lower, p50 at most 5 % higher, and no more failures, cuts, missing times or
    cost. With fewer than 30 timed answers on a side there is no verdict."""
    if min(before["n"], after["n"]) < ENOUGH_TO_COMPARE:
        return False, f"too few answers ({before['n']} and {after['n']}, {ENOUGH_TO_COMPARE} needed on each side)"
    if after["p90"] > before["p90"] * 0.85:
        return False, f"p90 {before['p90']} to {after['p90']} ms is less than 15 % lower"
    if after["p50"] > before["p50"] * 1.05:
        return False, f"p50 {before['p50']} to {after['p50']} ms is more than 5 % higher"
    for why in ("failed", "timeout", "cancelled", "missing", "invalid"):
        if after[why] / (after["n"] + after[why]) > before[why] / (before["n"] + before[why]):
            return False, f"more answers {why}"
    if after["dollars"] / after["n"] > before["dollars"] / before["n"]:
        return False, "it costs more per answer"
    return True, f"p90 {before['p90']} to {after['p90']} ms"


# A sentence call on the phone ("Taking turns"), timed on the phone's own clock: the PC's clock
# and the phone's are never subtracted from each other. Marks are ms from the end of speech the
# page detected: stop (the recording ended), sent (it left, or the PC took it), heard (the PC's
# transcript came back), text (the answer's words), audio (its sound arrived), play (the player
# moved). Kept in memory only, the newest PHONE_KEPT: never words, sound, a device or an address.
PHONE_MARKS = ("stop", "sent", "heard", "text", "audio", "play")
PHONE_PATHS = ("socket", "voice_note")
PHONE_OUTCOMES = ("played", "phone_voice", "text_only", "cancelled", "failed", "timeout")
PHONE_PARTS = (("stop", "sent", "sending the recording"), ("sent", "text", "the PC's answer"),
               ("text", "audio", "making and sending the voice"), ("audio", "play", "starting to play"))
PHONE_KEPT = 200
PHONE_LONGEST_MS = 180_000
PHONE_TURN_ID = re.compile(r"[a-z0-9]{8,24}")
phone_timings: deque = deque(maxlen=PHONE_KEPT)


def note_phone_timing(report, now: float | None = None) -> bool:
    """Takes one sentence call's times from the phone. False for anything that doesn't fit
    exactly, a turn id seen already, or times out of order; nothing is kept then."""
    if not isinstance(report, dict) or not PHONE_TURN_ID.fullmatch(str(report.get("id") or "")):
        return False
    marks = report.get("marks")
    if (report.get("path") not in PHONE_PATHS or report.get("outcome") not in PHONE_OUTCOMES
            or not isinstance(marks, dict) or any(one["id"] == report["id"] for one in phone_timings)):
        return False
    times = [marks[name] for name in PHONE_MARKS if name in marks]
    if (set(marks) - set(PHONE_MARKS) or any(type(ms) is not int or not 0 <= ms <= PHONE_LONGEST_MS for ms in times)
            or times != sorted(times) or (report["outcome"] == "played") != ("play" in marks)):
        return False
    phone_timings.append({"id": report["id"], "ts": time.time() if now is None else now, "path": report["path"],
                          "outcome": report["outcome"], "pieces": report.get("pieces") is True, "marks": dict(marks)})
    return True


def phone_answers(start: float = 0, end: float | None = None) -> dict:
    """The sentence calls the phone timed between two moments. timed: answers whose sound
    started to play there; p50 and p90 from the end of speech to that, on the phone's clock.
    The others are counted by outcome, and a live call is not in here at all: nothing on that
    path tells when an answer's own sound plays. largest: the part with the largest median."""
    kept = [one for one in phone_timings if one["ts"] >= start and (end is None or one["ts"] < end)]
    played = [one["marks"] for one in kept if one["outcome"] == "played"]
    parts = {}
    for marks in played:
        for first, last, label in PHONE_PARTS:
            if first in marks and last in marks:
                parts.setdefault(label, []).append(marks[last] - marks[first])
    largest = max(({"label": label, "ms": round(median(values))} for label, values in parts.items()),
                  key=lambda part: part["ms"], default=None)
    times = [marks["play"] for marks in played]
    return {"timed": len(times), "p50": percentile(times, 0.5), "p90": percentile(times, 0.9), "largest": largest,
            "paths": {path: sum(one["path"] == path for one in kept) for path in PHONE_PATHS},
            "not_timed": {outcome: count for outcome in PHONE_OUTCOMES[1:]
                          if (count := sum(one["outcome"] == outcome for one in kept))}}


def forget_phone_timings():
    phone_timings.clear()


def _plus_endpoint(turn: dict, ms):
    return None if ms is None else ms + (turn["endpoint_ms"] or 0)


def _answered(turn: dict) -> bool:
    return bool(turn["answered_by"]) and turn["answered_by"] not in NOT_AN_ANSWER


def _by_ai(turn: dict) -> bool:
    who = turn["answered_by"] or ""
    return bool(who) and not who.startswith("instant") and who not in NOT_AN_ANSWER


def percentile(values: list[float], share: float) -> int | None:
    """Nearest rank: the smallest value with at least `share` of the values at or below it,
    the ceil(share * n)-th smallest. For [10, 20, 30, 40, 50, 60] p50 is 30 (the conventional
    median, `median` below, is 35). Before 2026-12-15 Python's round-half-to-even picked one
    rank too high for some sizes (p50 of six values gave 40, p90 of ten the largest)."""
    values = [value for value in values if value is not None]
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil(round(share * len(ordered), 9))
    return round(ordered[max(0, min(len(ordered), rank) - 1)])


def median(values: list[float]) -> float | None:
    """The conventional median: the middle value, or the mean of the two middle ones."""
    values = [value for value in values if value is not None]
    return statistics.median(values) if values else None


def turn_report(db: sqlite3.Connection, last: int = 100) -> list[dict]:
    """p50, p90 and p95 of each REPORT time over the last `last` turns, in ms, with the targets.
    count: turns with the time; missing: matching turns without it; failed: matching turns
    with an error; met: percent of the times under the p50 target; release_only: hands-free
    turns counted from the gate's release because the end of speech is unknown."""
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    columns = [column if column in have else f"NULL AS {column}" for column in REPORT_COLUMNS]
    rows = db.execute(f"SELECT {', '.join(columns)} FROM turns ORDER BY id DESC LIMIT ?",
                      (last,)).fetchall()
    turns = [dict(zip(REPORT_COLUMNS, row, strict=True)) for row in rows]
    report = []
    for name, p50_target, p90_target, which, time_of in REPORT:
        matching = [turn for turn in turns if which(turn)]
        values = [ms for turn in matching if (ms := time_of(turn)) is not None]
        met = (round(100 * sum(value < p50_target for value in values) / len(values))
               if p50_target and values else None)
        report.append({"name": name, "unit": "ms", "count": len(values),
                       "missing": len(matching) - len(values),
                       "failed": sum(bool(turn["error"]) for turn in matching),
                       "release_only": sum(turn["how"] == "voice" and turn["endpoint_ms"] is None
                                           for turn in matching),
                       "p50": percentile(values, 0.5), "p90": percentile(values, 0.9),
                       "p95": percentile(values, 0.95), "met": met,
                       "p50_target": p50_target, "p90_target": p90_target})
    return report


# Where the time of one turn went: the markers each route passes, in order, with what the
# time up to each one was spent on.
CHAINS = {
    "instant": [("stt", "recognising your words"), ("router", "finding the instant reply"),
                ("answer_synthesis", "waiting to be spoken"), ("answer", "making the voice"),
                ("output", "sending it to the speakers")],
    "model": [("stt", "recognising your words"), ("request", "handing your words to the model"),
              ("answer_text", "waiting for the model's text"),
              ("answer_synthesis", "waiting for a whole phrase"), ("answer", "making the voice"),
              ("output", "sending it to the speakers")],
}
CHAINS["confirm"] = CHAINS["instant"]
CHAINS["model+tools"] = CHAINS["model"]


def route_of(turn: dict) -> str:
    """instant, confirm, model or model+tools; older rows without a route go by who answered."""
    if turn.get("route"):
        return turn["route"]
    who = turn.get("answered_by") or ""
    if who.startswith("instant"):
        return "instant"
    if not who:
        return "unknown"
    return who if who in NOT_AN_ANSWER else "model"


def breakdown(turn: dict) -> dict | None:
    """Where the time of a talk-log row went, until the useful answer's first sound (sent to
    the speakers when that was measured). parts: {label, ms, state}, state "measured",
    "unknown" (markers in between were not recorded, so the time is not split) or "invalid"
    (a marker came before the one it should follow). None for a route without a chain."""
    route = route_of(turn)
    chain = CHAINS.get(route)
    if chain is None:
        return None
    times = {name: turn.get(f"{name}_ms") for name in MARKERS}
    if times["answer"] is None and times["filler"] is None:
        times["answer"] = times["audio"]
    if times["answer_text"] is None and times["tool"] is None and route == "model":
        times["answer_text"] = times["llm"]
    if times["answer_output"] is not None:
        times["output"] = times["answer_output"]
    elif times["answer"] != times["audio"]:
        times["output"] = None
    output_counts = times["output"] is not None
    parts, skipped, previous = [], [], 0
    if turn.get("endpoint_ms") is not None:
        parts.append({"label": "waiting for the end of your sentence",
                      "ms": turn["endpoint_ms"], "state": "measured"})
    reached = None
    for name, label in chain:
        if name == "stt" and turn.get("how") not in SPOKEN and times["stt"] is None:
            continue
        if name == "output" and not output_counts:
            break
        value = times[name]
        if value is None:
            skipped.append(label)
            continue
        if value < previous:
            parts.append({"label": label, "ms": None, "state": "invalid"})
            skipped.append(label)
            continue
        tools = span(times, "tool", "tool_done") if name == "answer_text" else None
        if tools is not None and (times["tool"] < previous or times["tool_done"] > value):
            tools = None
        if tools is not None:
            parts.append({"label": "using tools", "ms": tools, "state": "measured"})
        ms = value - previous - (tools or 0)
        if skipped:
            parts.append({"label": "not split: " + _and([*skipped, label]), "ms": ms,
                          "state": "unknown"})
        else:
            parts.append({"label": label, "ms": ms, "state": "measured"})
        previous, skipped, reached = value, [], name
    if reached not in ("answer", "output"):
        return {"route": route, "total": None, "end": None, "basis": basis_of(turn),
                "parts": parts}
    total = previous + (turn.get("endpoint_ms") or 0)
    counted = sum(part["ms"] for part in parts if part["ms"] is not None)
    if total > counted:
        parts.append({"label": "not measured", "ms": total - counted,
                      "state": "unknown"})
    return {"route": route, "total": total, "end": reached, "basis": basis_of(turn),
            "parts": parts}


def _and(labels: list[str]) -> str:
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]


STARTS = {"speech_end": "the end of your speech",
          "turn_end": "the end of the turn (end of speech unknown)", "key": "releasing the key",
          "sent": "sending the question", "turn_start": "the start of the turn"}


def start_of(turn: dict) -> str:
    """Where a turn's total starts, as a key of STARTS. Totals with different starts are
    different measurements."""
    if turn.get("endpoint_ms") is not None:
        return "speech_end"
    return {"voice": "turn_end", "key": "key", "typed": "sent"}.get(turn.get("how"), "turn_start")


def basis_of(turn: dict) -> str:
    """Where a turn's total starts, in words."""
    return STARTS[start_of(turn)]


# "Why was this slow?": the largest measured part of the recent answers of one route.
WHY_COLUMNS = ("how", "answered_by", "error", "route", "build", "tts_engine", "cache_hit",
               "fallback", "endpoint_ms", "stt_ms", "router_ms", "llm_ms", "audio_ms",
               "output_ms", "interrupt_ms", "answer_output_ms",
               *(f"{name}_ms" for name in NEW_TURN_MARKERS))
LOCAL_VOICES = ("kokoro", "piper")


def voice_kind(name: str | None) -> str:
    """Whether the voice ran on this PC, never which service or voice it was."""
    if not name:
        return "unknown"
    return "on this PC" if name.lower().startswith(LOCAL_VOICES) else "online"


def why_slow(db: sqlite3.Connection, last: int = 100, *, spoken_only: bool = False) -> list[dict]:
    """Per route, over the last `last` turns that have words kept: how many answers were timed,
    the median total and the part with the largest median among the measured ones. Time that
    was not split between markers is counted (`unknown_ms`) but never named as the cause.
    Turns without a total are counted by why: cancelled (talked over), failed, not_timed."""
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    columns = [column if column in have else f"NULL AS {column}" for column in WHY_COLUMNS]
    kept = "WHERE COALESCE(text_kept, 1) = 1 " if "text_kept" in have else ""
    if spoken_only:
        if not {"how", "id"} <= have:
            return []
        kept += ("AND " if kept else "WHERE ") + "how IN ('voice', 'key') "
    rows = db.execute(f"SELECT {', '.join(columns)} FROM turns {kept}ORDER BY id DESC LIMIT ?",
                      (last,)).fetchall()
    routes = {}
    for row in rows:
        turn = dict(zip(WHY_COLUMNS, row, strict=True))
        if turn["how"] not in (*SPOKEN, "typed"):
            continue
        info = breakdown(turn)
        if info is None:
            continue
        found = routes.setdefault(info["route"], {
            "route": info["route"], "turns": [], "parts": {}, "unknown": [], "cancelled": 0,
            "failed": 0, "not_timed": 0, "to_speakers": 0, "builds": set(), "bases": set(),
            "voices": set(), "cache_hits": 0, "fallbacks": 0})
        if info["total"] is None:
            reason = ("cancelled" if turn["interrupt_ms"] is not None else
                      "failed" if turn["error"] else "not_timed")
            found[reason] += 1
            continue
        found["turns"].append(info["total"])
        found["to_speakers"] += info["end"] == "output"
        found["bases"].add(info["basis"])
        found["builds"].add(turn["build"] or "unknown")
        found["voices"].add(voice_kind(turn["tts_engine"]))
        found["cache_hits"] += bool(turn["cache_hit"])
        found["fallbacks"] += bool(turn["fallback"])
        unknown = 0
        for part in info["parts"]:
            if part["state"] == "measured":
                found["parts"].setdefault(part["label"], []).append(part["ms"])
            elif part["ms"] is not None:
                unknown += part["ms"]
        found["unknown"].append(unknown)
    report = []
    for found in routes.values():
        parts = sorted(((round(median(values)), label, len(values))
                        for label, values in found["parts"].items()), reverse=True)
        n = len(found["turns"])
        report.append({
            "route": found["route"], "n": n, "target": ROUTE_TARGETS.get(found["route"]),
            "median": round(median(found["turns"])) if n else None,
            "largest": {"label": parts[0][1], "ms": parts[0][0], "n": parts[0][2]} if parts else None,
            "parts": [{"label": label, "ms": ms, "n": count} for ms, label, count in parts],
            "unknown_ms": round(median(found["unknown"])) if n else None,
            "to_speakers": found["to_speakers"], "cancelled": found["cancelled"],
            "failed": found["failed"], "not_timed": found["not_timed"],
            "builds": sorted(found["builds"]), "bases": sorted(found["bases"]),
            "voices": sorted(found["voices"]), "cache_hits": found["cache_hits"],
            "fallbacks": found["fallbacks"]})
    return sorted(report, key=lambda row: -(row["median"] or 0))


ROUTE_NAMES = {"instant": "Instant replies", "confirm": "Yes questions", "model": "AI replies",
               "model+tools": "AI replies with a tool"}
ENOUGH_TURNS = 30


def explain_slow(report: list[dict]) -> list[str]:
    """why_slow in plain sentences, one per route, the slowest first."""
    lines = []
    for row in report:
        name = ROUTE_NAMES.get(row["route"], row["route"])
        left_out = [f"{row[key]} {word}" for key, word in
                    (("cancelled", "cut off"), ("failed", "failed"), ("not_timed", "without a time"))
                    if row[key]]
        if not row["n"]:
            lines.append(f"{name}: none timed yet" + (f" ({', '.join(left_out)})." if left_out else "."))
            continue
        target = f", target {row['target'] / 1000:.1f} s" if row["target"] else ""
        line = f"{name}: {row['n']} timed, median {row['median'] / 1000:.1f} s{target}. "
        if row["largest"]:
            largest = row["largest"]
            line += (f"Most of the measured time went to {largest['label']}: "
                     f"{largest['ms'] / 1000:.1f} s ({largest['n']} answers). ")
        else:
            line += "Where the time went was not measured. "
        if row["unknown_ms"]:
            line += f"{row['unknown_ms'] / 1000:.1f} s could not be told apart. "
        if row["to_speakers"] < row["n"]:
            line += (f"{row['n'] - row['to_speakers']} end when the sound was ready, "
                     "not when it reached the speakers. ")
        line += (f"Counted from {_and(row['bases'])}. Voice {_and(row['voices'])}; "
                 f"{row['cache_hits']} from the cache, {row['fallbacks']} after a fallback. "
                 f"Build {_and(row['builds'])}.")
        if left_out:
            line += f" Not counted: {', '.join(left_out)}."
        if row["n"] < ENOUGH_TURNS:
            line += f" Fewer than {ENOUGH_TURNS} answers: a first look, not a stable figure."
        lines.append(line)
    return lines or ["No timed answers yet. Ask a few questions by voice, then try again."]

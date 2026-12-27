"""The repair plan's baseline (phase 01): one offline report of how turns ended and how long
they took, from the talk log, that every later phase reruns with scripts/baseline.py.

Only counts and milliseconds leave the database: never what was said, replied, the tool
arguments or recordings. Each figure carries its denominator, and turns without the timing are
left out of the figure and counted. Percentiles are nearest rank (core/latency.py `percentile`);
the conventional median is shown next to them under its own name.

The synthetic fixture (write_fixture) has one turn of each kind the report tells apart, in the
current table layout or the one from before roadmap phase 5 (no endpoint/ack/router/output/
interrupt columns). Its timings are made up: a report on it says "simulated".
"""
import json
import sqlite3
from pathlib import Path

from core.latency import NEW_TURN_MARKERS, PERFORMANCE_DETAILS, TURN_DETAILS, median, percentile

FIXTURE_VERSION = "baseline-fixture-1"
CORPUS_FILE = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "baseline_corpus.json"

OUTCOMES = {
    "instant": "Instant reply (no AI)",
    "model": "AI reply, no tool",
    "tool": "AI reply with a tool",
    "approval": "Answer to a yes/no question",
    "silence": "Intentional silence",
    "cancelled": "Cancelled or talked over",
    "missing_audio": "Reply without any audio",
    "failed": "Failed request",
    "no_answer": "No answer at all",
}
TIMED = ("instant", "model", "tool")
NEW_TURN_COLUMNS = ("endpoint_ms", "ack_ms", "router_ms", "output_ms", "interrupt_ms")
# Phase 04 (core/db.py add_timing_details): the markers that explain a turn's time.
# answer_output_ms: 2026-12-26 (core/db.py add_answer_output).
TIMING_COLUMNS = (*(f"{name}_ms" for name in NEW_TURN_MARKERS), "answer_output_ms",
                  *(name for name, _ in TURN_DETAILS))
# Phase 11 (core/db.py add_text_kept): whether the row kept its words.
PRIVACY_COLUMNS = ("text_kept",)
# Phase 09 (core/db.py add_speech_chunking): how the reply was cut for the voice.
SPEECH_COLUMNS = ("speech_chunking",)
# 2026-12-24 (core/talk_log.py add_details): what the talk log page shows about a turn.
TALK_LOG_COLUMNS = ("conversation", "dollars", "mic", "stt", "starred", "rating", "note", "reviewed", "hint_off")
TURN_COLUMNS = ("id", "ts", "how", "secs", "heard", "text", "answered_by", "actions", "reply",
                "error", "stt_ms", "llm_ms", "audio_ms", *NEW_TURN_COLUMNS, *TIMING_COLUMNS,
                *PRIVACY_COLUMNS, *SPEECH_COLUMNS, *TALK_LOG_COLUMNS)
READ_COLUMNS = ("how", "answered_by", "actions", "reply", "error", "stt_ms", "llm_ms",
                "audio_ms", *NEW_TURN_COLUMNS)
PERFORMANCE_COLUMNS = ("endpoint_ms", "stt_ms", "model_ms", "tts_ms", "output_ms", "total_ms")


def open_read_only(path: Path) -> sqlite3.Connection:
    """A real jarvis.db is only read: no migrations, no writes."""
    return sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)


def columns_of(db: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def outcome(turn: dict) -> str:
    """Which kind of ending a turn had, checked in this order."""
    actions = json.loads(turn["actions"] or "[]")
    statuses = {action.get("status") for action in actions}
    who = turn["answered_by"] or ""
    if turn["error"] or "error" in statuses:
        return "failed"
    if who in ("stop", "declined") or "cancelled" in statuses or turn["interrupt_ms"] is not None:
        return "cancelled"
    if who in ("quiet", "backchannel"):
        return "silence"
    if who == "confirmed":
        return "approval"
    if not turn["reply"]:
        return "no_answer"
    if turn["output_ms"] is None and turn["audio_ms"] is None:
        return "missing_audio"
    if who.startswith("instant"):
        return "instant"
    return "tool" if actions else "model"


def first_sound(turn: dict) -> int | None:
    """From the end of the user's speech to the first sound (output write, else first audio)."""
    ms = turn["output_ms"] if turn["output_ms"] is not None else turn["audio_ms"]
    if ms is None:
        return None
    return ms + (turn["endpoint_ms"] or 0) if turn["how"] in ("key", "voice") else ms


def stats(values: list) -> dict:
    """Nearest-rank p50/p90/p95 and the conventional median of the values that exist."""
    present = [value for value in values if value is not None]
    middle = median(present)
    return {"n": len(present), "missing": len(values) - len(present),
            "p50": percentile(present, 0.5), "p90": percentile(present, 0.9),
            "p95": percentile(present, 0.95),
            "median": None if middle is None else round(middle, 1)}


def read_turns(db: sqlite3.Connection, last: int | None = None) -> tuple[list[dict], list[str]]:
    """The newest `last` turns (all when None) and the columns this database doesn't have."""
    have = columns_of(db, "turns")
    absent = [column for column in READ_COLUMNS if column not in have]
    chosen = ", ".join(column if column in have else f"NULL AS {column}" for column in READ_COLUMNS)
    rows = db.execute(f"SELECT {chosen} FROM turns ORDER BY id DESC LIMIT ?",
                      (-1 if last is None else last,)).fetchall()
    return [dict(zip(READ_COLUMNS, row, strict=True)) for row in rows], absent


def report(db: sqlite3.Connection, last: int | None = None, source: str = "database") -> dict:
    """Counts per outcome and timing statistics, each with what it was counted over."""
    turns, absent = read_turns(db, last)
    background = [turn for turn in turns if turn["how"] == "jarvis"]
    asked = [turn for turn in turns if turn["how"] != "jarvis"]
    kinds = [outcome(turn) for turn in asked]
    counts = {kind: kinds.count(kind) for kind in OUTCOMES}
    timing = {kind: stats([first_sound(turn) for turn, found in zip(asked, kinds, strict=True)
                           if found == kind]) for kind in TIMED}
    spoken = [turn for turn in asked if turn["how"] in ("key", "voice")]
    by_ai = [turn for turn, kind in zip(asked, kinds, strict=True) if kind in ("model", "tool")]
    steps = {"Speech recognition (spoken turns)": stats([turn["stt_ms"] for turn in spoken]),
             "AI first token (AI replies)": stats([turn["llm_ms"] for turn in by_ai]),
             "Waiting for the end of a hands-free turn": stats(
                 [turn["endpoint_ms"] for turn in asked if turn["how"] == "voice"])}
    performance = {}
    if columns_of(db, "performance"):
        have = columns_of(db, "performance")
        for column in PERFORMANCE_COLUMNS:
            if column in have:
                values = [row[0] for row in db.execute(f"SELECT {column} FROM performance")]
                performance[column] = stats(values)
    return {"source": source,
            "timings": "simulated" if source == "fixture" else "recorded on the device",
            "turns": len(turns), "background_turns": len(background), "asked_turns": len(asked),
            "absent_columns": absent, "outcomes": counts, "first_sound_ms": timing,
            "steps_ms": steps, "performance_ms": performance}


def ms(value) -> str:
    if value is None:
        return "-"
    return str(int(value)) if value == int(value) else str(value)


def markdown(result: dict, title: str = "Jarvis baseline") -> str:
    lines = [f"# {title}", "",
             f"- Source: {result['source']} (timings {result['timings']})",
             f"- Turns read: {result['turns']} ({result['asked_turns']} asked by the user, "
             f"{result['background_turns']} started by Jarvis itself, left out below)",
             f"- Columns this database lacks: {', '.join(result['absent_columns']) or 'none'}",
             "- Percentiles: nearest rank, the ceil(p x n)-th smallest value. "
             "Median: the conventional one (mean of the two middle values for an even n).",
             "", "## How turns ended", "",
             f"Denominator: {result['asked_turns']} user turns.", "",
             "| Outcome | Turns | Share |", "|---|---|---|"]
    total = result["asked_turns"]
    for kind, label in OUTCOMES.items():
        count = result["outcomes"][kind]
        share = f"{100 * count / total:.0f} %" if total else "-"
        lines.append(f"| {label} | {count} | {share} |")
    sections = [("Time to first sound (ms, from the end of speech)", result["first_sound_ms"],
                 OUTCOMES),
                ("Steps (ms)", result["steps_ms"], None),
                ("Performance table (ms)", result["performance_ms"], None)]
    for heading, table, labels in sections:
        lines += ["", f"## {heading}", "",
                  "| Measure | n | Missing (left out) | p50 | p90 | p95 | Median |",
                  "|---|---|---|---|---|---|---|"]
        if not table:
            lines.append("| (no such table) | 0 | 0 | - | - | - | - |")
        for name, row in table.items():
            label = labels[name] if labels else name
            lines.append(f"| {label} | {row['n']} | {row['missing']} | {ms(row['p50'])} | "
                         f"{ms(row['p90'])} | {ms(row['p95'])} | {ms(row['median'])} |")
        if labels:
            lines += ["", "A reply with no audio at all is counted under "
                      "\"Reply without any audio\" and left out of these times."]
    return "\n".join(lines) + "\n"


# The synthetic talk log: one turn of each kind, timings in ms. No real speech, names or text.
FIXTURE_TURNS = [
    # how, answered_by, actions (statuses), reply?, error?, timings
    ("key", "instant: clock", [], True, False,
     {"stt_ms": 180, "router_ms": 200, "audio_ms": 310, "output_ms": 340, "ack_ms": 40}),
    ("voice", "instant: system", [], True, False,
     {"endpoint_ms": 300, "stt_ms": 160, "router_ms": 190, "audio_ms": 280, "output_ms": 300}),
    ("key", "Claude", [], True, False,
     {"stt_ms": 200, "llm_ms": 650, "audio_ms": 1100, "output_ms": 1150}),
    ("voice", "Claude", [], True, False,
     {"endpoint_ms": 450, "stt_ms": 170, "llm_ms": 700, "audio_ms": 1250, "output_ms": 1290}),
    ("typed", "Claude", [], True, False, {"llm_ms": 600, "audio_ms": 980, "output_ms": 1000}),
    ("key", "Claude", ["ok"], True, False,
     {"stt_ms": 190, "llm_ms": 2400, "audio_ms": 3100, "output_ms": 3150}),
    ("key", "quiet", [], False, False, {"stt_ms": 150}),
    ("key", "Claude", [], True, False, {"stt_ms": 210, "llm_ms": 800}),
    ("key", "stop", [], False, False, {"stt_ms": 120}),
    ("voice", "Claude", [], True, False,
     {"endpoint_ms": 400, "stt_ms": 180, "llm_ms": 690, "audio_ms": 1200, "interrupt_ms": 230}),
    ("key", "Claude", ["error"], True, True, {"stt_ms": 220, "llm_ms": 900}),
    ("key", "confirmed", ["ok"], True, False, {"stt_ms": 140, "audio_ms": 400}),
    ("key", None, [], False, False, {"stt_ms": 130}),
    ("jarvis", "Claude", [], True, False, {"llm_ms": 500, "audio_ms": 900}),
]
FIXTURE_PERFORMANCE = [  # in the order of PERFORMANCE_COLUMNS
    (None, 180, None, 120, 30, 340),
    (300, 160, None, 90, 20, 600),
    (None, 200, 450, 450, 50, 1150),
    (450, 170, 530, None, 40, 1740),
]
FIXTURE_START = 1_765_800_000.0
COLUMN_TYPES = {"id": "INTEGER PRIMARY KEY", "ts": "REAL", "secs": "REAL", "how": "TEXT",
                "heard": "TEXT", "text": "TEXT", "answered_by": "TEXT", "actions": "TEXT",
                "reply": "TEXT", "error": "TEXT", "speech_chunking": "TEXT", "dollars": "REAL", "mic": "TEXT", "stt": "TEXT",
                "note": "TEXT", **dict(TURN_DETAILS)}


def write_fixture(path: Path, previous_schema: bool = False) -> Path:
    """A new SQLite file with the synthetic talk log. previous_schema: the turns table as it was
    before roadmap phase 5 (core/db.py add_missing_turn_columns adds the five newer columns), also
    without the repair plan's phase 04 timing columns."""
    columns = [column for column in TURN_COLUMNS
               if not (previous_schema
                       and column in (*NEW_TURN_COLUMNS, *TIMING_COLUMNS, *PRIVACY_COLUMNS,
                                      *SPEECH_COLUMNS, *TALK_LOG_COLUMNS))]
    details = "" if previous_schema else "".join(f", {name} {kind}" for name, kind in PERFORMANCE_DETAILS)
    db = sqlite3.connect(path)
    with db:
        types = ", ".join(f"{column} {COLUMN_TYPES.get(column, 'INTEGER')}" for column in columns)
        db.execute(f"CREATE TABLE turns ({types})")
        db.execute("CREATE TABLE performance (id INTEGER PRIMARY KEY, ts REAL, "
                   "endpoint_ms INTEGER, stt_ms INTEGER, model_ms INTEGER, tts_ms INTEGER, "
                   f"output_ms INTEGER, total_ms INTEGER, cpu REAL{details})")
        for number, (how, who, statuses, replied, failed, timings) in enumerate(FIXTURE_TURNS):
            row = {"ts": FIXTURE_START + number, "how": how, "secs": 1.5,
                   "heard": f"SYNTHETIC-HEARD-{number}", "text": f"SYNTHETIC-TEXT-{number}",
                   "answered_by": who,
                   "actions": json.dumps([{"id": f"call{index}", "name": "fake__tool",
                                           "args": {"q": "SYNTHETIC-ARG"}, "status": status}
                                          for index, status in enumerate(statuses)]),
                   "reply": f"SYNTHETIC-REPLY-{number}" if replied else "",
                   "error": "SYNTHETIC-ERROR" if failed else None, **timings}
            row = {key: value for key, value in row.items() if key in columns}
            db.execute(f"INSERT INTO turns ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                       tuple(row.values()))
        for number, values in enumerate(FIXTURE_PERFORMANCE):
            db.execute("INSERT INTO performance (ts, endpoint_ms, stt_ms, model_ms, tts_ms, "
                       "output_ms, total_ms, cpu) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (FIXTURE_START + number, *values, 5.0))
    db.close()
    return path


def load_corpus(path: Path = CORPUS_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def corpus_summary(corpus: dict) -> dict:
    """How many prompts of each kind and language the benchmark corpus has."""
    summary = {}
    for item in corpus["items"]:
        key = f"{item['kind']} ({item['language']})"
        summary[key] = summary.get(key, 0) + 1
    return dict(sorted(summary.items()))


def score_routes(corpus: dict, observed: dict[str, str]) -> dict:
    """observed: item id -> "instant" or "ai" (where the router sent it). An item passes when
    its route matches the expected one; missing observations are counted, not guessed."""
    passed, failed, missing = [], [], []
    for item in corpus["items"]:
        route = observed.get(item["id"])
        wanted = "instant" if item["expected_route"].startswith("instant") else "ai"
        if route is None:
            missing.append(item["id"])
        elif route == wanted:
            passed.append(item["id"])
        else:
            failed.append(item["id"])
    return {"total": len(corpus["items"]), "passed": passed, "failed": failed, "missing": missing}

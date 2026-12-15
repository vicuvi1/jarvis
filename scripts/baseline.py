"""The offline baseline: the same made-up turns and the same 30 sentences every time.

    python scripts/baseline.py                      # print the report
    python scripts/baseline.py --save report.md     # and save it
    python scripts/baseline.py --db data/jarvis.db  # this PC's measured turns instead

The default run uses a temporary folder only: no account, microphone, speakers, web, keyring or
real settings. Its times are SIMULATED (fixed numbers): they test the arithmetic, not the speed.
Real speed comes only from --db, which opens the talk log read-only and prints counts and times,
never words.
"""
import argparse
import asyncio
import json
import platform
import sqlite3
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import keyring
from keyring.backends.null import Keyring as NoKeyring
from loguru import logger

from brain.confirm import ConfirmGate
from brain.pipeline import RouterProcessor
from brain.router import Router
from core.db import connect
from core.latency import outcomes, read_rows, summary, turn_report
from core.paths import PROJECT_DIR
from core.plugin_manager import PluginManager
from core.settings import Settings

FIXTURE_VERSION = 1
CORPUS = Path(__file__).with_name("baseline_corpus.json")
START = 1_700_000_000
LAST = 100
STAGES = {"endpoint_ms": "Waiting for the end of speech", "stt_ms": "Speech recognition",
          "model_ms": "Model's first word", "tts_ms": "Voice synthesis",
          "output_ms": "Reaching the speakers", "total_ms": "Total"}

SAID = {"text": "made-up question", "reply": "made-up answer"}
# One turn per way a turn can end, and a few more. Every number is invented.
TURNS = [
    {"how": "key", "answered_by": "instant: clock", **SAID, "ack_ms": 40, "stt_ms": 200,
     "router_ms": 230, "audio_ms": 380, "output_ms": 420},
    {"how": "voice", "answered_by": "instant: timers", **SAID, "endpoint_ms": 300, "ack_ms": 35,
     "stt_ms": 180, "router_ms": 210, "audio_ms": 450, "output_ms": 500},
    {"how": "key", "answered_by": "Claude", **SAID, "ack_ms": 45, "stt_ms": 220, "llm_ms": 900,
     "audio_ms": 1300, "output_ms": 1360},
    {"how": "voice", "answered_by": "Claude", **SAID, "endpoint_ms": 300, "ack_ms": 50,
     "stt_ms": 240, "llm_ms": 1100, "audio_ms": 1600, "output_ms": 1660},
    {"how": "typed", "answered_by": "Claude", **SAID, "llm_ms": 1000, "audio_ms": 1440,
     "output_ms": 1500},
    # a slow tool
    {"how": "voice", "answered_by": "Claude", **SAID, "endpoint_ms": 300, "ack_ms": 40,
     "stt_ms": 210, "llm_ms": 4600, "audio_ms": 5120, "output_ms": 5200,
     "actions": '[{"id": "1", "name": "web__search", "args": {}, "status": "ok"}]'},
    # silent on purpose: not meant for Jarvis, and "stop"
    {"how": "voice", "answered_by": "quiet", "text": "made-up remark", "endpoint_ms": 400,
     "ack_ms": 40, "stt_ms": 190},
    {"how": "voice", "answered_by": "stop", "text": "stop", "endpoint_ms": 200, "ack_ms": 30,
     "stt_ms": 150, "interrupt_ms": 210},
    {"how": "key", "answered_by": "confirmed", "text": "yes", "reply": "made-up answer",
     "ack_ms": 40, "stt_ms": 160, "router_ms": 190, "audio_ms": 600, "output_ms": 650},
    # an answer without sound, a cancelled turn, no words, a failed request
    {"how": "key", "answered_by": "Claude", **SAID, "ack_ms": 40, "stt_ms": 200, "llm_ms": 950},
    {"how": "key", "answered_by": "Claude", "text": "made-up question", "ack_ms": 40,
     "stt_ms": 205},
    {"how": "key", "ack_ms": 40},
    {"how": "key", "answered_by": "Claude", "text": "made-up question", "ack_ms": 40,
     "stt_ms": 215, "error": "made-up error"},
    {"how": "jarvis", "answered_by": "Claude", **SAID, "llm_ms": 800, "audio_ms": 1200},
]
# The same spoken turns in the `performance` table, one without a synthesis time.
PERFORMANCE = [
    {"stt_ms": 200, "tts_ms": 150, "output_ms": 40, "total_ms": 420},
    {"endpoint_ms": 300, "stt_ms": 180, "tts_ms": 240, "output_ms": 50, "total_ms": 800},
    {"stt_ms": 220, "model_ms": 680, "tts_ms": 400, "output_ms": 60, "total_ms": 1360},
    {"endpoint_ms": 300, "stt_ms": 240, "model_ms": 860, "tts_ms": 500, "output_ms": 60,
     "total_ms": 1960},
    {"endpoint_ms": 300, "stt_ms": 210, "model_ms": 4390, "output_ms": 80, "total_ms": 5500},
]
# The table as it was before the timings of roadmap phase 5 (core/db.py TURN_TIMINGS).
PREVIOUS_SCHEMA = """CREATE TABLE turns (
    id INTEGER PRIMARY KEY, ts REAL, how TEXT, secs REAL, heard TEXT, text TEXT,
    answered_by TEXT, actions TEXT, reply TEXT, error TEXT,
    stt_ms INTEGER, llm_ms INTEGER, audio_ms INTEGER
)"""
PREVIOUS_TURNS = [
    {"how": "key", "answered_by": "instant: clock", **SAID, "stt_ms": 200, "audio_ms": 300},
    {"how": "key", "answered_by": "Claude", **SAID, "stt_ms": 250, "llm_ms": 1000,
     "audio_ms": 1500},
    {"how": "typed", "answered_by": "Claude", **SAID, "llm_ms": 800, "audio_ms": 1200},
]


def add_rows(db: sqlite3.Connection, table: str, rows: list[dict]):
    for number, row in enumerate(rows):
        values = {"ts": START + 60 * number, **row}
        db.execute(f"INSERT INTO {table} ({', '.join(values)}) "
                   f"VALUES ({', '.join('?' * len(values))})", tuple(values.values()))


def current_fixture(path: Path) -> sqlite3.Connection:
    db = connect(path)
    add_rows(db, "turns", TURNS)
    add_rows(db, "performance", PERFORMANCE)
    return db


def previous_fixture(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None)
    db.execute(PREVIOUS_SCHEMA)
    add_rows(db, "turns", PREVIOUS_TURNS)
    return db


def open_read_only(path: Path) -> sqlite3.Connection:
    """Not core.db.connect: that creates missing files and adds columns."""
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def load_corpus() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


APPS = ("notepad", "spotify")


def with_fake_commands(manager: PluginManager, ran: list):
    """Every plugin's real sentence patterns, but each command only writes down that it would
    have run. No plugin is started (setup), so nothing looks at the PC, the web or an account.
    protocols is left out: its commands are the ones the user saved."""

    def fake(name, intent):
        async def handler(match):
            app = match.groups.get("app")
            if app and app.lower() not in APPS:
                return None  # as the real "open ..." does with an app it doesn't know
            ran.append((f"{name}: {intent.examples[0]}", match.groups))
            return "Done."
        return handler

    manager.discover()
    for name, info in manager.plugins.items():
        if name == "protocols" or not info.manifest or not manager.is_enabled(name):
            continue
        info.plugin = manager._create_plugin(info)
        info.intents = manager._checked_intents(info.plugin.intents())
        info.tools = manager._checked_tools(name, info.plugin.tools())
        info.status = "loaded"
        for intent in info.intents:
            intent.handler, intent.prepare, intent.preview = fake(name, intent), None, None


async def check_item(item: dict, manager: PluginManager, ran: list) -> dict:
    """Sends one sentence through the real router and compares what happened with the corpus."""
    ran.clear()
    gate, handled = ConfirmGate(), []
    processor = RouterProcessor(Router(manager, gate), gate, lambda text: None,
                                on_handled=lambda kind, detail: handled.append(kind))

    async def push_frame(frame, direction=None):
        pass

    processor.push_frame = push_frame
    answered = await processor.handle(item["text"], typed=True)
    route = ("asks_first" if gate.waiting() else handled[0]) if answered else "model"
    fields = {key: value for _, groups in ran for key, value in groups.items()}
    problems = []
    if route != item["route"]:
        problems.append(f"went to {route}")
    if [command for command, _ in ran] != item.get("commands", []):
        problems.append(f"ran {[command for command, _ in ran]}")
    for key, value in item.get("fields", {}).items():
        if fields.get(key) != value:
            problems.append(f"{key} was {fields.get(key)!r}")
    if item.get("tool") and item["tool"] not in manager.safe_tools():
        problems.append(f"no safe tool {item['tool']}")
    return {"id": item["id"], "group": item["group"], "expected": item["route"], "route": route,
            "passed": not problems, "problems": "; ".join(problems)}


async def check_corpus(folder: Path) -> list[dict]:
    folder.mkdir(parents=True, exist_ok=True)
    db = connect(folder / "jarvis.db")
    manager = PluginManager(Settings(db), db, data_dir=folder / "plugins")
    ran = []
    try:
        with_fake_commands(manager, ran)
        return [await check_item(item, manager, ran) for item in load_corpus()["items"]]
    finally:
        for info in manager.plugins.values():
            if info.store:
                info.store.close()
        db.close()


def ms(value) -> str:
    return "-" if value is None else str(value)


def times_table(rows: list[tuple[str, dict]]) -> list[str]:
    lines = ["| Time (ms) | Applies to | Measured | Missing | Median | p50 | p90 | p95 |",
             "|---|---|---|---|---|---|---|---|"]
    for name, row in rows:
        lines.append(f"| {name} | {row['turns']} | {row['count']} | {row['missing']} "
                     f"| {ms(row['median'])} | {ms(row['p50'])} | {ms(row['p90'])} "
                     f"| {ms(row['p95'])} |")
    return lines


def timing_lines(db: sqlite3.Connection, title: str, last: int = LAST) -> list[str]:
    """Counts and times only, never what was said."""
    ended = outcomes(db, last)
    lines = [f"## {title}", "", (f"{ended['user_turns']} turns of the user, plus "
             f"{ended['by_jarvis']} that Jarvis began (not counted below)."), "",
             "| How it ended | Turns | Share |", "|---|---|---|"]
    for name, count in ended["counts"].items():
        share = f"{100 * count / ended['user_turns']:.0f} %" if ended["user_turns"] else "-"
        lines.append(f"| {name} | {count} of {ended['user_turns']} | {share} |")
    lines += ["", "From the talk log (`turns`):", ""]
    lines += times_table([(row["name"], row) for row in turn_report(db, last)])
    rows = read_rows(db, "performance", tuple(STAGES), last)
    lines += ["", "Spoken turns with sound (`performance`):", ""]
    lines += times_table([(label, summary([row[column] for row in rows]))
                          for column, label in STAGES.items()])
    return [*lines, ""]


def corpus_lines(rows: list[dict]) -> list[str]:
    corpus = load_corpus()
    lines = [f"## Benchmark sentences (corpus v{corpus['version']}, fake commands)", "",
             "| Group | Passed |", "|---|---|"]
    for group in ("local", "model", "tool"):
        results = [row["passed"] for row in rows if row["group"] == group]
        lines.append(f"| {group} | {sum(results)} of {len(results)} |")
    lines += ["", "| Id | Expected | Got | Result |", "|---|---|---|---|"]
    for row in rows:
        result = "pass" if row["passed"] else f"FAIL: {row['problems']}"
        lines.append(f"| {row['id']} | {row['expected']} | {row['route']} | {result} |")
    return [*lines, ""]


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], cwd=PROJECT_DIR, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def header(timing: str) -> list[str]:
    changed = " with uncommitted changes" if git("status", "--porcelain") else ""
    return ["# Jarvis baseline", "", f"- Times: **{timing}**",
            f"- Fixture version {FIXTURE_VERSION}, at most the newest {LAST} rows",
            f"- Source: {git('rev-parse', '--short', 'HEAD')}{changed}",
            (f"- {platform.system()} {platform.release()}, Python {platform.python_version()}, "
             f"Pipecat {version('pipecat-ai')}"),
            ("- Median: the conventional one. p50, p90, p95: nearest rank, rank = ceil(p x n). "
             "Missing measurements are left out and counted."), ""]


def report() -> str:
    """The offline report. The same code gives the same text every time."""
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        lines = header("SIMULATED, fixed numbers; not the speed of this PC")
        for make, title in ((current_fixture, "Made-up turns"),
                            (previous_fixture, "Made-up turns in an older database")):
            db = make(folder / f"{make.__name__}.db")
            lines += timing_lines(db, title)
            db.close()
        lines += corpus_lines(asyncio.run(check_corpus(folder / "corpus")))
    return "\n".join(lines)


def measured_report(path: Path, last: int) -> str:
    db = open_read_only(path)
    try:
        return "\n".join([*header("MEASURED on this PC, from its talk log"),
                          *timing_lines(db, f"The last {last} turns", last)])
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--save", type=Path, help="also write the report to this file")
    parser.add_argument("--db", type=Path, help="report a real jarvis.db instead, read-only")
    parser.add_argument("--last", type=int, default=LAST, help="with --db: how many turns")
    args = parser.parse_args()
    logger.remove()
    keyring.set_keyring(NoKeyring())
    text = measured_report(args.db, args.last) if args.db else report()
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

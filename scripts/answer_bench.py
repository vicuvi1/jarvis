"""Round 3 / 04: how long the useful answer takes, as one comparable table.

    python scripts/answer_bench.py                       # the offline fixture: made-up times, always the same
    python scripts/answer_bench.py --db data/jarvis.db   # real turns from the talk log (read only)
    python scripts/answer_bench.py --db data/jarvis.db --last 600 --split speech_chunking
    python scripts/answer_bench.py --markdown            # the table for a results file

Without --db everything is SYNTHETIC: it shows that the clock, the table and the counting work,
never how fast Jarvis is. With --db only counts, milliseconds and dollars are printed, never words.

One row per kind of reply, way of asking, language and warm / first after five quiet minutes.
"timed" answers are in p50 and p90; the others are counted by why they have no time. --split puts
the turns of each value of one recorded detail (speech_chunking, build, tts_engine) in rows of
their own, and with exactly two values says whether the second may replace the first (p90 at least
15 % lower, p50 at most 5 % higher, no more failures or cost, 30 timed answers on each side).

The real procedure for the PC and the phone is in documentation/phases/round3-04-results.md.
"""
import argparse
import random
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import latency

SPLITS = ("speech_chunking", "build", "tts_engine")
ENDPOINT = 260
# Made-up markers in ms from the end of the turn, the worked examples of speed-01 and round 3.
CASES = {
    "a simple local question": {
        "answered_by": "instant: clock", "route": "instant", "stt_ms": 170, "router_ms": 171,
        "answer_synthesis_ms": 172, "answer_ms": 541, "audio_ms": 541, "output_ms": 591, "answer_output_ms": 591},
    "a model explanation": {
        "answered_by": "Claude", "route": "model", "stt_ms": 170, "request_ms": 240, "llm_ms": 900,
        "answer_text_ms": 900, "synthesis_ms": 1050, "answer_synthesis_ms": 1050, "answer_ms": 1420,
        "audio_ms": 1420, "output_ms": 1470, "answer_output_ms": 1470},
    "a read-only tool with an acknowledgement": {
        "answered_by": "Claude", "route": "model+tools", "stt_ms": 170, "request_ms": 240, "llm_ms": 300,
        "synthesis_ms": 320, "filler_ms": 500, "audio_ms": 500, "output_ms": 550, "tool_ms": 700,
        "tool_done_ms": 5050, "answer_text_ms": 5400, "answer_synthesis_ms": 5600, "answer_ms": 6100,
        "answer_output_ms": 6200},
    "a long reply": {
        "answered_by": "Claude", "route": "model", "stt_ms": 170, "request_ms": 240, "llm_ms": 1100,
        "answer_text_ms": 1100, "synthesis_ms": 1900, "answer_synthesis_ms": 1900, "answer_ms": 2350,
        "audio_ms": 2350, "output_ms": 2400, "answer_output_ms": 2400},
}
WAYS = {"voice": ENDPOINT, "key": None, "typed": None}
WARM = 30


def fixture() -> list[dict]:
    """The offline turns: per case, way of asking and language one first answer after a pause and
    30 warm ones, the same every run. One cut, one failed and one timed-out answer are in it, so
    the table shows that they are counted and not timed."""
    dice, turns, ts = random.Random(4), [], 0.0
    for case in CASES.values():
        for how, endpoint in WAYS.items():
            for language in ("en", "ro"):
                ts += latency.PAUSE_SECS + 60
                for number in range(WARM + 1):
                    factor = 1.6 if number == 0 else dice.uniform(0.9, 1.25)
                    turn = dict.fromkeys(latency.WHY_COLUMNS) | case | {"how": how, "language": language, "ts": ts}
                    for name in turn:
                        if name.endswith("_ms") and turn[name] is not None:
                            turn[name] = round(turn[name] * factor)
                    if how == "typed":
                        turn["stt_ms"] = None
                    turn["endpoint_ms"] = endpoint
                    turns.append(turn)
                    ts += 20
    blank = dict.fromkeys(latency.WHY_COLUMNS) | {"how": "voice", "language": "en", "route": "model",
                                                  "answered_by": "Claude", "endpoint_ms": ENDPOINT}
    turns.append(blank | {"ts": ts + 20, "stt_ms": 170, "interrupt_ms": 210})
    turns.append(blank | {"ts": ts + 40, "stt_ms": 170, "error": "The AI service didn't answer."})
    turns.append(blank | {"ts": ts + 60, "stt_ms": 170, "error": "The AI service took too long to answer."})
    return turns


def phone_fixture():
    """Made-up sentence calls, as the phone would report them (core/latency.py `note_phone_timing`)."""
    latency.forget_phone_timings()
    dice = random.Random(4)
    for number in range(WARM):
        factor = dice.uniform(0.9, 1.25)
        marks = {"stop": 40, "sent": 60, "heard": 900, "text": 2300, "audio": 3400, "play": 3550}
        latency.note_phone_timing({"id": f"synthetic{number:03d}", "path": "socket", "outcome": "played",
                                   "marks": {name: round(ms * factor) for name, ms in marks.items()}}, now=float(number))
    latency.note_phone_timing({"id": "synthetic900", "path": "voice_note", "outcome": "phone_voice",
                               "marks": {"stop": 40, "sent": 1200, "text": 2600}}, now=900.0)
    latency.note_phone_timing({"id": "synthetic901", "path": "socket", "outcome": "cancelled",
                               "marks": {"stop": 40, "sent": 60}}, now=901.0)


def real_turns(path: Path, last: int, split: str | None) -> list[dict]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
    wanted = [*latency.WHY_COLUMNS, "ts", "language", "dollars", *([split] if split and split not in latency.WHY_COLUMNS else [])]
    columns = [column if column in have else f"NULL AS {column}" for column in wanted]
    kept = "WHERE COALESCE(text_kept, 1) = 1 " if "text_kept" in have else ""
    rows = db.execute(f"SELECT {', '.join(columns)} FROM turns {kept}ORDER BY id DESC LIMIT ?", (last,)).fetchall()
    return [dict(zip(wanted, row, strict=True)) for row in reversed(rows)]


def tables(turns: list[dict], split: str | None) -> dict[str, list[dict]]:
    """The table of all turns, or one per value of the split column."""
    if not split:
        return {"": latency.answer_table(turns)}
    values = sorted({str(turn.get(split) or "unknown") for turn in turns})
    return {value: latency.answer_table([turn for turn in turns if str(turn.get(split) or "unknown") == value])
            for value in values}


def left_out(row: dict) -> str:
    words = {"cancelled": "cut", "failed": "failed", "timeout": "timed out", "missing": "no time",
             "invalid": "times out of order", "legacy": "older build"}
    return ", ".join(f"{row[why]} {word}" for why, word in words.items() if row[why]) or "-"


def lines(table: list[dict], markdown: bool) -> list[str]:
    def ms(value):
        return "-" if value is None else f"{value}"

    cells = [(row["route"], row["how"], latency.STARTS[row["start"]], row["language"], row["state"], str(row["n"]),
              ms(row["p50"]), ms(row["p90"]), str(row["n"] - row["written"]), left_out(row), f"{row['dollars']:.4f}")
             for row in table]
    heads = ("Reply", "Asked by", "Counted from", "Language", "State", "Timed", "p50 ms", "p90 ms",
             "Ready only", "Not timed", "Dollars")
    if markdown:
        return ["| " + " | ".join(heads) + " |", "|" + "---|" * len(heads), *("| " + " | ".join(row) + " |" for row in cells)]
    widths = [max(len(row[i]) for row in [heads, *cells]) for i in range(len(heads))]
    return ["  ".join(text.ljust(width) for text, width in zip(row, widths, strict=True)) for row in [heads, *cells]]


def verdicts(found: dict[str, list[dict]]) -> list[str]:
    """With two values of the split: may the second replace the first, row by row."""
    if len(found) != 2:
        return []
    (first, before), (second, after) = found.items()
    kind = ("route", "how", "start", "language", "state")
    said = []
    for row in before:
        other = next((one for one in after if all(one[key] == row[key] for key in kind)), None)
        if other and row["n"] and other["n"]:
            yes, why = latency.better(row, other)
            said.append(f"{row['route']}, {row['how']}, {row['language']}, {row['state']}: "
                        f"{second} {'may replace' if yes else 'does not replace'} {first} ({why}).")
    return said


def slowest(turns: list[dict]) -> list[str]:
    """Where the time of the slowest timed answer went, marker by marker."""
    timed = [(result["ms"], turn) for turn in turns if (result := latency.useful_result(turn))["outcome"] == "timed"]
    if not timed:
        return ["No timed answer."]
    total, turn = max(timed, key=lambda one: one[0])
    info = latency.breakdown(turn) or {"parts": []}
    said = [f"The slowest timed answer: {total} ms from {latency.basis_of(turn)} ({latency.route_of(turn)}, {turn['how']})."]
    said += [f"  {part['label']}: {part['ms']} ms ({part['state']})" for part in info["parts"] if part["ms"] is not None]
    return said


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, help="a jarvis.db with real turns (opened read only)")
    parser.add_argument("--last", type=int, default=600, help="how many of the newest turns")
    parser.add_argument("--split", choices=SPLITS, help="compare the turns by this recorded detail")
    parser.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    turns = real_turns(args.db, args.last, args.split) if args.db else fixture()
    print("REAL turns from the talk log." if args.db else
          "SYNTHETIC: made-up times that are the same on every run. Not how fast Jarvis is.")
    found = tables(turns, args.split)
    for value, table in found.items():
        if value:
            print(f"\n{args.split} = {value}")
        print("\n".join(lines(table, args.markdown)))
    print("\n".join(["", *verdicts(found), *slowest(turns)]))
    if not args.db:
        phone_fixture()
        phone = latency.phone_answers()
        print(f"\nSentence calls on the phone (SYNTHETIC, the phone's own clock): {phone['timed']} timed, "
              f"p50 {phone['p50']} ms, p90 {phone['p90']} ms, most in {phone['largest']['label']} "
              f"({phone['largest']['ms']} ms); not timed: {phone['not_timed']}. Live calls: not measured.")
        latency.forget_phone_timings()


if __name__ == "__main__":
    main()

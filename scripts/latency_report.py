"""How fast Jarvis is, from the talk log: p50, p90 and p95 per step over the last turns.

Times are in milliseconds. "Turns" counts the turns that have the time; "missing" the
turns of that kind without it (not measured, or markers out of order) and "errors" the
turns of that kind that ended in an error. "Met" is the share of the times under the p50
target: local steps (instant replies) and model replies have their own targets. A hands-free
turn whose end of speech is unknown is counted from the end of the turn ("from release").

    python scripts/latency_report.py            # the last 100 turns
    python scripts/latency_report.py --last 300 --markdown   # a table for PLAN.md
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.db import connect
from core.latency import turn_report


def ms(value) -> str:
    return "-" if value is None else f"{value} ms"


def target(row: dict) -> str:
    parts = []
    if row["p50_target"]:
        parts.append(f"p50 < {row['p50_target']} ms")
    if row["p90_target"]:
        parts.append(f"p90 < {row['p90_target']} ms")
    return ", ".join(parts)


def met(row: dict) -> str:
    checks = [(row["p50"], row["p50_target"]), (row["p90"], row["p90_target"])]
    checks = [(value, goal) for value, goal in checks if goal]
    if not checks or any(value is None for value, _ in checks):
        return ""
    return "yes" if all(value < goal for value, goal in checks) else "no"


def share(row: dict) -> str:
    return "-" if row["met"] is None else f"{row['met']} %"


def counts(row: dict) -> str:
    text = f"{row['count']} turns, {row['missing']} missing, {row['failed']} errors"
    if row["release_only"]:
        text += f", {row['release_only']} from release"
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--last", type=int, default=100, help="how many turns (newest first)")
    parser.add_argument("--markdown", action="store_true", help="print a Markdown table")
    parser.add_argument("--db", type=Path, help="another jarvis.db")
    args = parser.parse_args()
    db = connect(args.db) if args.db else connect()
    rows = turn_report(db, args.last)
    if args.markdown:
        print("| Step | Turns | Missing | Errors | p50 | p90 | p95 | Target | Under p50 target | Met |\n"
              "|---|---|---|---|---|---|---|---|---|---|")
        for row in rows:
            print(f"| {row['name']} | {row['count']} | {row['missing']} | {row['failed']} "
                  f"| {ms(row['p50'])} | {ms(row['p90'])} | {ms(row['p95'])} | {target(row)} "
                  f"| {share(row)} | {met(row)} |")
        return
    for row in rows:
        print(f"{row['name']:<50} p50 {ms(row['p50']):>8}  p90 {ms(row['p90']):>8}  "
              f"p95 {ms(row['p95']):>8}  ({counts(row)})  {target(row)} {met(row)}")


if __name__ == "__main__":
    main()

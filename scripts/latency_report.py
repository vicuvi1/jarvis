"""How fast Jarvis is, from the talk log: p50 and p90 per step over the last turns.

    python scripts/latency_report.py            # the last 100 turns
    python scripts/latency_report.py --last 300 --markdown   # a table for PLAN.md
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.db import connect  # noqa: E402
from core.latency import turn_report  # noqa: E402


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


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--last", type=int, default=100, help="how many turns (newest first)")
    parser.add_argument("--markdown", action="store_true", help="print a Markdown table")
    parser.add_argument("--db", type=Path, help="another jarvis.db")
    args = parser.parse_args()
    db = connect(args.db) if args.db else connect()
    rows = turn_report(db, args.last)
    if args.markdown:
        print("| Step | Turns | p50 | p90 | Target | Met |\n|---|---|---|---|---|---|")
        for row in rows:
            print(f"| {row['name']} | {row['count']} | {ms(row['p50'])} | {ms(row['p90'])} "
                  f"| {target(row)} | {met(row)} |")
        return
    for row in rows:
        print(f"{row['name']:<50} {row['count']:>4} turns  p50 {ms(row['p50']):>8}  "
              f"p90 {ms(row['p90']):>8}  {target(row)} {met(row)}")


if __name__ == "__main__":
    main()

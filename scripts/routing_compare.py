"""Phase 08: how the zero-AI router handles the routing corpus, as a table with denominators.

    python scripts/routing_compare.py                       # all items, this checkout
    python scripts/routing_compare.py --split eval          # only the reserved evaluation items
    python scripts/routing_compare.py --json new.json       # also save the raw results
    python scripts/routing_compare.py --against old.json    # old next to new (same corpus)
    python scripts/routing_compare.py --failures            # list the items that went wrong

Offline: every plugin is loaded against a temporary database with fake speakers, a fake media
player and an in-memory keyring (tests/routing_harness.py). Nothing is said yes to, nothing
reaches the network or the AI. The corpus is synthetic (tests/fixtures/routing_corpus.json).
Times are this machine's, with fake tools: routing ms is RouterProcessor.handle minus the time in
plugin handlers ("tool ms"). Speech start is not measured here (it needs the voice on the PC).
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loguru import logger

from tests import routing_harness as harness


def side_by_side(corpus: dict, old: list[dict], new: list[dict], group: str) -> str:
    keys = ("route_ok", "target_ok", "false_action", "clarification", "unneeded_model",
            "wrongly_local", "instant")
    before, after = harness.summary(corpus, old, group), harness.summary(corpus, new, group)
    lines = [f"| {group} | n | correct route | correct target | false action | clarification | "
             "unneeded AI call | caught locally but meant for AI | answered locally | "
             "routing ms (median) old → new |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for name in sorted(set(before) | set(after)):
        a, b = before.get(name), after.get(name)
        cells = []
        for key in keys:
            n_key = "target_n" if key == "target_ok" else "n"
            cells.append(f"{a[key]}/{a[n_key]} → {b[key]}/{b[n_key]}")
        times = f"{harness.ms(a['routing_ms'])} → {harness.ms(b['routing_ms'])}"
        lines.append(f"| {name} | {b['n']} | " + " | ".join(cells) + f" | {times} |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", default="all", choices=("all", "dev", "eval"))
    parser.add_argument("--json", type=Path, help="save the raw results here")
    parser.add_argument("--against", type=Path, help="results of the old code (--json output)")
    parser.add_argument("--failures", action="store_true", help="list the items that went wrong")
    parser.add_argument("--growth", action="store_true", help="Save this build's full score for Growth")
    args = parser.parse_args()
    if args.growth and args.split != "all":
        parser.error("Growth needs the full exam.")
    logger.remove()
    corpus = harness.load_corpus()
    results = asyncio.run(harness.run_corpus(corpus, args.split))
    if args.growth:
        from core.build import build_id
        from plugins.growth.report import EXAM

        items = {item["id"]: item for item in corpus["items"]}
        verdicts = [harness.judge(items[row["id"]], row) for row in results]
        correct = sum(v["target_ok"] and not v["false_action"] for v in verdicts)
        EXAM.parent.mkdir(parents=True, exist_ok=True)
        EXAM.write_text(json.dumps({"build": build_id(), "correct": correct, "total": len(results)}),
                        encoding="utf-8")
    if args.json:
        args.json.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print(f"Corpus {corpus['version']}, split {args.split}: {len(results)} sentences\n")
    if args.against:
        wanted = {result["id"] for result in results}
        old = [row for row in json.loads(args.against.read_text(encoding="utf-8"))
               if row["id"] in wanted]
        print(side_by_side(corpus, old, results, "intent"), "\n")
        print(side_by_side(corpus, old, results, "kind"))
    else:
        print(harness.format_table(harness.summary(corpus, results, "intent"), "By intent"), "\n")
        print(harness.format_table(harness.summary(corpus, results, "kind"), "By kind"))
    if args.failures:
        items = {item["id"]: item for item in corpus["items"]}
        print("\nWent wrong:")
        for result in results:
            verdict = harness.judge(items[result["id"]], result)
            if not (verdict["route_ok"] and verdict["target_ok"]) or verdict["false_action"]:
                item = items[result["id"]]
                print(f"  {item['id']} ({item['kind']}) expected {item['expect']['route']}, "
                      f"got {result['route']}: {item['text']}")


if __name__ == "__main__":
    main()

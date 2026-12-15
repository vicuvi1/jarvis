"""The repair plan's baseline report (phase 01): how turns ended and how long they took.

    python scripts/baseline.py                       # synthetic fixture, simulated timings
    python scripts/baseline.py --previous-schema     # the same on the older turns table
    python scripts/baseline.py --db data/jarvis.db   # a real talk log, read only
    python scripts/baseline.py --json                # the numbers as JSON

Offline: no accounts, devices, network or paid services. With --db only counts and
milliseconds are printed, never what was said. Same fixture, same output, every run.
Routing the benchmark corpus needs the app's packages: pytest tests/test_baseline_corpus.py
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import baseline


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--db", type=Path, help="a jarvis.db to read (never written)")
    parser.add_argument("--last", type=int, help="only the newest N turns")
    parser.add_argument("--previous-schema", action="store_true",
                        help="build the fixture with the turns table from before roadmap phase 5")
    parser.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    args = parser.parse_args()
    corpus = baseline.load_corpus()
    with tempfile.TemporaryDirectory() as folder:
        if args.db:
            db, source = baseline.open_read_only(args.db), "database copy"
        else:
            path = baseline.write_fixture(Path(folder) / "fixture.db", args.previous_schema)
            db, source = baseline.open_read_only(path), "fixture"
        try:
            result = baseline.report(db, args.last, source)
        finally:
            db.close()
    result["fixture_version"] = baseline.FIXTURE_VERSION if not args.db else None
    result["corpus"] = {"version": corpus["version"], "items": baseline.corpus_summary(corpus)}
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    print(baseline.markdown(result), end="")
    print(f"\n## Inputs\n\n- Fixture: {result['fixture_version'] or 'not used (real database)'}"
          f"\n- Corpus: {corpus['version']}, "
          + ", ".join(f"{name}: {count}" for name, count in result["corpus"]["items"].items()))


if __name__ == "__main__":
    main()

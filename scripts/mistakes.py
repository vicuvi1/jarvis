"""Show what Jarvis got wrong and could do better since the last review, most frequent kind first.

    .\\.venv\\Scripts\\python scripts\\mistakes.py            (Jarvis.exe's database)
    .\\.venv\\Scripts\\python scripts\\mistakes.py --reviewed  (close them: next time only new ones)
    .\\.venv\\Scripts\\python scripts\\mistakes.py --db data\\jarvis.db

The "Copy report" button in the talk log gives the same text.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.db import connect
from core.mistakes import report, review

EXE_DB = Path(os.environ.get("LOCALAPPDATA", "")) / "Jarvis" / "data" / "jarvis.db"

parser = argparse.ArgumentParser()
parser.add_argument("--db", type=Path, default=EXE_DB)
parser.add_argument("--reviewed", action="store_true")
args = parser.parse_args()
if not args.db.exists():
    sys.exit(f"No database at {args.db}")
sys.stdout.reconfigure(encoding="utf-8")
db = connect(args.db)
print(f"{review(db)} entries closed." if args.reviewed else report(db))

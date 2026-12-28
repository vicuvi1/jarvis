"""One real unattended review of this checkout, on an empty profile, and its receipt.

    python scripts/growth_live_check.py                    prints the receipts as JSON
    python scripts/growth_live_check.py --out <file.json>  also writes them there

What it does: a throwaway folder with empty databases, the real source tree of this checkout, the real checks
(code rules and, when Playwright is here, the screens in a browser process of their own), no model, no
account, no chat. The review queue is asked twice: now, and with the clock eight days on, where nothing
changed and everything is reused. This exercises the due decision, the checks and the receipts; it is not
continuous operation of the app. Paths of this PC are not in what it prints.
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import change_lock
from core.build import build_id
from core.db import connect, open_shared
from plugins.growth import center, screens
from plugins.growth.watcher import Watcher

ROOT = Path(__file__).resolve().parent.parent
DAY = 86400


def receipt(watcher) -> dict:
    run = watcher.page("runs")["items"][0]
    whole = watcher.page("receipt", {"run_id": run["run_id"]})
    over = watcher.page("overview")
    return {"kind": run["kind"], "outcome": run["outcome"], "active_ms": run["active_ms"], "files_inspected": run["files_inspected"],
            "journeys": run["journeys"], "model_requests": run["cost"]["attempts"], "charged_microusd": run["cost"]["cash_microusd"],
            "tested": over["tested"]["words"], "coverage": over["coverage"]["words"], "areas": over["matrix"]["words"],
            "steps": [{"seq": event["seq"], "kind": event["kind"], "elapsed_ms": event["elapsed_ms"]} for event in whole["events"]],
            "checks": [{"check": one["check"], "state": one.get("state") or ("reused" if one["reused"] else "checked")}
                       for one in watcher.page("view")["review"]["last"]["checked"]],
            "findings": [{"rule": one["rule"], "confidence": one["confidence"]} for one in watcher.page("view")["review"]["findings"]]}


def main(out: Path | None):
    with tempfile.TemporaryDirectory(prefix="jarvis-live-check-") as folder:
        folder = Path(folder)
        center.FOLDER = folder / "growth"
        change_lock.folder = lambda: folder / "growth" / "versions"
        db, store = connect(folder / "empty.db"), open_shared(folder / "growth.db")
        clock = SimpleNamespace(now=time.time())
        watcher = Watcher(SimpleNamespace(main_db=db, store=store, is_private=lambda: False))
        watcher.clock = lambda: clock.now
        watcher.page("review_source", str(ROOT))
        watcher.page("review_auto", True)
        made = {"build": build_id(), "screens_possible": not screens.available(ROOT), "receipts": []}
        try:
            for days in (0, 8):
                clock.now += days * DAY
                watcher.look_at_source()
                watcher.review()
                made["receipts"].append(receipt(watcher) | {"clock": f"+{days} days"})
        finally:
            store.close()
            db.close()
    text = json.dumps(made, indent=1)
    assert str(ROOT) not in text and str(Path.home()) not in text
    if out:
        out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    asked = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    asked.add_argument("--out", type=Path)
    main(asked.parse_args().out)

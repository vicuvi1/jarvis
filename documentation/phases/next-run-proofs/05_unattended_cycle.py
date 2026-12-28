"""Ticket 05: one UI defect found and retested by Growth with nobody talking to Jarvis.

Run from a disposable copy of the checkout in which the 0.12.2 Dot defect is put back (the old
ui/web/focus.js). The real GrowthPlugin with its real checks (the code check and the journeys, walked in
their own process), an empty profile, a made-up clock for the minutes. No chat turn, no model, no network.
The repair between the two reviews is done by this script (it writes the fixed file): Growth finds and
retests, it does not write code."""
import asyncio
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, ".")
import psutil

from core import build
from core.bus import EventBus
from core.db import connect, open_shared
from plugins.growth import manifest, source_watch
from plugins.growth import plugin as growth_plugin

FIXED = Path(sys.argv[1]).read_text(encoding="utf-8")  # the repaired ui/web/focus.js
START = datetime(2026, 12, 28, 3, 0).timestamp()        # 03:00: the owner is asleep


async def main():
    tmp = Path(tempfile.mkdtemp(prefix="growth-cycle-"))
    saved = {"review_quiet_from": 0, "review_quiet_until": 0}
    ctx = SimpleNamespace(main_db=connect(tmp / "main.db"), store=open_shared(tmp / "growth.db"), bus=EventBus(),
                          is_private=lambda: False, settings=SimpleNamespace(get=saved.get))
    manifest.packed = lambda: None
    growth_plugin.idle_secs = lambda: 3600
    psutil.sensors_battery = lambda: SimpleNamespace(power_plugged=True, percent=100)
    psutil.cpu_percent = lambda interval=None: 2.0
    assert manifest.RUNNING_FROM == build.ROOT == Path.cwd(), "run it from the disposable checkout"
    clock = SimpleNamespace(now=START)
    plugin = growth_plugin.GrowthPlugin(ctx)
    await plugin.setup()
    plugin.task.cancel()
    watcher = plugin.watcher
    watcher.clock = lambda: clock.now
    watcher.page("review_auto", True)
    timeline = []

    async def minute(offset, what=""):
        clock.now = START + offset
        began = time.monotonic()
        await plugin.tick()
        runs = ctx.store.execute("SELECT kind, outcome, found FROM review_runs ORDER BY started").fetchall()
        room = watcher.page("view")["review"]
        dot = [one["rule"] for one in room["findings"] if one["rule"].startswith("ink.dot")]
        walked = {one["check"].removeprefix("journey."): one.get("state") or ("reused" if one["reused"] else "checked")
                  for one in (room["last"] or {}).get("checked", []) if one["check"].startswith("journey.")}
        line = {"t_plus_s": offset, "what": what, "tick_real_s": round(time.monotonic() - began, 1),
                "reviews": [f"{kind}:{outcome}" for kind, outcome, _ in runs], "dot_findings": dot, "journeys": walked,
                "source": source_watch.state(ctx.store)["seen"][:8]}
        timeline.append(line)
        print(json.dumps(line))

    await minute(0, "Growth is switched on; the first review")
    Path("ui/web/focus.js").write_text(FIXED, encoding="utf-8")
    await minute(60, "the file is repaired on disk (by this script)")
    await minute(659, "one second before ten quiet minutes")
    await minute(660, "ten quiet minutes: the changed files are due")
    await minute(720, "the review of the change")
    await minute(780, "nothing new")
    await minute(3600, "an hour later, nothing new")
    print("chat turns:", ctx.main_db.execute("SELECT COUNT(*) FROM history").fetchone()[0],
          "| talk log rows:", ctx.main_db.execute("SELECT COUNT(*) FROM turns").fetchone()[0],
          "| model calls:", ctx.main_db.execute("SELECT COUNT(*) FROM usage").fetchone()[0],
          "| model attempts in Growth's ledger:", ctx.store.execute("SELECT COUNT(*) FROM model_attempts").fetchone()[0])
    for run_id, kind, outcome, journeys in ctx.store.execute("SELECT run_id, kind, outcome, journeys FROM runs ORDER BY requested"):
        print("receipt", run_id[:8], kind, outcome, "journeys walked:", journeys)
    await plugin.teardown()


asyncio.run(main())

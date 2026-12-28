"""Ticket 05: does Growth notice a second edit and a new file, and when does it ask for a review?
A disposable git checkout and an empty profile, the real GrowthPlugin, a made-up clock. No chat, no model.
Run from the repository root; works on the code before and after the fix."""
import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, ".")
import psutil

from core import build
from core.bus import EventBus
from core.db import connect, open_shared
from plugins.growth import manifest, planner, reviews
from plugins.growth import plugin as growth_plugin


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True)


async def main():
    tmp = Path(tempfile.mkdtemp(prefix="growth-proof-"))
    tree = tmp / "checkout"
    (tree / "core").mkdir(parents=True)
    (tree / "pyproject.toml").write_text('[project]\nname = "jarvis"\nversion = "0.0.1"\n')
    (tree / "core" / "build.py").write_text("ROOT = None\n")
    (tree / "core" / "one.py").write_text("VALUE = 1\n")
    git(tree, "init", "-q")
    git(tree, "add", "-A")
    git(tree, "commit", "-q", "-m", "start")

    clock = SimpleNamespace(now=0.0)
    saved = {"review_quiet_from": 0, "review_quiet_until": 0}
    ctx = SimpleNamespace(main_db=connect(tmp / "main.db"), store=open_shared(tmp / "growth.db"), bus=EventBus(),
                          is_private=lambda: False, settings=SimpleNamespace(get=saved.get))
    build.build_id = lambda: "b1"
    manifest.packed = lambda: None
    manifest.RUNNING_FROM = tree
    growth_plugin.idle_secs = lambda: 3600  # the owner is away
    psutil.sensors_battery = lambda: SimpleNamespace(power_plugged=True, percent=100)
    psutil.cpu_percent = lambda interval=None: 2.0
    reviews.sources = lambda: [("code", lambda scope: {"findings": [], "checked": [
        {"check": "code", "what": "stand-in", "reused": False}], "evidence": "runtime"})]
    plugin = growth_plugin.GrowthPlugin(ctx)
    await plugin.setup()
    plugin.task.cancel()
    watcher = plugin.watcher
    watcher.clock = lambda: clock.now
    watcher.page("review_auto", True)
    watcher.review()  # the first review, so that only a change can ask for the next one

    def facts(at):
        clock.now = at
        if hasattr(watcher, "look_at_source"):
            watcher.look_at_source()
        found = plugin.pc_facts(at)
        return found["source_digest"], found["digest_since"]

    def asked(at):
        clock.now = at
        if hasattr(watcher, "look_at_source"):
            watcher.look_at_source()
        return [job["type"] for job in planner.due(ctx.store, at, plugin.pc_facts(at)) if job["type"] == "changed_files"]

    print("clean checkout          t=0   ", facts(0))
    (tree / "core" / "one.py").write_text("VALUE = 2\n")
    print("first edit              t=60  ", facts(60))
    (tree / "core" / "one.py").write_text("VALUE = 3\n")
    print("second edit             t=500 ", facts(500))
    (tree / "core" / "two.py").write_text("NEW = True\n")
    print("new untracked file      t=550 ", facts(550))
    for at in (660, 1149, 1150):
        print(f"a changed-files review is due at t={at}:", bool(asked(at)))
    ctx.store.close()
    ctx.main_db.close()


asyncio.run(main())

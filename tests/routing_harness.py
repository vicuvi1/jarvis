"""Phase 08: sends the routing corpus (tests/fixtures/routing_corpus.json) through the real
RouterProcessor.handle with every plugin loaded, and records what happened.

Everything outward is a fake: a temporary database, fake speakers (level 50, not muted), a fake
media player that only counts, no app list, an in-memory keyring, no Windows tasks. Nothing is
ever said yes to, so a "confirm" route only opens a question. Used by tests/test_routing_phase08.py
and scripts/routing_compare.py (which also runs it on older code for the before/after table).
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from statistics import median
from types import SimpleNamespace
from unittest import mock

import keyring

import tests.conftest as stand_ins

ROOT = Path(__file__).resolve().parent.parent
CORPUS_FILE = ROOT / "tests" / "fixtures" / "routing_corpus.json"
PLUGINS_DIR = ROOT / "plugins"
APPS = [{"Name": "Notepad", "AppID": "Microsoft.WindowsNotepad!App"}]
ACTION_ROUTES = ("instant", "confirm")


def load_corpus(path: Path = CORPUS_FILE) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


class FakeSpeakers:
    """The speakers' endpoint: every write is counted."""

    def __init__(self, level: int = 50, muted: bool = False):
        self.level, self.muted, self.writes = level / 100, int(muted), 0

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def SetMasterVolumeLevelScalar(self, level, context):
        self.level, self.writes = level, self.writes + 1

    def SetMute(self, muted, context):
        self.muted, self.writes = muted, self.writes + 1

    def GetMute(self):
        return self.muted


class Fakes:
    """What a routed sentence could change: alarm rows, the speakers and the media player."""

    def __init__(self):
        self.speakers = FakeSpeakers()
        self.media: list[str] = []

    def reset(self, start: dict):
        self.speakers.__init__(start.get("volume", 50), start.get("muted", False))
        self.media.clear()


class Harness:
    """All plugins loaded once; each sentence gets a fresh RouterProcessor and confirm gate."""

    def __init__(self):
        self.stack = ExitStack()
        self.fakes = Fakes()
        self.tool_secs = 0.0
        self.ran: list[str] = []

    async def __aenter__(self):
        from core.db import connect
        from core.plugin_manager import PluginManager
        from core.settings import Settings

        os.environ["JARVIS_NO_WINDOWS_TASKS"] = "1"
        keyring.set_keyring(stand_ins.MemoryKeyring())
        self.tmp = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        patch = self.stack.enter_context
        patch(mock.patch.object(subprocess, "run",
                                lambda *a, **k: SimpleNamespace(stdout=json.dumps(APPS))))
        patch(mock.patch("pycaw.pycaw.AudioUtilities.GetSpeakers",
                         lambda: SimpleNamespace(EndpointVolume=self.fakes.speakers)))
        self.db = connect(self.tmp / "jarvis.db")
        settings = Settings(self.db)
        settings.set("confirm_simple", True)
        self.manager = PluginManager(settings, self.db, plugins_dir=PLUGINS_DIR,
                                     data_dir=self.tmp / "d")
        await self.manager.load_all()
        patch(mock.patch.object(sys.modules["jarvis_plugin_system"], "open_windows", list))
        patch(mock.patch.object(sys.modules["jarvis_plugin_files"], "default_folders", list))
        media = self.manager.plugins["media"].plugin

        async def control(action):
            self.fakes.media.append(action)
            return {"pause": "Paused.", "play": "Playing.", "next": "Next.",
                    "previous": "Previous."}[action]

        patch(mock.patch.object(media, "control", control))
        run_intent = self.manager.run_intent

        async def timed_run_intent(info, intent, match):
            started = time.perf_counter()
            try:
                return await run_intent(info, intent, match)
            finally:
                self.tool_secs += time.perf_counter() - started
                self.ran.append(f"{info.name}.{getattr(intent.handler, '__name__', 'intent')}")

        patch(mock.patch.object(self.manager, "run_intent", timed_run_intent))
        return self

    async def __aexit__(self, *exc):
        await self.manager.teardown_all()
        self.db.close()
        self.stack.close()

    def timers(self) -> list[tuple[int, str]]:
        store = self.manager.plugins["timers"].store
        return [(row[0], row[1]) for row in store.execute("SELECT id, due FROM alarms")]

    async def run(self, item: dict, start: dict) -> dict:
        """What one sentence did: route, plugin, handlers run, approval opened, changes made
        (timers added, speaker writes, media calls) and where the time went."""
        from brain.confirm import ConfirmGate
        from brain.pipeline import RouterProcessor
        from brain.router import Router

        self.fakes.reset(start)
        before = {row_id for row_id, _ in self.timers()}
        gate, said, handled = ConfirmGate(), [], []
        processor = RouterProcessor(Router(self.manager, gate), gate, said.append)
        processor.on_handled = lambda kind, detail: handled.append((kind, detail))

        async def push_frame(frame, direction=None):
            return None

        processor.push_frame = push_frame
        self.tool_secs, self.ran = 0.0, []
        started = time.perf_counter()
        local = await processor.handle(item["text"], local=True)
        total = time.perf_counter() - started
        now = time.time()
        added = [round(float(due) - now) for row_id, due in self.timers() if row_id not in before]
        waiting = gate.voice_waiting
        kind, plugin = handled[0] if handled else ("", "")
        reply = said[0] if said else ""
        if not local:
            route = "ai"
        elif kind == "stop":
            route = "stop"
        elif waiting:
            route = "confirm"
        elif reply.rstrip().endswith("?") and not self.ran:
            route = "clarify"
        else:
            route = "instant" if kind == "instant" else kind or "other"
        return {
            "id": item["id"], "route": route, "plugin": plugin if local else "",
            "handlers": list(self.ran), "reply": reply,
            "tool": waiting.tool if waiting else "", "question": waiting.prompt if waiting else "",
            "timers_added": added, "speaker_writes": self.fakes.speakers.writes,
            "media_calls": list(self.fakes.media),
            "total_ms": total * 1000, "tool_ms": self.tool_secs * 1000,
            "routing_ms": (total - self.tool_secs) * 1000,
        }


async def run_corpus(corpus: dict | None = None, split: str | None = None) -> list[dict]:
    corpus = corpus or load_corpus()
    items = [item for item in corpus["items"] if split in (None, "all", item["split"])]
    async with Harness() as harness:
        assert harness.manager.plugins["system"].plugin.ctx.settings.get("volume_step") == (
            corpus["start"]["volume_step"]), "the corpus expects the default volume step"
        return [await harness.run(item, corpus["start"]) for item in items]


def mutations(observed: dict) -> int:
    """Changes really made: timers added, speaker writes, media commands."""
    return len(observed["timers_added"]) + observed["speaker_writes"] + len(observed["media_calls"])


def judge(item: dict, observed: dict) -> dict:
    """Scores one sentence against what the corpus expects."""
    expect = item["expect"]
    route_ok = observed["route"] == expect["route"]
    target_ok = route_ok
    if route_ok and expect.get("plugin"):
        target_ok = observed["plugin"] == expect["plugin"]
    if target_ok and expect.get("handler"):
        target_ok = observed["handlers"] == [f"{expect['plugin']}.{expect['handler']}"]
    if target_ok and "timer_secs" in expect:
        added = observed["timers_added"]
        target_ok = len(added) == 1 and abs(added[0] - expect["timer_secs"]) <= 2
    if target_ok and expect.get("tool"):
        target_ok = observed["tool"] == expect["tool"]
    if target_ok and "level" in expect:
        target_ok = f"to {expect['level']} percent" in observed["question"]
    if target_ok and "media_calls" in expect:
        target_ok = len(observed["media_calls"]) == expect["media_calls"]
    changed = mutations(observed)
    allowed = expect["route"] == "instant" and (
        "timer_secs" in expect and changed == 1 and len(observed["timers_added"]) == 1
        or "media_calls" in expect and changed == expect["media_calls"])
    asked_wrongly = observed["route"] == "confirm" and expect["route"] != "confirm"
    return {
        "route_ok": route_ok,
        "target_ok": target_ok,
        "false_action": (changed > 0 and not (allowed and target_ok)) or asked_wrongly,
        "mutations": changed,
        "clarification": observed["route"] == "clarify",
        "unneeded_model": observed["route"] == "ai" and expect["route"] in (*ACTION_ROUTES, "stop"),
        "wrongly_local": expect["route"] == "ai" and observed["route"] != "ai",
    }


def summary(corpus: dict, results: list[dict], group: str = "intent") -> dict:
    """Counts per group (intent or kind) with their denominators, and timing medians."""
    items = {item["id"]: item for item in corpus["items"]}
    table: dict[str, dict] = {}
    for observed in results:
        item = items[observed["id"]]
        verdict = judge(item, observed)
        row = table.setdefault(item[group], {
            "n": 0, "route_ok": 0, "target_n": 0, "target_ok": 0, "false_action": 0,
            "clarification": 0, "unneeded_model": 0, "wrongly_local": 0, "instant": 0,
            "routing_ms": [], "tool_ms": [], "failed": []})
        row["n"] += 1
        row["instant"] += observed["route"] in ACTION_ROUTES
        for key in ("route_ok", "false_action", "clarification", "unneeded_model", "wrongly_local"):
            row[key] += verdict[key]
        if item["expect"]["route"] in ACTION_ROUTES:
            row["target_n"] += 1
            row["target_ok"] += verdict["target_ok"]
        row["routing_ms"].append(observed["routing_ms"])
        if observed["tool_ms"]:
            row["tool_ms"].append(observed["tool_ms"])
        if not (verdict["route_ok"] and verdict["target_ok"]) or verdict["false_action"]:
            row["failed"].append(observed["id"])
    return table


def ms(values: list[float]) -> str:
    return f"{median(values):.2f}" if values else "-"


def format_table(table: dict, title: str = "") -> str:
    """A Markdown table: every count shows its denominator."""
    lines = [f"### {title}", ""] if title else []
    lines += ["| group | correct route | correct target | false action | clarification | "
              "unneeded AI call | caught locally but meant for AI | answered locally | "
              "routing ms (median) | tool ms (median) |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    totals = {"n": 0, "route_ok": 0, "target_n": 0, "target_ok": 0, "false_action": 0,
              "clarification": 0, "unneeded_model": 0, "wrongly_local": 0, "instant": 0,
              "routing_ms": [], "tool_ms": []}
    for name in sorted(table):
        row = table[name]
        for key in totals:
            totals[key] += row[key]
        lines.append(row_line(name, row))
    lines.append(row_line("**all**", totals))
    return "\n".join(lines)


def row_line(name: str, row: dict) -> str:
    n = row["n"]
    return (f"| {name} | {row['route_ok']}/{n} | {row['target_ok']}/{row['target_n']} | "
            f"{row['false_action']}/{n} | {row['clarification']}/{n} | {row['unneeded_model']}/{n} | "
            f"{row['wrongly_local']}/{n} | {row['instant']}/{n} | {ms(row['routing_ms'])} | "
            f"{ms(row['tool_ms'])} |")

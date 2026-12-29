"""Settings > What works (core/what_works.py): what really happened, never "works" because it is switched on."""
import time
from datetime import datetime

import pytest

from core.db import connect, log_tool_call
from core.what_works import ABILITIES, last_uses, newest_use, verdict, when
from tests.test_first_plugins import jarvis  # noqa: F401
from ui.settings_tools import ACCOUNTS, TEST_READS, SettingsTools

NOON = datetime(2026, 3, 10, 12).timestamp()


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    yield db
    db.close()


def test_the_last_use_counts(db):
    log_tool_call(db, "media", "play_song", {}, "ok")
    log_tool_call(db, "calls", "place", {}, "error", "timeout")
    log_tool_call(db, "system", "close_app", {}, "ok")
    log_tool_call(db, "system", "close_app", {}, "error", "not_open")
    log_tool_call(db, "calls", "place", {}, "asked for a yes")
    uses = last_uses(db)
    assert uses["media"]["ok"] and not uses["calls"]["ok"] and uses["calls"]["why"] == "timeout"
    assert uses["system"]["ok"], "an app that wasn't open doesn't mean that closing is broken"
    log_tool_call(db, "media", "control", {}, "error")
    assert not last_uses(db)["media"]["ok"]
    assert last_uses(db, now=time.time() + 90 * 86400) == {} and last_uses(None) == {}


def test_an_instant_answer_counts_unless_it_is_an_apology(db):
    add = "INSERT INTO turns (ts, how, answered_by, reply, error) VALUES (?, 'voice', ?, ?, ?)"
    db.execute(add, (NOON, "instant: timers", "Timer set for 5 minutes.", None))
    db.execute(add, (NOON, "instant: media", "I pressed play, but nothing started.", None))
    db.execute(add, (NOON, "instant: weather", "", "It broke"))
    assert last_uses(db, now=NOON + 60) == {"timers": {"ok": True, "at": NOON, "why": ""}}


def test_a_plugin_is_used_when_it_was_asked_even_if_it_failed(db):
    """Settings > Plugins folds the ones away that nobody asked for anything."""
    add = "INSERT INTO turns (ts, how, answered_by, reply) VALUES (?, 'voice', ?, 'Done.')"
    db.execute(add, (NOON, "instant: timers"))
    db.execute(add, (NOON - 60, "instant: timers"))
    db.execute(add, (NOON, "Claude"))
    log_tool_call(db, "calls", "place", {}, "error", "timeout")
    uses = newest_use(db)
    assert set(uses) == {"timers", "calls"} and uses["timers"] == NOON and uses["calls"] > NOON
    assert newest_use(None) == {}


def test_the_sentence_says_when_and_why():
    now = NOON
    assert verdict([], None, "Music", now) == ("untried", "Ready, not used yet")
    works = {"ok": True, "at": now - 3600, "why": ""}
    failed = {"ok": False, "at": now - 86400, "why": "timeout"}
    assert verdict([works, failed], None, "Music", now) == ("works", "Worked today at 11:00")
    assert verdict([failed], None, "Music", now) == (
        "trouble", "Failed yesterday at 12:00. Music took too long to answer.")
    assert verdict([failed], {"ok": True, "at": now}, "Music", now) == ("works", "Tested today at 12:00")
    assert verdict([works], {"ok": False, "at": now}, "Music", now) == ("trouble", "Failed today at 12:00")
    assert when(now - 5 * 86400, now) == "on 5 March"


async def test_every_row_is_a_plugin_and_every_test_reads_only(jarvis):  # noqa: F811
    plugins, tools = jarvis.manager.plugins, jarvis.manager.tools()
    assert all(one in plugins for _, behind, _, _ in ABILITIES for one in behind)
    keys = {key for key, *_ in ABILITIES}
    assert set(TEST_READS) <= keys and ACCOUNTS <= keys
    assert all(tools[name][1].risk == "safe" for name in TEST_READS.values())
    assert SettingsTools.has_test("calls", plugins["calls"].plugin)
    assert not SettingsTools.has_test("documents", plugins["documents"].plugin), "no button that only says yes"


async def test_the_test_of_calls_rings_nobody(jarvis, monkeypatch):  # noqa: F811
    import sys
    apps = sys.modules["jarvis_plugin_calls.apps"] if "jarvis_plugin_calls.apps" in sys.modules else sys.modules["plugins.calls.apps"]
    calls = jarvis.manager.plugins["calls"].plugin
    monkeypatch.setattr(apps, "installed", lambda app: app == "viber")
    monkeypatch.setattr(apps, "cable_microphone", lambda: "")
    assert await calls.test_connection() == apps.NO_CABLE
    monkeypatch.setattr(apps, "cable_microphone", lambda: "CABLE Output")
    assert await calls.test_connection() is None
    monkeypatch.setattr(apps, "installed", lambda app: False)
    assert await calls.test_connection()

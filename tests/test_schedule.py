"""Schedules with catch-up, and loops that keep running (roadmap phase 1, slice 6)."""
import asyncio
from datetime import datetime

from core import loops
from core.schedule import clock_jumped, decide, missed, next_due, retry_after

WEEKDAYS = [0, 1, 2, 3, 4]
MONDAY_7 = datetime(2026, 12, 14, 7, 0)


def test_next_due_skips_days_off():
    assert next_due(420, WEEKDAYS, datetime(2026, 12, 14, 6, 0)) == MONDAY_7
    assert next_due(420, WEEKDAYS, MONDAY_7) == datetime(2026, 12, 15, 7, 0)
    assert next_due(420, WEEKDAYS, datetime(2026, 12, 18, 8, 0)) == datetime(2026, 12, 21, 7, 0)
    assert next_due(420, [], MONDAY_7) is None


def test_missed_lists_every_run_slept_through():
    slept = missed(420, WEEKDAYS, datetime(2026, 12, 11, 8, 0), datetime(2026, 12, 15, 9, 0))
    assert slept == [MONDAY_7, datetime(2026, 12, 15, 7, 0)]
    assert missed(420, WEEKDAYS, MONDAY_7, datetime(2026, 12, 14, 9, 0)) == []


def test_policies():
    assert decide("routine", MONDAY_7, datetime(2026, 12, 14, 7, 1)) == "run"
    assert decide("routine", MONDAY_7, datetime(2026, 12, 14, 9, 30)) == "late"
    assert decide("task", MONDAY_7, datetime(2026, 12, 14, 10, 30)) == "skip"
    assert decide("ask", MONDAY_7, datetime(2026, 12, 14, 7, 30)) == "skip"
    assert decide("ask", MONDAY_7, datetime(2026, 12, 14, 7, 8)) == "run"


def test_retry_backoff_then_give_up():
    assert [retry_after(n) for n in (1, 2, 3, 4)] == [30, 120, 600, None]


def test_a_wake_up_is_a_clock_jump():
    assert clock_jumped(1000, 50, 1000 + 3600, 50 + 30)
    assert not clock_jumped(1000, 50, 1030, 80)


async def test_a_loop_survives_its_errors(monkeypatch):
    monkeypatch.setattr(loops, "BACKOFF_SECS", (0, 0, 0))
    calls = []

    async def step():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("boom")

    task = asyncio.create_task(loops.keep_running("test", step, 0))
    while len(calls) < 4:
        await asyncio.sleep(0.001)
    task.cancel()
    assert len(calls) >= 4


async def test_spawn_logs_instead_of_losing_errors():
    async def broken():
        raise ValueError("lost")

    task = loops.spawn(broken(), "broken")
    await asyncio.gather(task, return_exceptions=True)
    assert task not in loops.running


async def test_a_job_missed_while_asleep_runs_late_and_says_so(tmp_path):
    from types import SimpleNamespace

    from core.db import connect
    from plugins.routines.plugin import RoutinesPlugin

    told = []

    async def publish(topic, text):
        told.append(text)

    plugin = RoutinesPlugin.__new__(RoutinesPlugin)
    plugin.ctx = SimpleNamespace(store=connect(tmp_path / "r.db"), bus=SimpleNamespace(publish=publish),
                                 log=SimpleNamespace(exception=print))
    plugin.failures = {}
    db = plugin.ctx.store
    db.execute("CREATE TABLE schedules (id INTEGER PRIMARY KEY, kind TEXT, what TEXT, minutes "
               "INTEGER, days TEXT, last_run TEXT, token TEXT)")
    db.execute("CREATE TABLE due_jobs (occurrence TEXT PRIMARY KEY, schedule TEXT, goal TEXT, "
               "attempts INTEGER DEFAULT 0, next_try REAL DEFAULT 0)")
    db.execute("INSERT INTO schedules (kind, what, minutes, days, last_run, token) VALUES "
               "('task', 'Summarize', 540, '[0,1,2,3,4]', '2026-12-11T09:00', 't1'), "
               "('ask', 'News?', 540, '[0,1,2,3,4]', '2026-12-11T09:00', 't2')")

    started = []

    async def run_tool(name, args):
        started.append(args["goal"])
        return SimpleNamespace(is_error=False, content="ok")

    plugin.ctx.run_tool = run_tool
    await plugin.run_due(datetime(2026, 12, 14, 10, 30))
    assert told == ['While Jarvis was asleep or closed I skipped 1: "News?" at Mon 09:00.']
    assert started == ["Summarize (late: Jarvis was asleep or closed)"]
    await plugin.run_due(datetime(2026, 12, 14, 10, 31))
    assert len(told) == 1 and len(started) == 1

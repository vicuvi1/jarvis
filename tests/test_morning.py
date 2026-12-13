import asyncio
import sys
import time
from datetime import datetime, timedelta

import pytest

from tests.test_first_plugins import FakeSpeakers, jarvis, say  # noqa: F401

from plugins.morning.plugin import (next_wake, parse_time, ring_due, say_length,
                                    windows_wake_script)


def test_times_and_days():
    assert parse_time("6") == (6, 0)
    assert parse_time("6:30 pm") == (18, 30)
    assert parse_time("06.45") == (6, 45)
    assert parse_time("25") is None
    friday_night = datetime(2026, 12, 11, 23, 0)
    assert next_wake(friday_night, "06:00", "every day") == datetime(2026, 12, 12, 6, 0)
    assert next_wake(friday_night, "06:00", "weekdays") == datetime(2026, 12, 14, 6, 0)
    assert next_wake(friday_night, "06:00", "every day", skip="2026-12-12") == datetime(2026, 12, 13, 6, 0)
    monday = datetime(2026, 12, 14, 6, 5)
    assert ring_due(monday, "06:00", "weekdays", done="", skip="")
    assert not ring_due(monday, "06:00", "weekdays", done="2026-12-14", skip="")
    assert not ring_due(monday + timedelta(hours=2), "06:00", "weekdays", done="", skip="")
    assert not ring_due(datetime(2026, 12, 13, 6, 5), "06:00", "weekdays", done="", skip="")
    assert say_length(7.5 * 3600) == "7 hours 30 minutes"
    assert say_length(1800) == "30 minutes"
    assert "-Daily -At 06:30" in windows_wake_script("6:30", "every day")
    assert "-WakeToRun" in windows_wake_script("6:30", "weekdays")


@pytest.fixture
def morning(jarvis, monkeypatch):  # noqa: F811
    plugin = jarvis.manager.plugins["morning"].plugin
    module = sys.modules[type(plugin).__module__]
    played, events, asked, slept = [], [], [], []
    monkeypatch.setattr(module, "play_sound", played.append)
    monkeypatch.setattr(module, "keep_screen_on", lambda on: None)
    monkeypatch.setattr(module, "turn_screen_on", lambda: None)
    monkeypatch.setattr(module, "put_pc_to_sleep", lambda: slept.append(True))
    monkeypatch.setattr(module, "seconds_since_input", lambda: 10_000)

    async def on_wakeup(event):
        events.append(event)

    async def on_ask(text):
        asked.append(text)

    jarvis.manager.bus.subscribe("wakeup", on_wakeup)
    jarvis.manager.bus.subscribe("ask", on_ask)
    return plugin, module, played, events, asked, slept


async def test_rings_louder_snoozes_and_logs_the_night(jarvis, morning):  # noqa: F811
    plugin, _, played, events, asked, _ = morning
    now = datetime.now()
    plugin.ctx.settings.set("wake_time", f"{now:%H:%M}")
    plugin.put("last_active", time.time() - 7.5 * 3600)
    FakeSpeakers.level = 0.05
    await plugin.check(now)
    await asyncio.sleep(0.05)
    assert played == [True] and events[0]["ringing"]
    assert round(FakeSpeakers.level * 100) == 20
    await jarvis.manager.bus.publish("heard", "snooze")
    assert plugin.ringing
    assert await say(jarvis, "Snooze") == "Okay, 9 more minutes."
    assert played == [True, False] and events[-1]["snoozed"]
    await plugin.check(now)
    assert not plugin.ringing
    await plugin.check(datetime.fromtimestamp(plugin.snoozed_until + 1))
    await asyncio.sleep(0.05)
    assert plugin.ringing
    await jarvis.manager.bus.publish("heard", "I'm up")
    assert not plugin.ringing and played[-1] is False
    assert events[-1] == {"ringing": False, "slept": "7 hours 30 minutes"}
    assert "I slept 7 hours 30 minutes" in asked[-1]
    assert round(FakeSpeakers.level * 100) == 35
    assert (await say(jarvis, "How did I sleep?")).startswith("Last night you slept 7 hours 30 minutes")
    await plugin.check(now)
    assert not plugin.ringing


async def test_a_morning_without_the_alarm_is_logged_too(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    plugin.ctx.settings.set("wake_up", False)
    assert await say(jarvis, "How did I sleep?") == (
        "I have no nights yet. I start counting from your next one.")
    plugin.put("last_active", datetime(2026, 12, 12, 23, 0).timestamp())
    monkeypatch.setattr(module, "seconds_since_input", lambda: 0)
    await plugin.check(datetime(2026, 12, 13, 7, 0))
    assert await say(jarvis, "How did I sleep?") == (
        "Last night you slept 8 hours, from 23:00 to 07:00.")


async def test_good_night_and_the_alarm_by_voice(jarvis, morning):  # noqa: F811
    plugin, module, *_, slept = morning
    module.SLEEP_AFTER_SECS = 0
    assert await say(jarvis, "Wake me up at 6:30 every weekday") == "I'll wake you at 06:30 weekdays."
    reply = await say(jarvis, "Good night")
    assert reply.startswith("Good night. I'll wake you at 06:30") and "sleep in 0 seconds" in reply
    await asyncio.sleep(0.05)
    assert slept == [True]
    module.SLEEP_AFTER_SECS = 30
    assert (await say(jarvis, "No alarm tomorrow")).startswith("Okay, no alarm on")
    assert plugin.get("skip")
    assert await say(jarvis, "Turn off the morning alarm") == (
        "Okay, no wake-up alarm until you turn it back on.")
    assert await say(jarvis, "Good night") == "Good night. The PC goes to sleep in 30 seconds."
    await jarvis.manager.bus.publish("heard", "wait, one more thing")
    assert plugin.going_to_sleep is None
    assert await say(jarvis, "Five more minutes") is None

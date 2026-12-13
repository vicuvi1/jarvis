import asyncio
import sys
import time
from datetime import datetime, timedelta

import pytest

from tests.test_first_plugins import FakeSpeakers, jarvis, say  # noqa: F401

from plugins.morning.plugin import (greeting, next_wake, parse_time, ring_due, say_length,
                                    sleep_debt, smart_moment, weather_words, windows_wake_script)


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
    six = datetime(2026, 12, 14, 6, 0)
    assert ring_due(monday, six, "weekdays", done="", skip="")
    assert not ring_due(monday, six, "weekdays", done="2026-12-14", skip="")
    assert not ring_due(monday + timedelta(hours=2), six, "weekdays", done="", skip="")
    assert not ring_due(datetime(2026, 12, 13, 6, 5), datetime(2026, 12, 13, 6, 0), "weekdays", "", "")
    assert say_length(7.5 * 3600) == "7 hours 30 minutes"
    assert say_length(1800) == "30 minutes"
    assert "-Daily -At 06:30" in windows_wake_script(datetime(2026, 12, 14, 6, 30), "every day")
    assert "-WakeToRun" in windows_wake_script(datetime(2026, 12, 14, 6, 30), "weekdays")
    assert "-Once -At '2026-12-14 06:32:00'" in windows_wake_script(
        datetime(2026, 12, 14, 6, 32), "", "test", once=True)


def test_smart_wake_ends_a_sleep_cycle():
    alarm = datetime(2026, 12, 14, 6, 0)
    assert smart_moment(alarm, datetime(2026, 12, 13, 22, 0)) == datetime(2026, 12, 14, 5, 45)
    assert smart_moment(alarm, datetime(2026, 12, 13, 22, 30)) == alarm
    assert smart_moment(alarm, None) == alarm
    assert smart_moment(alarm, datetime(2026, 12, 14, 4, 0)) == alarm


def test_greeting_weather_and_debt():
    assert weather_words("Paris now: 3.4°C, cloudy, wind 9 km/h\nMonday: ...") == "3 degrees and cloudy"
    assert weather_words("nothing") == ""
    assert greeting(datetime(2026, 12, 14, 6, 0), "boss", "3 degrees and cloudy") == (
        "Good morning, boss. It's 6 o'clock, 3 degrees and cloudy. Time to get up.")
    assert greeting(datetime(2026, 12, 14, 5, 45), "", "") == "Good morning. It's 05:45. Time to get up."
    assert sleep_debt([7 * 3600, 6 * 3600], 7.5) == 2.0
    assert sleep_debt([9 * 3600], 7.5) == 0.0


@pytest.fixture
def morning(jarvis, monkeypatch):  # noqa: F811
    plugin = jarvis.manager.plugins["morning"].plugin
    module = sys.modules[type(plugin).__module__]
    played, events, asked, slept, scripts, boards = [], [], [], [], [], []
    monkeypatch.setattr(module, "play_sound", played.append)
    monkeypatch.setattr(module, "stay_awake", lambda how: None)
    monkeypatch.setattr(module, "turn_screen_on", lambda: None)
    monkeypatch.setattr(module, "put_pc_to_sleep", lambda: slept.append(True))
    monkeypatch.setattr(module, "powershell", scripts.append)
    monkeypatch.setattr(module, "seconds_since_input", lambda: 10_000)
    monkeypatch.setattr(module, "GREETING_SECS", 0)

    def collect(into):
        async def handler(event):
            into.append(event)
        return handler

    jarvis.manager.bus.subscribe("wakeup", collect(events))
    jarvis.manager.bus.subscribe("ask", collect(asked))
    jarvis.manager.bus.subscribe("board", collect(boards))
    return plugin, module, played, events, asked, slept, scripts, boards


async def test_rings_louder_snoozes_and_logs_the_night(jarvis, morning):  # noqa: F811
    plugin, _, played, events, asked, *_ = morning
    now = datetime.now()
    plugin.ctx.settings.set("wake_time", f"{now:%H:%M}")
    plugin.put("last_active", time.time() - 7.5 * 3600)
    FakeSpeakers.level = 0.05
    await plugin.check(now)
    await asyncio.sleep(0.05)
    assert jarvis.announced[-1].startswith("Good morning. It's ")
    assert played == [True] and events[0]["ringing"]
    assert round(FakeSpeakers.level * 100) == 20
    await jarvis.manager.bus.publish("heard", "snooze")
    assert plugin.ringing
    assert await say(jarvis, "Snooze") == "Okay, 9 more minutes."
    assert played[-1] is False and events[-1]["snoozed"]
    await plugin.check(now)
    assert not plugin.ringing
    await plugin.check(datetime.fromtimestamp(plugin.ring_later_at + 1))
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


async def test_still_up_rings_again_without_a_second_briefing(jarvis, morning):  # noqa: F811
    plugin, _, played, events, asked, *_ = morning
    plugin.start_ringing()
    await asyncio.sleep(0.05)
    await plugin.woke_up()
    assert len(asked) == 1 and plugin.still_up_at
    plugin.still_up_at = time.time() - 1
    await plugin.check(datetime.now())
    assert jarvis.announced[-1] == "Still up? Say something or touch the mouse."
    greetings = len(jarvis.announced)
    await plugin.check(datetime.fromtimestamp(plugin.asked_still_up + 121))
    await asyncio.sleep(0.05)
    assert plugin.ringing and len(jarvis.announced) == greetings
    await jarvis.manager.bus.publish("heard", "yes I'm up")
    assert not plugin.ringing and len(asked) == 1


async def test_a_quiet_answer_to_still_up_is_enough(jarvis, morning):  # noqa: F811
    plugin, *_ = morning
    plugin.still_up_at = time.time() - 1
    await plugin.check(datetime.now())
    await jarvis.manager.bus.publish("heard", "yeah")
    await plugin.check(datetime.now() + timedelta(minutes=3))
    assert not plugin.ringing


async def test_writes_to_the_phone_when_nobody_gets_up(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    monkeypatch.setattr(module, "PHONE_AFTER_SECS", 0)
    monkeypatch.setattr(module, "LOUDER_EVERY_SECS", 1)
    phoned = []

    async def on_phone(text):
        phoned.append(text)

    jarvis.manager.bus.subscribe("phone", on_phone)
    plugin.start_ringing()
    await asyncio.sleep(1.3)
    assert phoned and "nobody has touched the PC" in phoned[0]
    await jarvis.manager.bus.publish("heard", "ok ok")


async def test_test_alarm_sleeps_wakes_and_rings(jarvis, morning):  # noqa: F811
    plugin, module, played, events, asked, slept, scripts, _ = morning
    module.TEST_SLEEP_AFTER_SECS = 0
    reply = await say(jarvis, "Test the alarm")
    module.TEST_SLEEP_AFTER_SECS = 10
    assert reply.startswith("Testing. The PC goes to sleep in 0 seconds")
    assert "Jarvis wake-up test" in scripts[-1] and "-Once" in scripts[-1]
    await asyncio.sleep(0.05)
    assert slept == [True]
    await jarvis.manager.bus.publish("heard", "hello")
    assert plugin.ring_later_at
    await plugin.check(datetime.fromtimestamp(plugin.ring_later_at + 1))
    await asyncio.sleep(0.05)
    assert plugin.ringing and played == [True]
    await jarvis.manager.bus.publish("heard", "stop")
    assert jarvis.announced[-1] == "Test done: the alarm works."
    assert not asked and not plugin.night(datetime.now().date())


async def test_bedtime_reminder_once_an_evening(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning
    monkeypatch.setattr(module, "seconds_since_input", lambda: 0)
    plugin.ctx.settings.set("wake_time", "06:00")
    evening = datetime(2026, 12, 13, 22, 20)
    await plugin.check(evening)
    assert jarvis.announced == [
        "It's 22:20. To sleep 7 and a half hours before your 06:00 alarm, go to bed by 22:30."]
    await plugin.check(evening + timedelta(minutes=5))
    assert len(jarvis.announced) == 1


async def test_sleep_chart_and_debt_in_the_briefing(jarvis, morning):  # noqa: F811
    plugin, *_, boards = morning
    assert await say(jarvis, "Show my sleep") == "I have no nights yet. I start counting from your next one."
    for night in range(4):
        up = datetime(2026, 12, 10 + night, 6, 0)
        plugin.log_night((up - timedelta(hours=6)).timestamp(), up.timestamp(), alarm=True)
    assert await say(jarvis, "Show my sleep") == "Here's your week: 6.0 hours a night on average."
    board = boards[-1]
    assert board["title"] == "Your sleep this week"
    assert [bar["value"] for bar in board["cards"][0]["bars"]] == [6.0, 6.0, 6.0, 6.0]
    assert board["cards"][2]["value"] == "6.0 h"
    assert "6 hours short of my 7 and a half hours goal" in plugin.sleep_note(None)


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
    plugin, module, *_, slept, scripts, _ = morning
    module.SLEEP_AFTER_SECS = 0
    assert await say(jarvis, "Wake me up at 6:30 every weekday") == "I'll wake you at 06:30 weekdays."
    assert "-At 06:10" in scripts[-1]
    reply = await say(jarvis, "Good night")
    assert reply.startswith("Good night. I'll wake you at 06:30") and "sleep in 0 seconds" in reply
    await asyncio.sleep(0.05)
    assert slept == [True]
    module.SLEEP_AFTER_SECS = 30
    assert (await say(jarvis, "No alarm tomorrow")).startswith("Okay, no alarm on")
    assert plugin.get("skip")
    assert await say(jarvis, "Turn off the morning alarm") == (
        "Okay, no wake-up alarm until you turn it back on.")
    assert "Unregister-ScheduledTask" in scripts[-1]
    assert await say(jarvis, "Good night") == "Good night. The PC goes to sleep in 30 seconds."
    await jarvis.manager.bus.publish("heard", "wait, one more thing")
    assert plugin.going_to_sleep is None
    assert await say(jarvis, "Five more minutes") is None

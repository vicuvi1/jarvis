import asyncio
import sys
import time
from datetime import date, datetime, timedelta

import pytest

from core.plugin import ToolResult
from plugins.morning.plugin import (
    greeting,
    parse_time,
    plain_lines,
    say_length,
    sleep_debt,
    smart_moment,
    weather_words,
    windows_wake_script,
)
from plugins.morning.sleep import calendar_plan, insights, is_answer, math_question, weekend_drift
from tests.test_first_plugins import FakeSpeakers, jarvis, say  # noqa: F401


def test_times_and_days():
    assert parse_time("6") == (6, 0)
    assert parse_time("6:30 pm") == (18, 30)
    assert parse_time("06.45") == (6, 45)
    assert parse_time("25") is None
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
    monkeypatch.setattr(module, "turn_screens_off", lambda: None)
    monkeypatch.setattr(module, "put_pc_to_sleep", lambda: slept.append(True))
    monkeypatch.setattr(module, "powershell", scripts.append)
    monkeypatch.setattr(module, "seconds_since_input", lambda: 10_000)
    monkeypatch.setattr(module, "GREETING_SECS", 0)
    real_tool = plugin.tool
    plugin.fake_tools, plugin.tools_called = {}, []

    async def tool(name, args):
        plugin.tools_called.append(name)
        if name.split("__")[0] in ("media", "google", "todo") or name == "system__open_app":
            return plugin.fake_tools.get(name)
        return await real_tool(name, args)

    monkeypatch.setattr(plugin, "tool", tool)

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
    assert events[-1] == {"ringing": False, "rate": True, "slept": "7 hours 30 minutes"}
    assert "I slept 7 hours 30 minutes" in asked[-1]
    assert round(FakeSpeakers.level * 100) == 35
    assert (await say(jarvis, "How did I sleep?")).startswith("Last night you slept 7 hours 30 minutes")
    await plugin.check(now)
    assert not plugin.ringing


async def test_still_up_rings_again_without_a_second_briefing(jarvis, morning):  # noqa: F811
    plugin, _, _played, _events, asked, *_ = morning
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
    plugin, module, played, _events, asked, slept, scripts, _ = morning
    module.TEST_SLEEP_AFTER_SECS = 0
    question = await say(jarvis, "Test the alarm")
    assert question.startswith("Test the alarm? The PC goes to sleep") and not scripts
    reply = await jarvis.gate.take().run()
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
    assert (await say(jarvis, "How did I sleep?")).endswith(
        "you slept 8 hours, from 23:00 to 07:00.")


async def test_after_growths_night_shift_the_pc_sleeps_once_nobody_touches_it(jarvis, morning, monkeypatch):  # noqa: F811
    """A short night shift ended two minutes after "Good night", and the PC stayed on until the morning."""
    plugin, module, *_, slept, _scripts, _boards = morning
    plugin.ctx.settings.set("sleep_pc", True)

    async def growth_works(event):
        event["first"] = "Growth reads first, then the PC sleeps."

    jarvis.manager.bus.subscribe("may_sleep", growth_works)
    assert (await say(jarvis, "Good night")).endswith("Growth reads first, then the PC sleeps.")
    monkeypatch.setattr(module, "seconds_since_input", lambda: 120)
    await jarvis.manager.bus.publish("night_shift_over")
    await plugin.check(datetime.now())
    assert not slept, "somebody touched it just now"
    monkeypatch.setattr(module, "seconds_since_input", lambda: module.ASLEEP_SECS)
    await plugin.check(datetime.now())
    await plugin.check(datetime.now())
    assert slept == [True]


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
    plugin.ctx.settings.set("days", "every day")
    assert (await say(jarvis, "No alarm tomorrow")).startswith("Okay, no alarm on")
    assert plugin.get("skip")
    assert await say(jarvis, "Turn off the morning alarm") == (
        "Okay, no wake-up alarm until you turn it back on.")
    assert "Unregister-ScheduledTask" in scripts[-1]
    assert await say(jarvis, "Good night") == "Good night. The PC goes to sleep in 30 seconds."
    await jarvis.manager.bus.publish("heard", "wait, one more thing")
    assert plugin.going_to_sleep is None
    assert await say(jarvis, "Five more minutes") is None


CALENDAR = """2026-12-14:
  all day: Bank holiday [id a1]
2026-12-15:
  08:00: Dentist at Main St [id b2]
  10:00: Standup [id c3]
"""


def test_calendar_plan_moves_or_skips_the_alarm():
    assert calendar_plan(CALENDAR, datetime(2026, 12, 14).date(), datetime(2026, 12, 14, 6, 0), 60) == (
        "off", None, "Bank holiday")
    assert calendar_plan(CALENDAR, datetime(2026, 12, 15).date(), datetime(2026, 12, 15, 7, 30), 60) == (
        "early", datetime(2026, 12, 15, 7, 0), "08:00 Dentist at Main St")
    assert calendar_plan(CALENDAR, datetime(2026, 12, 15).date(), datetime(2026, 12, 15, 6, 0), 60) is None
    assert calendar_plan("No events.", datetime(2026, 12, 15).date(), datetime(2026, 12, 15, 6, 0), 60) is None
    assert plain_lines("Today is 2026-12-14.\n[id 9] Call the bank (due 2026-12-14)") == [
        "Call the bank (due 2026-12-14)"]


def test_insights_drift_and_the_challenge():
    nights = []
    for day in range(12):
        early = day % 2 == 0
        bed = datetime(2026, 11, 1 + day, 22 if early else 0, 30) + (timedelta(0) if early else timedelta(days=1))
        up = datetime(2026, 11, 2 + day, 6, 30)
        nights.append((bed.timestamp(), up.timestamp(), 5 if early else 2))
    found = insights(nights, 7.5)
    assert found and "5.0 out of 5 after going to bed before 23:00" in found[0]
    assert insights(nights[:5], 7.5) == []
    week = [("2026-12-08", datetime(2026, 12, 7, 23, 0).timestamp(), 0),
            ("2026-12-09", datetime(2026, 12, 8, 23, 0).timestamp(), 0),
            ("2026-12-12", datetime(2026, 12, 12, 1, 30).timestamp(), 0)]
    assert weekend_drift(week) == 2.5
    question, answer = math_question()
    assert question.startswith("What is ") and answer.isdigit()
    assert is_answer("it's 65", "65", "math") and is_answer("sixty five", "65", "math")
    assert not is_answer("sixty", "65", "math")
    assert is_answer("I am awake and getting up", "I am awake and getting up.", "phrase")
    assert not is_answer("stop", "I am awake and getting up", "phrase")


async def test_rating_and_what_helps(jarvis, morning):  # noqa: F811
    plugin, _, _, events, *_ = morning
    assert await say(jarvis, "four") is None
    assert await say(jarvis, "Rate my sleep 4") == "I have no night logged for today to rate."
    up = datetime.now()
    plugin.log_night((up - timedelta(hours=7)).timestamp(), up.timestamp(), alarm=True)
    assert await say(jarvis, "Rate my sleep 4") == "Noted: 4 out of 5."
    plugin.rate_until = time.time() + 60
    assert await say(jarvis, "five") == "Noted: 5 out of 5."
    plugin.log_night((up - timedelta(hours=7)).timestamp(), up.timestamp(), alarm=True)
    assert plugin.rated_nights()[0][2] == 5
    await plugin.rate_button(3)
    assert events[-1]["rated"] == "Noted: 3 out of 5."
    assert (await say(jarvis, "What helps me sleep?")).startswith("I need at least 10 rated nights")


async def test_the_challenge_needs_the_answer(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, played, events, *_ = morning
    monkeypatch.setattr(module, "seconds_since_input", lambda: 0)
    plugin.ctx.settings.set("challenge", "math")
    plugin.ctx.settings.set("talk_first", False)
    plugin.start_ringing()
    await asyncio.sleep(0.05)
    assert events[-1]["question"].startswith("What is ")
    assert not plugin.touched()
    await jarvis.manager.bus.publish("heard", "I'm up")
    assert plugin.ringing and jarvis.announced[-1].startswith("Not quite. What is ")
    await jarvis.manager.bus.publish("heard", f"it's {plugin.answer}")
    assert not plugin.ringing and played[-1] is False


async def test_stop_or_snooze_from_the_phone(jarvis, morning):  # noqa: F811
    plugin, *_ = morning
    request = {"text": "up", "reply": None}
    await jarvis.manager.bus.publish("phone_reply", request)
    assert request["reply"] is None
    plugin.start_ringing()
    await asyncio.sleep(0.05)
    request = {"text": "snooze", "reply": None}
    await jarvis.manager.bus.publish("phone_reply", request)
    assert request["reply"] == "Okay, 9 more minutes." and plugin.ring_later_at
    request = {"text": "I'm up", "reply": None}
    await jarvis.manager.bus.publish("phone_reply", request)
    assert request["reply"] == "Alarm off. Good morning!" and not plugin.ring_later_at
    assert not plugin.still_up_at


async def test_the_calendar_moves_the_alarm(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_, scripts, _ = morning
    monkeypatch.setattr(module, "seconds_since_input", lambda: 0)
    plugin.ctx.settings.set("wake_time", "07:30")
    plugin.fake_tools["google__calendar_events"] = ToolResult(CALENDAR)
    evening = datetime(2026, 12, 14, 21, 0)
    await plugin.check(evening)
    assert plugin.get("plan_kind") == "early"
    assert "Jarvis wake-up early" in scripts[-1] and "2026-12-15 06:40:00" in scripts[-1]
    assert plugin.alarm_for(datetime(2026, 12, 15).date()) == datetime(2026, 12, 15, 7, 0)
    await plugin.check(datetime(2026, 12, 14, 23, 15))
    assert jarvis.announced[-1].startswith("It's 23:15. To sleep 7 and a half hours before your 07:00")
    assert "Early start tomorrow: 08:00 Dentist at Main St. I'll wake you at 07:00." in jarvis.announced[-1]
    assert "media__control" in plugin.tools_called
    await plugin.check(datetime(2026, 12, 15, 0, 1))
    assert jarvis.announced[-1].startswith("It's 00:01, half an hour past your bedtime")
    plugin.planned_at = 0
    await plugin.plan_tomorrow(datetime(2026, 12, 13, 21, 0))
    assert plugin.alarm_for(datetime(2026, 12, 14).date()) is None


async def test_morning_setup_shows_today_and_opens_apps(jarvis, morning):  # noqa: F811
    plugin, *_, boards = morning
    plugin.ctx.settings.set("open_apps", "Outlook, Spotify")
    plugin.fake_tools["todo__list"] = ToolResult("Today is 2026-12-14.\n[id 1] Call the bank")
    plugin.fake_tools["google__calendar_today"] = ToolResult("No events.")
    await plugin.morning_setup(7 * 3600)
    assert boards[-1]["cards"][0]["value"] == "7 hours"
    assert boards[-1]["cards"][1] == {"kind": "list", "title": "To do today", "points": ["Call the bank"]}
    assert len(boards[-1]["cards"]) == 2
    assert plugin.tools_called.count("system__open_app") == 2


def test_report_nap_away_dates_and_minutes(tmp_path):
    from plugins.morning.sleep import minutes_said, nap_time, until_day, weekly_report
    from plugins.morning.sounds import SOUNDS, sound_file

    assert nap_time(datetime(2026, 12, 14, 6, 0)) == datetime(2026, 12, 14, 13, 0)
    assert nap_time(datetime(2026, 12, 14, 7, 30)) == datetime(2026, 12, 14, 14, 30)
    assert nap_time(datetime(2026, 12, 14, 10, 0)) == datetime(2026, 12, 14, 15, 30)
    sunday = datetime(2026, 12, 13).date()
    assert until_day("Friday", sunday) == datetime(2026, 12, 18).date()
    assert until_day("sunday", sunday) == datetime(2026, 12, 20).date()
    assert until_day("tomorrow", sunday) == datetime(2026, 12, 14).date()
    assert until_day("the 20th", sunday) == datetime(2026, 12, 20).date()
    assert until_day("the 5th", sunday) == datetime(2027, 1, 5).date()
    assert until_day("january 3", sunday) == datetime(2027, 1, 3).date()
    assert until_day("for three days", sunday) == datetime(2026, 12, 16).date()
    assert until_day("whenever", sunday) is None
    assert minutes_said("about ten minutes") == 10
    assert minutes_said("half an hour") == 30
    assert minutes_said("45") == 45
    assert minutes_said("ages") is None
    nights = [(f"2026-12-{day:02d}", datetime(2026, 12, day - 1, 23, 0).timestamp(),
               datetime(2026, 12, day, 6, 0 if day != 9 else 30).timestamp(), None)
              for day in range(7, 14)]
    report = weekly_report(nights, 8)
    assert report.startswith("Your sleep this week: 7 hours 4 minutes a night on average over 7 nights.")
    assert "Best on Wednesday with 7 hours 30 minutes" in report
    assert "go to bed 30 minutes earlier" in report
    assert weekly_report(nights[:2], 7.5) == ""
    for name in SOUNDS:
        path = sound_file(name, tmp_path)
        assert path.stat().st_size > 400_000 and sound_file(name, tmp_path) == path


async def test_caffeine_latency_and_away(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, module, *_ = morning

    class Monday(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 14)

    monkeypatch.setattr(module, "date", Monday)
    plugin.ctx.settings.set("wake_time", "06:00")
    reply = await say(jarvis, "I just had a coffee")
    assert reply.startswith("Noted")
    assert plugin.ctx.store.execute("SELECT what FROM drinks").fetchone() == ("coffee",)
    assert await say(jarvis, "ten minutes") is None
    up = datetime(2026, 12, 14, 7, 0)
    plugin.log_night((up - timedelta(hours=7)).timestamp(), up.timestamp(), alarm=True)
    assert await say(jarvis, "It took me about 25 minutes to fall asleep") == (
        "Noted: 25 minutes to fall asleep.")
    assert plugin.fall_asleep_minutes() == 25
    assert (await say(jarvis, "I'm away until the 20th")).startswith("Okay, no alarm")
    assert plugin.alarm_for(datetime(2026, 12, 19).date()) is None
    assert plugin.next_alarm(datetime(2026, 12, 19, 12, 0)) == datetime(2026, 12, 21, 6, 0)
    assert (await say(jarvis, "I'm back")).startswith("Welcome back.")
    assert await say(jarvis, "I'm back") is None


async def test_adaptive_morning_and_weekly_report(jarvis, morning, monkeypatch):  # noqa: F811
    plugin, _module, *_ = morning
    short = plugin.morning_ask(5 * 3600)
    assert "two short spoken sentences" in short and "nap at" in short
    assert "fall asleep" in short and plugin.latency_until
    good = plugin.morning_ask(8 * 3600)
    assert "top 3 priorities" in good and "fall asleep" not in good
    phoned = []

    async def on_phone(text):
        phoned.append(text)

    jarvis.manager.bus.subscribe("phone", on_phone)
    for day in range(7, 14):
        up = datetime(2026, 12, day, 6, 0)
        plugin.log_night((up - timedelta(hours=7)).timestamp(), up.timestamp(), alarm=True)
    await plugin.weekly(datetime(2026, 12, 12, 20, 0))
    assert not phoned
    await plugin.weekly(datetime(2026, 12, 13, 20, 0))
    await plugin.weekly(datetime(2026, 12, 13, 21, 0))
    assert len(phoned) == 1 and "Your sleep this week: 7 hours a night" in phoned[0]
    assert (await say(jarvis, "Sleep report")).startswith("Your sleep this week")


async def test_wake_sound_and_fade(jarvis, morning, monkeypatch, tmp_path):  # noqa: F811
    plugin, module, played, *_ = morning
    monkeypatch.setattr(module, "SOUND_DIR", tmp_path)
    plugin.ctx.settings.set("sound", "chimes")
    plugin.ctx.settings.set("fade_minutes", 3)
    plugin.ctx.settings.set("talk_first", False)
    FakeSpeakers.level = 0.5
    plugin.start_ringing()
    await asyncio.sleep(1.5)
    assert played and str(played[0]).endswith("chimes.wav")
    assert round(FakeSpeakers.level * 100) == 5
    await jarvis.manager.bus.publish("heard", "ok I'm up")
    assert played[-1] is False


async def test_timer_alarms_wake_the_pc_and_claude_knows(jarvis, morning):  # noqa: F811
    plugin, _module, *_, scripts, _ = morning
    timers = jarvis.manager.plugins["timers"].plugin
    await timers.send_next_alarm()
    reply = await say(jarvis, "Set an alarm for 6:30 every weekday")
    assert reply
    await timers.send_next_alarm()
    assert "Jarvis wake-up timer" in scripts[-1] and "-Once" in scripts[-1]
    due = timers.ctx.store.execute("SELECT MIN(due) FROM alarms").fetchone()[0]
    wake = datetime.fromtimestamp(due - 60)
    assert f"{wake:%Y-%m-%d %H:%M}" in scripts[-1]
    count = len(scripts)
    await timers.send_next_alarm()
    assert len(scripts) == count
    timers.ctx.store.execute("DELETE FROM alarms")
    await timers.send_next_alarm()
    assert "Unregister-ScheduledTask -TaskName 'Jarvis wake-up timer'" in scripts[-1]
    said = plugin.prompt_context()
    assert "The morning alarm is on: 06:00 every day" in said
    assert "wake the PC from sleep" in said and "Test the alarm" in said

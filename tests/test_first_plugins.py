import asyncio
import base64
import io
import json
import subprocess
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from PIL import Image

from brain.confirm import ConfirmGate
from brain.router import Router
from core.alerts import TimerAlert
from core.db import connect
from core.numbers import spoken_number
from core.paths import PLUGINS_DIR
from core.plugin import ToolResult
from core.plugin_manager import PluginManager
from core.settings import Settings

FAKE_APPS = [
    {"Name": "Google Chrome", "AppID": "Chrome"},
    {"Name": "Chrome Remote Desktop", "AppID": "crd"},
    {"Name": "Notepad", "AppID": "Microsoft.WindowsNotepad!App"},
    {"Name": "Uninstall Foo", "AppID": "foo-uninstall"},
]


class FakeSpeakers:
    level = 0.5
    muted = 0

    def GetMasterVolumeLevelScalar(self):
        return FakeSpeakers.level

    def SetMasterVolumeLevelScalar(self, level, context):
        FakeSpeakers.level = level

    def SetMute(self, muted, context):
        FakeSpeakers.muted = muted

    def GetMute(self):
        return FakeSpeakers.muted


async def nothing_open(plugin):
    """Stands in for Windows' media service. A real answer makes Windows raise a harmless error inside, for
    which pytest's faulthandler prints every thread, and that sometimes crashes Python."""


@pytest.fixture
async def jarvis(tmp_path, monkeypatch):
    """All real plugins loaded with a temporary database; no PowerShell, speakers, music player or web."""
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(
        stdout=json.dumps(FAKE_APPS)))
    monkeypatch.setattr("pycaw.pycaw.AudioUtilities.GetSpeakers",
                        lambda: SimpleNamespace(EndpointVolume=FakeSpeakers()))
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "d")
    await manager.load_all()
    monkeypatch.setattr(sys.modules["jarvis_plugin_system"], "open_windows", list)
    monkeypatch.setattr(sys.modules["jarvis_plugin_files"], "default_folders", list)
    monkeypatch.setattr(sys.modules["jarvis_plugin_media"].MediaPlugin, "session", nothing_open)
    monkeypatch.setattr(sys.modules["jarvis_plugin_media"], "Controller", lambda: SimpleNamespace(tap=lambda key: None))
    announced = []

    async def on_announce(text):
        announced.append(text)

    manager.bus.subscribe("announce", on_announce)
    gate = ConfirmGate()
    yield SimpleNamespace(manager=manager, router=Router(manager, gate), gate=gate,
                          announced=announced)
    await manager.teardown_all()
    db.close()


async def say(jarvis, text: str) -> str:
    reply = await jarvis.router.answer(text)
    return reply.text if reply else None


async def confirm(jarvis) -> str:
    return await jarvis.gate.take().run()


def test_all_plugins_load(jarvis):
    statuses = {name: info.status for name, info in jarvis.manager.plugins.items()}
    names = ["briefing", "calls", "capture", "clipboard", "clock", "coding", "companion", "conversation", "devices", "documents", "files", "focus", "gemini", "goals", "google", "growth", "habits", "hidden_browser", "housekeeping",
             "inbox", "interpreter", "journal", "knowledge", "lights", "media", "meetings", "memory", "mistakes", "modes", "money", "morning", "notes", "notion", "pc_health", "people",
             "personality", "phone", "prices", "projects", "protocols", "quick", "routines", "screen",
             "second_opinion", "selection",
             "selfcheck", "spend", "stage", "study", "system", "tasks", "telegram", "timers", "timetable", "todo", "undo",
             "updates", "watchers", "weather", "web", "windows"]
    assert statuses == {name: "loaded" for name in names}


def test_spoken_numbers():
    assert spoken_number("5") == 5
    assert spoken_number("twenty five") == 25
    assert spoken_number("a") == 1
    assert spoken_number("lots") is None


def test_clock_time_picks_the_next_moment():
    timers = __import__("jarvis_plugin_timers")
    now = datetime(2026, 12, 11, 15, 0)
    assert timers.clock_time("6", None, now) == datetime(2026, 12, 11, 18, 0)
    assert timers.clock_time("6 a.m.", None, now) == datetime(2026, 12, 12, 6, 0)
    assert timers.clock_time("9:30", "tomorrow", now) == datetime(2026, 12, 12, 9, 30)
    assert timers.clock_time("18.45", None, now) == datetime(2026, 12, 11, 18, 45)
    assert timers.clock_time("25", None, now) is None


@pytest.mark.parametrize("hour", [3, 12, 22])
def test_a_repeating_alarm_is_the_time_as_said_whenever_it_is_set(hour):
    from plugins.timers import plugin as timers

    now = datetime(2026, 12, 11, hour, 0)
    due = timers.clock_time("6:30", None, now, repeats=True)
    assert (due.hour, due.minute) == (6, 30) and due > now
    assert timers.clock_time("6:30 pm", None, now, repeats=True).hour == 18


async def test_timer_is_set_listed_and_announced(jarvis):
    assert await say(jarvis, "Set a timer for five minutes.") == "Timer set for 5 minutes."
    assert await say(jarvis, "How much time is left?") == (
        "The timer for 5 minutes has 5 minutes left.")
    plugin = jarvis.manager.plugins["timers"].plugin
    await plugin.announce_due(time.time() + 301)
    assert jarvis.announced == ["Your timer for 5 minutes is done."]
    assert await say(jarvis, "What timers do I have?") == "You have no running timers."


def test_alarm_repeats():
    from datetime import datetime

    from plugins.timers.plugin import first_allowed, next_after, repeat_key

    assert repeat_key("every weekday") == "weekdays"
    assert repeat_key("on weekends") == "weekends"
    assert repeat_key("every day") == repeat_key("daily") == "daily"
    assert repeat_key(None) == ""
    friday = datetime(2026, 12, 11, 7, 0)
    assert next_after(friday, "weekdays", friday) == datetime(2026, 12, 14, 7, 0)
    assert next_after(friday, "daily", friday) == datetime(2026, 12, 12, 7, 0)
    assert first_allowed(datetime(2026, 12, 12, 7, 0), "weekdays") == datetime(2026, 12, 14, 7, 0)
    week_later = datetime(2026, 12, 18, 9, 0)
    assert next_after(friday, "daily", week_later) == datetime(2026, 12, 19, 7, 0)


async def test_alarm_rings_until_heard_and_snoozes(jarvis, monkeypatch):
    import sys

    plugin = jarvis.manager.plugins["timers"].plugin
    timers = sys.modules[type(plugin).__module__]
    played = []
    monkeypatch.setattr(timers, "play_alarm", played.append)
    monkeypatch.setattr(timers, "RING_AFTER_SECS", 0)
    reply = await say(jarvis, "Set an alarm for 6:30 every weekday")
    assert reply.startswith("Alarm set for 06:30 every weekday, starting")
    due = plugin.alarms()[0][1]
    await plugin.announce_due(due + 1)
    assert jarvis.announced[-1] == "It's 06:30. This is your alarm."
    assert len(plugin.alarms()) == 1 and plugin.alarms()[0][1] > due
    await asyncio.sleep(0.05)
    assert played == [True]
    await jarvis.manager.bus.publish("heard", "snooze")
    await asyncio.sleep(0.05)
    assert played == [True, False]
    assert await say(jarvis, "Snooze for 5 minutes") == "Snoozed for 5 minutes."
    assert len(plugin.alarms()) == 2
    assert await say(jarvis, "Snooze") == "There's nothing to snooze."


async def test_reminders_and_cancel_needs_a_yes(jarvis):
    reply = await say(jarvis, "Remind me in 10 minutes to check the oven")
    assert reply == "Okay, in 10 minutes I'll remind you to check the oven."
    assert (await say(jarvis, "remind me tomorrow at 9 to call mom")).startswith(
        "Okay, I'll remind you at")
    assert await say(jarvis, "Cancel all my reminders") == (
        "Cancel your 2 reminders? Say yes or no.")
    assert await confirm(jarvis) == "Cancelled your 2 reminders."


async def test_notes(jarvis):
    assert await say(jarvis, "Note: buy milk") == "Noted."
    assert await say(jarvis, "Add call the bank to my notes") == "Noted."
    assert await say(jarvis, "What are my notes?") == "You have 2 notes: buy milk; call the bank."
    assert await say(jarvis, "Delete the last note") == "Delete your last note? Say yes or no."
    assert await confirm(jarvis) == "Deleted: call the bank."


async def test_weather_without_city_and_with_city(jarvis, monkeypatch):
    assert await say(jarvis, "What's the weather?") == "Which city are you in?"
    await jarvis.manager.update_setting("weather", "city", "Testville")
    plugin = jarvis.manager.plugins["weather"].plugin

    async def fake_get_json(url, params):
        if "geocoding" in url:
            return {"results": [{"name": "Testville", "latitude": 1, "longitude": 2}]}
        return {
            "current": {"temperature_2m": 7.4, "weather_code": 3, "wind_speed_10m": 10},
            "daily": {"time": ["2026-12-11", "2026-12-12"], "weather_code": [3, 61],
                      "temperature_2m_max": [9, 8], "temperature_2m_min": [3, 2],
                      "precipitation_probability_max": [40, 70]},
        }

    monkeypatch.setattr(plugin, "get_json", fake_get_json)
    assert await say(jarvis, "what's the weather like") == (
        "It's 7 degrees and cloudy. Today: cloudy, high 9, low 3, 40 percent chance of rain.")
    assert await say(jarvis, "Will it rain tomorrow?") == (
        "Tomorrow: light rain, high 8, low 2, 70 percent chance of rain.")


async def test_volume_changes_only_after_a_yes(jarvis):
    jarvis.manager.app_settings.set("confirm_simple", True)
    FakeSpeakers.level, FakeSpeakers.muted = 0.5, 0
    assert await say(jarvis, "Volume up") == "Set the volume to 60 percent? Say yes or no."
    assert round(FakeSpeakers.level * 100) == 50
    assert await confirm(jarvis) == "Volume 60."
    assert await say(jarvis, "Set the volume to 25%") == "Set the volume to 25 percent? Say yes or no."
    assert await confirm(jarvis) == "Volume 25."
    assert await say(jarvis, "what's the volume") == "The volume is 25 percent."
    assert jarvis.gate.pending is None


async def test_open_app(jarvis, monkeypatch):
    opened = []
    monkeypatch.setattr("os.startfile", opened.append)
    assert await say(jarvis, "Open Chrome") == "Opening Google Chrome."
    assert opened == ["shell:AppsFolder\\Chrome"]
    assert await say(jarvis, "launch uninstall foo") is None


def test_media_commands_match_and_play_music_goes_to_claude():
    import re

    from plugins.media.plugin import MediaPlugin

    plugin = MediaPlugin.__new__(MediaPlugin)
    intents = plugin.intents()

    def which(text):
        for index, intent in enumerate(intents):
            if any(re.fullmatch(p, text, re.IGNORECASE) for p in intent.patterns):
                return index
        return None

    assert which("Pause the music") == 0
    assert which("Resume") == 1
    assert which("Next song") == 2
    assert which("Previous song") == 3
    assert which("What's playing") == 4
    assert which("Play some relaxing music") is None
    assert which("Stop the timer") is None
    assert which("last week") is None


async def test_plugins_can_only_call_safe_tools_of_other_plugins(tmp_path):
    from core.db import connect
    from core.plugin_manager import PluginManager
    from core.settings import Settings

    db = connect(tmp_path / "t.db")
    manager = PluginManager(Settings(db), db, data_dir=tmp_path / "data")
    await manager.load_all()
    assert not (await manager.run_safe_tool("timers__list", {})).is_error
    assert (await manager.run_safe_tool("google__gmail_send", {"to": "a", "subject": "b",
                                                               "body": "c"})).is_error
    briefing = await manager.run_tool("briefing__today", {})
    assert "Timers and reminders" in briefing.content and briefing.untrusted
    await manager.teardown_all()
    db.close()


def test_google_events_read_as_short_lines():
    from plugins.google.plugin import event_line

    assert event_line({"id": "a1", "summary": "Dentist", "location": "Main St",
                       "start": {"dateTime": "2026-12-12T15:30:00+02:00"}}) == (
        "15:30: Dentist at Main St [id a1]")
    assert event_line({"id": "b2", "summary": "Holiday", "start": {"date": "2026-12-25"}}) == (
        "all day: Holiday [id b2]")


def test_google_all_day_events_and_email_text():
    import base64

    from plugins.google.plugin import next_day, plain_text, when_field

    assert when_field("2026-12-25") == {"date": "2026-12-25"}
    assert "dateTime" in when_field("2026-12-25T15:00")
    assert next_day("2026-12-31") == "2027-01-01"
    body = base64.urlsafe_b64encode(b"Hi Victor").decode()
    email = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": "PGI-"}},
        {"mimeType": "text/plain", "body": {"data": body}}]}
    assert plain_text(email) == "Hi Victor"


async def test_google_without_client_says_how_to_set_it_up(jarvis):
    result = await jarvis.manager.run_tool("google__calendar_today", {})
    assert result.is_error and "settings" in result.content
    tools = jarvis.manager.tools()
    assert tools["google__gmail_send"][1].risk == "confirm"
    assert tools["google__calendar_add_event"][1].risk == "confirm"
    assert tools["google__calendar_update_event"][1].risk == "confirm"
    assert tools["google__calendar_delete_event"][1].risk == "confirm"
    assert tools["google__gmail_search"][1].risk == "safe"
    assert tools["google__gmail_read"][1].risk == "safe"


async def test_clipboard_text_is_untrusted_and_cut(jarvis, monkeypatch):
    import sys

    plugin = jarvis.manager.plugins["clipboard"].plugin
    clipboard = sys.modules[type(plugin).__module__]
    monkeypatch.setattr(clipboard, "clipboard_text", lambda: "x" * 9000)
    result = await plugin.read({})
    assert result.untrusted and result.content.endswith("[... cut off]")
    monkeypatch.setattr(clipboard, "clipboard_text", lambda: "  ")
    assert "no text" in (await plugin.read({})).content


def test_morning_greeting_once_a_day_in_the_morning_when_the_user_is_there():
    from datetime import datetime

    from plugins.briefing.plugin import greeting_due

    morning = datetime(2026, 12, 12, 8, 30)
    assert greeting_due(morning, "2026-12-11", 7, idle_secs=5)
    assert not greeting_due(morning, "2026-12-12", 7, idle_secs=5)
    assert not greeting_due(morning, None, 9, idle_secs=5)
    assert not greeting_due(datetime(2026, 12, 12, 13, 0), None, 7, idle_secs=5)
    assert not greeting_due(morning, None, 7, idle_secs=600)


async def test_screenshot_is_saved(jarvis, monkeypatch, tmp_path):
    module = sys.modules["jarvis_plugin_system"]
    saved = []
    monkeypatch.setattr(module, "SCREENSHOT_DIR", tmp_path / "shots")
    monkeypatch.setattr(module.ImageGrab, "grab",
                        lambda all_screens: SimpleNamespace(save=saved.append))
    assert await say(jarvis, "Take a screenshot") == "Screenshot saved in Pictures, Screenshots."
    assert saved[0].parent == tmp_path / "shots" and saved[0].suffix == ".png"
    result = await jarvis.manager.run_tool("system__screenshot", {})
    assert not result.is_error and result.content.startswith("Saved ")


async def test_lock_asks_first_when_the_user_wants_that(jarvis, monkeypatch):
    jarvis.manager.app_settings.set("confirm_simple", True)
    locked = []
    monkeypatch.setattr(sys.modules["jarvis_plugin_system"], "lock_pc", lambda: locked.append(1))
    assert await say(jarvis, "Lock the computer") == "Lock the computer? Say yes or no."
    assert locked == []
    assert await confirm(jarvis) == "Locked."
    assert locked == [1]
    assert jarvis.manager.tools()["system__lock_pc"][1].risk == "confirm"


@pytest.mark.parametrize("text", [
    "Oh my fucking god. Okay, close yourself.", "Close yourself", "Quit Jarvis.",
    "Okay shut yourself down please", "Turn off Jarvis",
])
async def test_jarvis_quits_itself_after_a_yes(jarvis, text):
    quits = []

    async def on_quit(_):
        quits.append(1)

    jarvis.manager.bus.subscribe("quit", on_quit)
    assert (await say(jarvis, text)).startswith("Quit Jarvis?") and quits == []
    assert await confirm(jarvis) == "Goodbye." and quits == [1]


async def test_closing_another_app_is_not_quitting(jarvis):
    assert await say(jarvis, "Close Zebra") is None and jarvis.gate.pending is None


async def test_phone_gets_announcements_only_when_away_and_set_up(jarvis, monkeypatch):
    info = jarvis.manager.plugins["phone"]
    phone = sys.modules[type(info.plugin).__module__]
    pushed = []
    saved = {"topic": ""}
    settings = info.plugin.ctx.settings
    real_get = settings.get
    monkeypatch.setattr(settings, "get", lambda key: saved[key] if key in saved else real_get(key))

    async def fake_push(text):
        pushed.append(text)

    monkeypatch.setattr(info.plugin, "push", fake_push)
    monkeypatch.setattr(phone, "seconds_since_input", lambda: 600)

    async def announce(text):
        await jarvis.manager.bus.publish("announce", text)
        for _ in range(5):
            await asyncio.sleep(0)

    await announce(TimerAlert("Reminder: call mom.", "reminder"))
    assert pushed == []
    assert (await jarvis.manager.run_tool("phone__send", {"text": "hi"})).is_error
    saved["topic"] = "victor-jarvis-8f3k2"
    await announce(TimerAlert("Reminder: call mom.", "reminder"))
    await announce("Second opinion: unmarked text stays on the PC")
    assert pushed == ["Reminder: call mom."]
    monkeypatch.setattr(phone, "seconds_since_input", lambda: 5)
    await announce(TimerAlert("Your timer is done."))
    assert pushed == ["Reminder: call mom."]
    assert info.tools[0].risk == "confirm"
    saved["topic"] = "bad topic/with spaces"
    assert info.plugin.topic() == ""


async def test_web_search_uses_tavily_when_a_key_is_set(jarvis, monkeypatch):
    import httpx

    info = jarvis.manager.plugins["web"]
    settings = info.plugin.ctx.settings
    real_get = settings.get
    monkeypatch.setattr(settings, "get",
                        lambda key: "tvly-test" if key == "tavily_key" else real_get(key))
    sent = {}

    def reply(request):
        sent["auth"] = request.headers["Authorization"]
        sent["body"] = json.loads(request.content)
        return httpx.Response(200, json={"answer": "Lando Norris won.", "results": [
            {"title": "F1 result", "content": "Norris wins in Abu Dhabi"}]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(reply), **kw))
    result = await info.plugin.search({"query": "Who won the last F1 race?"})
    assert result.untrusted and "Answer: Lando Norris won." in result.content
    assert "- F1 result: Norris wins in Abu Dhabi" in result.content
    assert sent["auth"] == "Bearer tvly-test"
    assert sent["body"]["search_depth"] == "fast" and sent["body"]["include_answer"] == "basic"


async def test_look_sends_the_active_window_or_all_screens(jarvis, monkeypatch):
    module = sys.modules["jarvis_plugin_screen"]
    screens = Image.new("RGB", (4000, 2000), "white")
    monkeypatch.setattr(module.private_windows, "grab", lambda all_screens: screens)
    monkeypatch.setattr(module, "active_window_box", lambda: (100, 100, 900, 500))
    result = await jarvis.manager.run_tool("screen__look", {})
    assert "window the user is working in" in result.content
    assert Image.open(io.BytesIO(result.image)).size == (800, 400)

    result = await jarvis.manager.run_tool("screen__look", {"area": "screen"})
    assert "all screens" in result.content
    picture = Image.open(io.BytesIO(result.image))
    assert picture.format == "JPEG" and picture.size == (1568, 784)

    monkeypatch.setattr(module, "active_window_box", lambda: None)
    result = await jarvis.manager.run_tool("screen__look", {"area": "window"})
    assert "all screens" in result.content


WORK_MODE = {"name": "Work Mode", "steps": [
    {"tool": "notes__add_note", "args": {"text": "work mode on"}},
    {"tool": "system__open_app", "args": {"name": "notepad"}},
]}


async def test_routine_is_saved_and_runs_by_name_without_claude(jarvis, monkeypatch):
    opened = []
    monkeypatch.setattr(sys.modules["jarvis_plugin_system"].os, "startfile", opened.append,
                        raising=False)
    assert await say(jarvis, "Work mode") is None
    tools = jarvis.manager.tools()
    assert tools["protocols__save"][1].risk == "confirm"
    result = await jarvis.manager.run_tool("protocols__save", WORK_MODE)
    assert not result.is_error and "work mode" in result.content

    assert await say(jarvis, "Work mode.") == "Work mode: done."
    assert await say(jarvis, "Start the work mode routine") == "Work mode: done."
    assert len(opened) == 2
    notes = await jarvis.manager.run_tool("notes__list_notes", {})
    assert notes.content.count("work mode on") == 2
    assert "work mode" in (await jarvis.manager.prompt_context())["protocols"]

    result = await jarvis.manager.run_tool("protocols__delete", {"name": "work mode"})
    assert not result.is_error
    assert await say(jarvis, "Work mode") is None


async def test_routine_steps_must_be_safe_tools_and_failures_are_said(jarvis):
    for bad in ("system__lock_pc", "system__set_volume", "nothing__here", "protocols__run"):
        result = await jarvis.manager.run_tool(
            "protocols__save", {"name": "bad", "steps": [{"tool": bad}]})
        assert result.is_error
    assert await say(jarvis, "bad") is None

    steps = [{"tool": "notes__add_note", "args": {"text": "movie night"}},
             {"tool": "system__open_app", "args": {"name": "no such app"}}]
    await jarvis.manager.run_tool("protocols__save", {"name": "movie night", "steps": steps})
    assert (await say(jarvis, "Movie night")).startswith(
        "Movie night: done, but 1 step didn't work: Open an app (")
    result = await jarvis.manager.run_tool("protocols__run", {"name": "cinema"})
    assert result.is_error and "movie night" in result.content


CALENDAR = "2026-12-14:\n  all day: Ana's birthday\n  09:30: Standup at Room 2 [id abc]\n  15:00: Dentist"
INBOX = ("[id m1]\nFrom: Ana Pop <ana@example.com>\nSubject: Lunch tomorrow?\nDate: x\nPreview: hi"
         "\n\n[id m2]\nFrom: bank@example.com\nSubject: Your statement\nDate: x\nPreview: -")
FORECAST = "Berlin now: 8, cloudy\nChance of rain in the next hours: 14:00 10%, 15:00 20%, 16:00 80%"


def watchers_with(jarvis, replies: dict):
    """The watchers plugin with other plugins' tools replaced by canned text."""
    plugin = jarvis.manager.plugins["watchers"].plugin
    calls = []

    async def run_tool(name, args):
        calls.append((name, args))
        return ToolResult(replies[name]) if name in replies else ToolResult("off", is_error=True)

    plugin.ctx.run_tool = run_tool
    return plugin, calls


async def test_watchers_announce_a_meeting_once_shortly_before_it(jarvis):
    plugin, calls = watchers_with(jarvis, {"google__calendar_today": CALENDAR})
    await plugin.check(datetime(2026, 12, 14, 9, 0))
    assert jarvis.announced == []
    assert calls[0] == ("google__calendar_today", {"background": True})
    await plugin.check(datetime(2026, 12, 14, 9, 21))
    await plugin.check(datetime(2026, 12, 14, 9, 22))
    assert jarvis.announced == ["In 9 minutes: Standup at Room 2."]


async def test_watchers_announce_only_email_that_arrived_after_start(jarvis):
    replies = {"google__gmail_search": INBOX.split("\n\n")[1]}
    plugin, _ = watchers_with(jarvis, replies)
    monday = datetime(2026, 12, 14, 12, 0)
    await plugin.check(monday)
    assert jarvis.announced == []
    replies["google__gmail_search"] = INBOX
    plugin.checks = 0
    await plugin.check(monday)
    plugin.checks = 0
    await plugin.check(monday)
    assert jarvis.announced == ["New email from Ana Pop: Lunch tomorrow?"]


async def test_watchers_warn_about_rain_once_when_it_is_dry_now(jarvis):
    from plugins.watchers.plugin import rain_ahead

    assert rain_ahead(FORECAST, 60) == "16:00"
    assert rain_ahead(FORECAST, 90) is None
    assert rain_ahead(FORECAST.replace("14:00 10%", "14:00 70%"), 60) is None
    plugin, _ = watchers_with(jarvis, {"weather__forecast": FORECAST})
    await plugin.check(datetime(2026, 12, 14, 14, 5))
    plugin.checks = 0
    await plugin.check(datetime(2026, 12, 14, 14, 35))
    assert jarvis.announced == ["Heads up: rain is likely around 16:00."]


async def test_watchers_stay_silent_at_night_and_on_do_not_disturb(jarvis):
    from plugins.watchers.plugin import is_quiet

    assert is_quiet(23, 22, 7) and is_quiet(3, 22, 7) and not is_quiet(12, 22, 7)
    assert is_quiet(13, 12, 14) and not is_quiet(15, 12, 14)
    plugin, _ = watchers_with(jarvis, {"google__calendar_today": CALENDAR})
    assert "won't speak up" in await say(jarvis, "Do not disturb")
    await plugin.check(datetime(2026, 12, 14, 9, 25))
    assert jarvis.announced == []
    assert await say(jarvis, "You can talk again") == "Okay, I'll speak up again."
    assert await say(jarvis, "Don't disturb me for two hours") == "Okay, quiet for 2 hours."
    await plugin.say(datetime(2026, 12, 14, 12, 0), "hello")
    await jarvis.manager.run_tool("watchers__do_not_disturb", {"on": False})
    await plugin.say(datetime(2026, 12, 14, 23, 0), "at night")
    await plugin.say(datetime(2026, 12, 14, 12, 0), "at noon")
    assert jarvis.announced == ["at noon"]


async def test_weather_tool_lists_rain_by_hour():
    from plugins.weather.plugin import rain_by_hour

    hourly = {"time": ["2026-12-14T14:00", "2026-12-14T15:00"],
              "precipitation_probability": [10, 80]}
    assert rain_by_hour(hourly) == "14:00 10%, 15:00 80%"
    assert rain_by_hour({}) == ""


@pytest.fixture
def my_files(jarvis, monkeypatch, tmp_path):
    """The files plugin searching a temporary Documents folder with a few files in it."""
    import os
    import zipfile

    module = sys.modules["jarvis_plugin_files"]
    documents = tmp_path / "Documents"
    (documents / "taxes" / "node_modules").mkdir(parents=True)
    (documents / "taxes" / "Tax return 2025.txt").write_text("Refund: 420 euros. " + "x" * 9000)
    (documents / "taxes" / "node_modules" / "tax helper.txt").write_text("skip me")
    (documents / "old tax notes.txt").write_text("from long ago")
    os.utime(documents / "old tax notes.txt", (1_000_000_000, 1_000_000_000))
    (documents / "holiday.jpg").write_bytes(b"jpg")
    (documents / "setup.exe").write_bytes(b"MZ")
    with zipfile.ZipFile(documents / "Contract.docx", "w") as archive:
        archive.writestr("word/document.xml",
                         "<w:p><w:t>Notice period:</w:t></w:p><w:p><w:t>30 days</w:t></w:p>")
    (tmp_path / "secret.txt").write_text("outside the folders")
    monkeypatch.setattr(module, "default_folders", lambda: [documents])
    opened = []
    monkeypatch.setattr(module.os, "startfile", opened.append, raising=False)
    return SimpleNamespace(run=jarvis.manager.run_tool, folder=documents, opened=opened,
                           outside=tmp_path / "secret.txt")


async def test_files_are_found_by_name_type_and_date(my_files):
    result = await my_files.run("files__find", {"query": "tax return"})
    lines = result.content.splitlines()
    assert result.untrusted and len(lines) == 2
    assert lines[0].startswith(str(my_files.folder / "taxes" / "Tax return 2025.txt"))
    assert "old tax notes.txt" in lines[1] and "changed 2001-09-09" in lines[1]
    assert "node_modules" not in result.content

    recent = await my_files.run("files__find", {"query": "tax", "days": 7})
    assert "Tax return 2025" in recent.content and "old tax notes" not in recent.content
    pictures = await my_files.run("files__find", {"extension": ".JPG"})
    assert pictures.content.startswith(str(my_files.folder / "holiday.jpg"))
    nothing = await my_files.run("files__find", {"query": "passport"})
    assert nothing.content.startswith("No file matches")


async def test_files_are_read_only_inside_the_folders(my_files):
    text = await my_files.run("files__read", {"path": str(my_files.folder / "taxes" / "Tax return 2025.txt")})
    assert text.untrusted and text.content.startswith("Refund: 420 euros.")
    assert text.content.endswith("[... cut off]") and len(text.content) < 8100
    word = await my_files.run("files__read", {"path": str(my_files.folder / "Contract.docx")})
    assert word.content == "Notice period:\n30 days\n"
    picture = await my_files.run("files__read", {"path": str(my_files.folder / "holiday.jpg")})
    assert picture.is_error and "can't be read as text" in picture.content
    for path in (my_files.outside, my_files.folder / ".." / "secret.txt", my_files.folder / "nope.txt"):
        outside = await my_files.run("files__read", {"path": str(path)})
        assert outside.is_error and "outside" not in outside.content


async def test_files_open_documents_but_never_programs(my_files):
    opened = await my_files.run("files__open", {"path": str(my_files.folder / "holiday.jpg")})
    assert opened.content == "Opened holiday.jpg." and len(my_files.opened) == 1
    program = await my_files.run("files__open", {"path": str(my_files.folder / "setup.exe")})
    outside = await my_files.run("files__open", {"path": str(my_files.outside)})
    assert program.is_error and outside.is_error and len(my_files.opened) == 1


def claude_says(*blocks, stop_reason="end_turn"):
    usage = SimpleNamespace(input_tokens=1000, output_tokens=500,
                            cache_read_input_tokens=2000, cache_creation_input_tokens=None)
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason,
                           model="claude-opus-5-6", usage=usage)


def text(words):
    return SimpleNamespace(type="text", text=words)


def tool_call(name, args, call_id="call_1"):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=call_id)


def reminders(plugin) -> list:
    module = sys.modules[type(plugin).__module__]
    job = plugin.latest
    return [module.CUT_NOTE, module.EMPTY_NOTE, job.still_open(claude_says(text("x"), stop_reason="end_turn"), "x")]


class PretendMessages:
    """Claude's messages API for tests: create gives the whole answer, and stream gives the same one."""

    def __init__(self, create):
        self.create = create

    def stream(self, **request):
        return PretendStream(self.create(**request))


class PretendStream:
    events = ()

    def __init__(self, answer):
        self.answer = answer

    async def __aenter__(self):
        self.message = await self.answer
        return self

    async def __aexit__(self, *_):
        pass

    async def __aiter__(self):
        for event in self.events:
            yield event

    async def get_final_message(self):
        return self.message


def tasks_with(jarvis, monkeypatch, replies: list):
    """The tasks plugin with Claude replaced by scripted replies; records what was sent. When the job reminds
    Claude of what is still open and the script is over, Claude says the same once more."""
    plugin = jarvis.manager.plugins["tasks"].plugin
    sent, last = [], []

    async def create(**request):
        sent.append({**request, "messages": list(request["messages"])})
        if not replies and last and request["messages"][-1]["content"] in reminders(plugin):
            return last.pop()
        last[:] = [replies.pop(0)]
        return last[0]

    plugin.client = SimpleNamespace(beta=SimpleNamespace(messages=PretendMessages(create)))

    async def close():
        pass

    plugin.client.close = close
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    return plugin, sent


@pytest.mark.parametrize("stop,answer,status", [
    ("refusal", "", "failed"), ("end_turn", "  ", "failed"),
    ("max_tokens", "Truncated", "partial"), ("end_turn", "Answer", "done"),
])
async def test_background_unverified(jarvis, monkeypatch, stop, answer, status):
    plugin, _ = tasks_with(jarvis, monkeypatch, [claude_says(text(answer), stop_reason=stop)])
    await plugin.start({"goal": "Test"})
    await plugin.latest.running
    assert plugin.newest()["status"] == plugin.latest.progress.status == status
    assert ("task done" in jarvis.announced[-1]) == (status == "done")


async def test_background_task_uses_tools_then_announces_and_remembers(jarvis, monkeypatch):
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__add_note", {"text": "Flight: 120 euros"}),
                    tool_call("system__lock_pc", {}, "call_2"), stop_reason="tool_use"),
        claude_says(text("The cheapest flight is 120 euros.\n---\nDetails: Wizz, 7:40")),
    ])
    started = await jarvis.manager.run_tool("tasks__start", {"goal": "Find a cheap flight"})
    assert not started.is_error
    assert started.content == "task-1 · working."
    await plugin.latest.running

    assert jarvis.announced == ["Some steps need attention. Review the unfinished steps."]
    assert await say(jarvis, "What are my notes?") == "You have 1 note: Flight: 120 euros."
    names = [tool.get("name") for tool in sent[0]["tools"]]
    assert "web__search" in names and names[:-5] == sorted(names[:-5])
    assert names[-5:] == ["add_card", "update_plan", "set_deliverables", "use_computer", None]
    assert not [n for n in names if n and n.startswith(("tasks__", "screen__", "system__"))]
    assert sent[0]["model"] == "claude-opus-5-6" and sent[0]["fallbacks"] == "default"
    assert "notes__add_note" in names and "notes__delete_note" in names
    wrote, refused = sent[1]["messages"][-1]["content"]
    assert not wrote["is_error"]
    assert refused["is_error"] and "Not allowed" in refused["content"]
    full = await jarvis.manager.run_tool("tasks__result", {})
    assert "Status: partial" in full.content and "Details: Wizz, 7:40" in full.content
    assert "The cheapest flight" in (await jarvis.manager.prompt_context())["tasks"]


async def test_background_task_shows_each_step_in_the_window(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__list_notes", {}),
                    tool_call("system__lock_pc", {}, "call_2"), stop_reason="tool_use"),
        claude_says(text("Found one.\n---\nDetails: Wizz, 7:40")),
    ])
    shown = []

    async def show(work):
        shown.append(work)

    jarvis.manager.bus.subscribe("work", show)
    await jarvis.manager.run_tool("tasks__start", {"goal": "Find a cheap flight"})
    assert (shown[0]["kind"], shown[0]["goal"], shown[0]["steps"]) == (
        "background", "Find a cheap flight", [])
    await plugin.latest.running
    first_step = next(work for work in shown if work["steps"])
    assert [(s["title"], s["status"]) for s in first_step["steps"]] == [("Read your notes", "running")]
    last = shown[-1]
    assert last["status"] == "partial" and [s["status"] for s in last["steps"]] == ["ok", "error"]
    assert "Details: Wizz, 7:40" in last["result"] and "---" not in last["result"]


async def test_background_task_stops_at_the_step_limit_and_can_be_cancelled(jarvis, monkeypatch):
    again = [claude_says(text("Still looking."), tool_call("clock__now", {}), stop_reason="tool_use")
             for _ in range(3)]
    plugin, sent = tasks_with(jarvis, monkeypatch, again)
    await jarvis.manager.update_setting("tasks", "max_steps", 3)
    await jarvis.manager.run_tool("tasks__start", {"goal": "Endless job"})
    await plugin.latest.running
    assert jarvis.announced == ["Some steps need attention. I ran out of steps before finishing."]
    assert plugin.latest.progress.status == "partial"
    assert sent[2]["messages"][-1]["content"][-1]["text"].startswith("This was your last step")

    async def never(**request):
        await asyncio.sleep(60)

    plugin.client.beta.messages.create = never
    await jarvis.manager.run_tool("tasks__start", {"goal": "Slow job"})
    await asyncio.sleep(0)
    assert (await jarvis.manager.run_tool("tasks__cancel", {})).content == "Cancelled."
    await asyncio.gather(plugin.latest.running, return_exceptions=True)
    assert (await plugin.result({})).is_error
    assert "Status: cancelled" in (await plugin.result({"id": "task-2"})).content


async def test_background_agent_plans_and_deletes_only_after_a_yes(jarvis, monkeypatch):
    await say(jarvis, "Take a note: old idea")
    await say(jarvis, "Take a note: keep this")
    plan = [{"text": "Find the old note", "done": True}, {"text": "Delete it", "done": False}]
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("update_plan", {"steps": plan}, "p1"),
                    tool_call("notes__delete_note", {"id": 1}, "d1"), stop_reason="tool_use"),
        claude_says(tool_call("notes__delete_note", {"id": 2}, "d2"), stop_reason="tool_use"),
        claude_says(text("Deleted the old note; kept the other.")),
    ])
    asked, shown = [], []

    async def ask_yes(question):
        asked.append(question)
        if len(asked) == 1:
            await question["run"]()
        else:
            question["declined"]()

    async def show(work):
        shown.append(work)

    jarvis.manager.bus.subscribe("ask_yes", ask_yes)
    jarvis.manager.bus.subscribe("work", show)
    await jarvis.manager.run_tool("tasks__start", {"goal": "Clean up my notes"})
    await plugin.latest.running

    assert asked[0]["prompt"].startswith("Job 1 (Clean up my notes). For the background job, delete note from")
    assert asked[0]["prompt"].endswith("old idea?") and asked[0]["preview"] == "old idea"
    planned, yes = sent[1]["messages"][-1]["content"]
    assert planned["content"] == "Plan saved: 1 steps to go." and not yes["is_error"]
    no = sent[2]["messages"][-1]["content"][0]
    assert no["is_error"] and "didn't say yes" in no["content"]
    assert await say(jarvis, "What are my notes?") == "You have 1 note: keep this."
    assert shown[-1]["plan"] == plan and shown[-1]["status"] == "partial"
    row = plugin.ctx.store.execute("SELECT plan, log FROM tasks").fetchone()
    assert json.loads(row[0]) == plan and len(json.loads(row[1])) == 2


async def test_background_agent_goes_on_after_jarvis_restarts(jarvis, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr("jarvis_plugin_tasks.RESUME_AFTER_SECS", 0)
    plugin = jarvis.manager.plugins["tasks"].plugin
    plan = [{"text": "Read mail", "done": True}, {"text": "Write summary", "done": False}]
    store = plugin.ctx.store
    store.execute("INSERT INTO tasks (goal, status, result, started) VALUES "
                  "('older', 'running', '', 1)")
    store.execute("INSERT INTO tasks (goal, status, result, started, plan, log, checkpoint) VALUES "
                  "('Summarize my mail', 'running', '', 2, ?, ?, '{}')",
                  (json.dumps(plan), json.dumps(["google__gmail_search: 3 emails"])))
    await plugin.teardown()
    await plugin.setup()
    plugin, sent = tasks_with(jarvis, monkeypatch, [claude_says(text("Summary written."))])
    await plugin.latest.running

    first = sent[0]["messages"][0]["content"]
    assert first.startswith("Summarize my mail") and "[x] Read mail" in first
    assert "[ ] Write summary" in first and "google__gmail_search: 3 emails" in first
    assert jarvis.announced[-1] == "Some steps need attention. Review the unfinished steps."
    statuses = store.execute("SELECT goal, status FROM tasks ORDER BY id").fetchall()
    assert statuses == [("older", "failed"), ("Summarize my mail", "partial")]


async def test_background_withdraws_cancelled_approval(jarvis, monkeypatch):
    await say(jarvis, "Take a note: keep this")
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__delete_note", {"id": 1}), stop_reason="tool_use")])
    pending = asyncio.get_running_loop().create_future()
    withdrawn = []

    async def ask(question):
        pending.set_result(question["run"])

    async def withdraw(callback):
        withdrawn.append(callback)

    jarvis.manager.bus.subscribe("ask_yes", ask)
    jarvis.manager.bus.subscribe("withdraw_yes", withdraw)
    await plugin.start({"goal": "Delete a note"})
    stale = await asyncio.wait_for(pending, 2)
    await plugin.cancel({})
    assert withdrawn == [stale]
    assert "no longer active" in await stale()
    assert plugin.newest()["status"] == "cancelled"
    assert plugin.latest.journal[0]["approval"] == "closed"
    assert "keep this" in await say(jarvis, "What are my notes?")


async def test_background_retry_only_reads(jarvis, monkeypatch):
    monkeypatch.setattr("jarvis_plugin_tasks.RETRY_DELAYS", (0, 0))
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__list_notes", {}),
                    tool_call("notes__add_note", {"text": "Example"}, "two"),
                    tool_call("clock__now", {}, "three"), stop_reason="tool_use")])
    calls = []

    async def flaky(name, args):
        calls.append(name)
        if name == "notes__list_notes" and len(calls) == 3:
            return ToolResult("Recovered")
        return ToolResult("Timeout", is_error=True, transient=True)

    monkeypatch.setattr(plugin.ctx, "run_agent_tool", flaky)
    await plugin.start({"goal": "Read and write"})
    await plugin.latest.running
    assert calls == ["notes__list_notes"] * 3 + ["notes__add_note"]
    assert plugin.newest()["status"] == "uncertain"
    assert plugin.latest.journal[-1]["state"] == "uncertain" and len(sent) == 1


async def test_background_checkpoint_blocks_replay(jarvis, monkeypatch):
    monkeypatch.setattr("jarvis_plugin_tasks.RESUME_AFTER_SECS", 0)
    args = {"when": "2099-01-03T16:00", "text": "Review"}
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("timers__set_reminder", args),
                    tool_call("timers__set_reminder", args, "other"), stop_reason="tool_use"),
        claude_says(text("Ready"))])
    await plugin.start({"goal": "Set reminder"})
    await plugin.latest.running
    db = plugin.ctx.store
    timers = jarvis.manager.plugins["timers"].plugin.ctx.store
    assert timers.execute("SELECT COUNT(*) FROM alarms").fetchone()[0] == 1
    state = json.loads(db.execute("SELECT checkpoint FROM tasks").fetchone()[0])
    assert state["actions"][0]["receipt"]["kind"] == "reminder_set"
    assert state["actions"][0]["receipt"]["verified"]
    assert state["actions"][1]["attempts"] == 0
    db.execute("UPDATE tasks SET status='running'")
    await plugin.teardown()
    await plugin.setup()
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("timers__set_reminder", args, "again"), stop_reason="tool_use"), claude_says(text("Ready"))])
    await plugin.latest.running
    assert "Repeated action blocked" in str(sent[1]["messages"][-1]["content"]), "it goes on, and sets nothing twice"
    assert timers.execute("SELECT COUNT(*) FROM alarms").fetchone()[0] == 1


async def test_background_expired_approval_cannot_execute(jarvis, monkeypatch):
    await say(jarvis, "Take a note: preserve")
    monkeypatch.setattr("jarvis_plugin_tasks.ASK_WAIT_SECS", 0.02)
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__delete_note", {"id": 1}), stop_reason="tool_use"),
        claude_says(text("Finished"))])
    callbacks = []

    async def capture(question):
        callbacks.append(question["run"])

    jarvis.manager.bus.subscribe("ask_yes", capture)
    await plugin.start({"goal": "Delete one note"})
    await plugin.latest.running
    assert plugin.latest.journal[0]["approval"] == "expired"
    assert "no longer active" in await callbacks[0]()
    assert "preserve" in await say(jarvis, "What are my notes?")


async def test_background_interrupt_during_write(jarvis, monkeypatch):
    monkeypatch.setattr("jarvis_plugin_tasks.RESUME_AFTER_SECS", 0)
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__add_note", {"text": "Example"}), stop_reason="tool_use")])
    started = asyncio.Event()

    async def stalled(name, args):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(plugin.ctx, "run_agent_tool", stalled)
    await plugin.start({"goal": "Write a note"})
    await asyncio.wait_for(started.wait(), 2)
    assert (await plugin.cancel({"id": "task-other"})).is_error
    await plugin.teardown()
    await plugin.setup()
    plugin, sent = tasks_with(jarvis, monkeypatch, [])
    await plugin.latest.running
    assert not sent and plugin.newest()["status"] == "uncertain"
    assert "uncertain" in plugin.newest()["result"]


async def test_background_queue_priority_and_isolation(jarvis, monkeypatch):
    monkeypatch.setattr("jarvis_plugin_tasks.JOBS_AT_ONCE", 2)
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    entered = asyncio.Queue()
    gates = {name: asyncio.Event() for name in ("Inbox", "Research", "Document", "Urgent")}

    async def reply(**request):
        goal = request["messages"][0]["content"].splitlines()[0]
        await entered.put(goal)
        await gates[goal].wait()
        return claude_says(text(goal + " answer"))

    plugin.client.beta.messages.create = reply
    for goal in gates:
        await plugin.start({"goal": goal})
    assert await asyncio.wait_for(entered.get(), 2) == "Inbox"
    assert await asyncio.wait_for(entered.get(), 2) == "Research"
    assert len(plugin.active) == 2 and entered.empty()
    listing = await jarvis.manager.run_tool("tasks__list", {})
    assert "task-3 [queued] Document" in listing.content
    first, second = plugin.active.values()
    assert first.board is not second.board and first.journal is not second.journal
    assert (await plugin.cancel({})).is_error
    await plugin.prioritize("task-4")
    await plugin.cancel({"id": "task-2"})
    assert await asyncio.wait_for(entered.get(), 2) == "Urgent"
    assert not first.running.done()
    await plugin.cancel({"id": "task-3"})
    gates["Urgent"].set()
    gates["Inbox"].set()
    await asyncio.gather(*(job.running for job in plugin.active.values()))
    assert entered.empty()
    assert [j["status"] for j in plugin.overview()] == ["done", "cancelled", "cancelled", "done"]
    assert (await plugin.result({"id": "task-1"})).content.endswith("Inbox answer")
    assert (await plugin.result({"id": "task-4"})).content.endswith("Urgent answer")
    for number in (1, 4):
        plugin.ctx.store.execute("UPDATE tasks SET board=? WHERE id=?",
                                 (json.dumps({"title": str(number)}), number))
    assert plugin.newest_board("task-1")["title"] == "1"
    assert plugin.newest_board("task-4")["title"] == "4"
    assert plugin.newest_board("task-3") is None


async def test_background_queue_approval_ownership(jarvis, monkeypatch):
    await say(jarvis, "Take a note: first")
    await say(jarvis, "Take a note: second")
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    questions = asyncio.Queue()

    async def reply(**request):
        if len(request["messages"]) > 1:
            return claude_says(text("Finished"))
        number = int(request["messages"][0]["content"][0])
        return claude_says(tool_call("notes__delete_note", {"id": number}), stop_reason="tool_use")

    async def ask(question):
        await questions.put(question)

    jarvis.manager.bus.subscribe("ask_yes", ask)
    plugin.client.beta.messages.create = reply
    await plugin.start({"goal": "1 delete first"})
    q1 = await asyncio.wait_for(questions.get(), 2)
    await plugin.start({"goal": "2 delete second"})
    q2 = await asyncio.wait_for(questions.get(), 2)
    assert [j["status"] for j in plugin.overview()] == ["needs_you", "needs_you"]
    await plugin.cancel({"id": "task-1"})
    assert "Job 2" in q2["prompt"] and "no longer active" in await q1["run"]()
    await q2["run"]()
    await plugin.latest.running
    notes = await say(jarvis, "What are my notes?")
    assert "first" in notes and "second" not in notes


async def test_background_queue_restart_and_dependencies(jarvis, monkeypatch):
    monkeypatch.setattr("jarvis_plugin_tasks.RESUME_AFTER_SECS", 0)
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    for goal in ("First", "Second"):
        await plugin.start({"goal": goal})
    await plugin.start({"goal": "Last", "after": "task-1"})
    await plugin.teardown()
    await plugin.setup()
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(text("A")), claude_says(text("B")), claude_says(text("C"))])
    async with asyncio.timeout(3):
        while plugin.active:
            await asyncio.sleep(0.01)
    assert len(sent) == 3
    assert sent[-1]["messages"][0]["content"].startswith("Last")
    assert all(j["status"] == "done" for j in plugin.overview())
    plugin, _ = tasks_with(jarvis, monkeypatch, [claude_says(stop_reason="refusal")])
    await plugin.start({"goal": "Declined"})
    await plugin.start({"goal": "Skip me", "after": "task-4"})
    await plugin.latest.running
    await asyncio.sleep(0)
    assert plugin.newest()["status"] == "failed"


async def test_background_schedule_survives_busy_queue(jarvis, monkeypatch):
    monkeypatch.setattr("jarvis_plugin_tasks.JOBS_AT_ONCE", 2)
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    async def hold(**request):
        await asyncio.Event().wait()

    plugin.client.beta.messages.create = hold
    routines = jarvis.manager.plugins["routines"].plugin
    await plugin.start({"goal": "One"})
    await plugin.start({"goal": "Two"})
    await routines.schedule_tool({"kind": "task", "time": "09:00", "what": "Brief"})
    now = datetime(2026, 12, 14, 9, 1)
    real = routines.ctx.run_tool

    async def down(name, args):
        return ToolResult("Temporarily unavailable", is_error=True)

    monkeypatch.setattr(routines.ctx, "run_tool", down)
    await routines.run_due(now)
    db = routines.ctx.store
    key, next_try = db.execute("SELECT occurrence, next_try FROM due_jobs").fetchone()
    assert next_try > time.time() + 20
    monkeypatch.setattr(routines.ctx, "run_tool", real)
    db.execute("UPDATE due_jobs SET next_try=0")
    await routines.run_due(now)
    assert not db.execute("SELECT * FROM due_jobs").fetchall()
    assert plugin.newest()["goal"] == "Brief" and plugin.newest()["status"] == "queued"
    await plugin.start({"goal": "Brief", "_occurrence": key})
    assert len(plugin.overview()) == 3


async def test_background_immediate_cancel(jarvis, monkeypatch):
    plugin, sent = tasks_with(jarvis, monkeypatch, [])
    await plugin.start({"goal": "Stop before the first call"})
    await plugin.cancel({})
    assert not sent and plugin.newest()["status"] == plugin.latest.progress.status == "cancelled"


async def test_background_agent_uses_the_screen_only_after_a_yes(jarvis, monkeypatch):
    from plugins.tasks import computer
    from tests.test_computer_use import FakeDesktop

    monkeypatch.setattr(computer, "STILL_SECS", 0.05)
    monkeypatch.setattr(computer, "SETTLE_SECS", 0)
    screen_call = SimpleNamespace(type="tool_use", toolset_name="computer", id="s1",
                                  name="left_click", input={"coordinate": [5, 5]})
    refused = SimpleNamespace(type="tool_use", toolset_name="computer", id="s2",
                              name="type", input={"text": "my secret"})
    after = SimpleNamespace(type="tool_use", toolset_name="computer", id="s3",
                            name="key", input={"text": "Return"})
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(screen_call, stop_reason="tool_use"),
        claude_says(tool_call("use_computer", {"reason": "fill in a form"}, "u1"),
                    stop_reason="tool_use"),
        claude_says(screen_call, refused, after, stop_reason="tool_use"),
        claude_says(text("The form is filled in.")),
    ])
    desktop = FakeDesktop()
    monkeypatch.setattr("jarvis_plugin_tasks.WindowsDesktop", lambda: desktop)
    asked, shown = [], []

    async def ask_yes(question):
        asked.append(question["prompt"])
        desktop.field = ("password", "Password")
        await question["run"]()

    async def show(work):
        shown.append(work)

    jarvis.manager.bus.subscribe("ask_yes", ask_yes)
    jarvis.manager.bus.subscribe("work", show)
    await jarvis.manager.run_tool("tasks__start", {"goal": "Fill in the form"})
    await plugin.latest.running

    assert {"type": "computer_toolset_20260801"}.items() <= sent[0]["tools"][-1].items()
    early = sent[1]["messages"][-1]["content"][0]
    assert early["toolset_name"] == "computer" and early["is_error"]
    assert asked == [("Job 1 (Fill in the form). For the background job, may I use your mouse and keyboard to fill in a "
                      "form? Moving the mouse, typing or pressing Escape stops me at once.")]
    clicked, typed, not_run = sent[3]["messages"][-1]["content"]
    assert not clicked["is_error"] and typed["is_error"] and "password" in typed["content"]
    assert not_run["content"] == computer.NOT_RUN and not_run["toolset_name"] == "computer"
    assert desktop.done == [("click", 10, 10, "left", 1, ())]
    assert not plugin.latest.computer.active and shown[-1]["counts"]["hands"] is False
    assert any(work["counts"].get("hands") for work in shown)
    assert all("my secret" not in json.dumps(work) for work in shown)
    calls = jarvis.manager.db.execute(
        "SELECT tool, args FROM tool_calls WHERE plugin = 'tasks' ORDER BY id").fetchall()
    assert ("computer__type", "{}") in calls and ("tasks__use_computer", "{}") in calls


def selection_with(jarvis, monkeypatch, selected: str, clipboard="my own copy"):
    """The selection plugin with a fake app in front: Ctrl+C copies `selected`, Ctrl+V
    records what was pasted. Returns the fake app's state."""
    import sys

    module = sys.modules[type(jarvis.manager.plugins["selection"].plugin).__module__]
    app = {"clipboard": clipboard, "changes": 0, "pasted": [], "window": 42}

    def press(letter):
        if letter == "c" and selected:
            app["clipboard"], app["changes"] = selected, app["changes"] + 1
        if letter == "v":
            app["pasted"].append(app["clipboard"])

    def set_text(text, private=False):
        app["clipboard"], app["changes"] = text, app["changes"] + 1
        return True

    # Never the PC's real clipboard: with a password manager's copy on it, put_back marks the text private
    monkeypatch.setattr(module, "copied_privately", lambda: False)
    monkeypatch.setattr(module, "press_ctrl", press)
    monkeypatch.setattr(module, "keys_released", lambda: True)
    monkeypatch.setattr(module, "front_window", lambda: app["window"])
    monkeypatch.setattr(module, "clipboard_text", lambda: app["clipboard"])
    monkeypatch.setattr(module, "clipboard_changes", lambda: app["changes"])
    monkeypatch.setattr(module, "set_clipboard_text", set_text)
    monkeypatch.setattr(module, "COPY_WAIT_SECS", 0.05)
    monkeypatch.setattr(module, "PASTE_WAIT_SECS", 0)
    return app


async def test_selected_text_is_read_and_replaced_once_and_the_clipboard_is_put_back(
        jarvis, monkeypatch):
    app = selection_with(jarvis, monkeypatch, "give me the report now")
    run = jarvis.manager.run_tool
    tools = jarvis.manager.tools()
    assert tools["selection__read"][1].risk == tools["selection__replace"][1].risk == "safe"

    first = await run("selection__replace", {"text": "x"})
    assert first.is_error and app["pasted"] == []
    read = await run("selection__read", {})
    assert read.untrusted and read.content == "give me the report now"
    assert app["clipboard"] == "my own copy"
    done = await run("selection__replace", {"text": "Could you send me the report?"})
    assert not done.is_error and app["pasted"] == ["Could you send me the report?"]
    assert app["clipboard"] == "my own copy"
    again = await run("selection__replace", {"text": "second time"})
    assert again.is_error and len(app["pasted"]) == 1


async def test_selection_refuses_without_a_selection_or_in_another_window(jarvis, monkeypatch):
    app = selection_with(jarvis, monkeypatch, "")
    run = jarvis.manager.run_tool
    nothing = await run("selection__read", {})
    assert nothing.is_error and "No text is selected" in nothing.content

    app = selection_with(jarvis, monkeypatch, "hello there")
    await run("selection__read", {})
    app["window"] = 77
    moved = await run("selection__replace", {"text": "hi"})
    assert moved.is_error and "another window" in moved.content and app["pasted"] == []

    app["window"] = None
    own = await run("selection__read", {})
    assert own.is_error and "No other app" in own.content

    app = selection_with(jarvis, monkeypatch, "x" * 9000)
    too_long = await run("selection__read", {})
    assert too_long.content.endswith("too long to replace]")
    assert (await run("selection__replace", {"text": "short"})).is_error


async def test_files_are_found_by_the_words_inside_them(jarvis, my_files):
    plugin = jarvis.manager.plugins["files"].plugin
    early = await my_files.run("files__search_text", {"query": "notice period"})
    assert early.content.startswith("No file has those words") and "still being built" in early.content
    assert not early.untrusted

    assert await plugin.refresh_index() == 3
    assert await plugin.refresh_index() == 0
    found = await my_files.run("files__search_text", {"query": "notice period"})
    lines = found.content.splitlines()
    assert found.untrusted and lines[0].startswith(str(my_files.folder / "Contract.docx"))
    assert "30 days" in lines[1] and "still being built" not in found.content
    refund = await my_files.run("files__search_text", {"query": "refunds passport"})
    assert "Tax return 2025.txt" in refund.content and "skip me" not in refund.content
    by_name = await my_files.run("files__search_text", {"query": "contract"})
    assert "Contract.docx" in by_name.content

    (my_files.folder / "Contract.docx").unlink()
    (my_files.folder / "old tax notes.txt").write_text("the passport number is here")
    assert await plugin.refresh_index() == 1
    gone = await my_files.run("files__search_text", {"query": "notice period"})
    assert gone.content.startswith("No file has those words")
    changed = await my_files.run("files__search_text", {"query": "passport"})
    assert "old tax notes.txt" in changed.content

    await jarvis.manager.update_setting("files", "search_inside", False)
    off = await my_files.run("files__search_text", {"query": "passport"})
    assert off.is_error and "turned off" in off.content


async def test_watchers_keep_what_they_noticed_while_quiet_and_tell_it_later(jarvis, monkeypatch):
    import sys

    replies = {"google__calendar_today": CALENDAR,
               "google__gmail_search": INBOX.split("\n\n")[1],
               "weather__forecast": FORECAST}
    plugin, _ = watchers_with(jarvis, replies)
    module = sys.modules[type(plugin).__module__]
    idle = {"secs": 0.0}
    monkeypatch.setattr(module, "seconds_since_input", lambda: idle["secs"])

    assert await say(jarvis, "What did I miss?") == module.NOTHING_MISSED
    await say(jarvis, "Do not disturb")
    await plugin.check(datetime(2026, 12, 14, 9, 21))
    replies["google__gmail_search"] = INBOX
    plugin.checks = 0
    await plugin.check(datetime(2026, 12, 14, 9, 22))
    assert jarvis.announced == []

    await say(jarvis, "Do not disturb off")
    idle["secs"] = 600
    await plugin.check(datetime(2026, 12, 14, 9, 40))
    idle["secs"] = 0
    await plugin.check(datetime(2026, 12, 14, 9, 41))
    await plugin.check(datetime(2026, 12, 14, 9, 42))
    assert jarvis.announced == []
    await plugin.check(datetime(2026, 12, 14, 9, 43))
    assert jarvis.announced == [("While I was quiet: Standup at Room 2, at 09:30. "
                                 "New email from Ana Pop: Lunch tomorrow?")]
    await plugin.check(datetime(2026, 12, 14, 9, 44))
    assert len(jarvis.announced) == 1
    assert await say(jarvis, "Did I miss anything?") == module.NOTHING_MISSED


async def test_missed_things_go_into_the_briefing_once_and_old_ones_are_dropped(jarvis):
    from plugins.watchers.plugin import catch_up_text

    plugin, _ = watchers_with(jarvis, {})
    night = datetime(2026, 12, 14, 23, 30)
    await plugin.say(night, "said now", later="New email from Ana Pop: Lunch tomorrow?")
    await plugin.say(night, "rain", later=None)
    plugin.ctx.store.execute("INSERT INTO missed VALUES (?, ?)", (1_000_000.0, "ancient news"))
    briefing = await jarvis.manager.run_tool("briefing__today", {})
    assert "Noticed while Jarvis was quiet" in briefing.content
    assert "Lunch tomorrow?" in briefing.content and "ancient news" not in briefing.content
    again = await jarvis.manager.run_tool("watchers__missed", {})
    assert again.content == "Nothing was missed." and not again.untrusted

    many = [f"Email {number}." for number in range(1, 8)]
    assert catch_up_text(many) == ("While I was quiet: Email 3. Email 4. Email 5. Email 6. "
                                   "Email 7. And 2 more before that.")


def mornings(days: int, *sentences, start=1_797_000_000.0) -> list[tuple[float, str]]:
    """The same sentences said a few seconds apart on `days` mornings in a row."""
    return [(start + day * 86400 + number * 20, sentence)
            for day in range(days) for number, sentence in enumerate(sentences)]


def test_commands_said_together_on_several_days_are_found():
    from plugins.routines.plugin import as_command, repeated_groups

    assert as_command("Open Spotify.") == "open spotify"
    for not_a_command in ("What's the weather?", "what time is it", "Yes.", "thank you",
                          "please write a long email to my landlord about the broken heating"):
        assert as_command(not_a_command) is None

    said = mornings(3, "Open Spotify.", "What's the weather?", "Volume 30", "Yes")
    assert repeated_groups(said) == [(("open spotify", "volume 30"), said[-4][0])]
    assert repeated_groups(mornings(2, "Open Spotify.", "Volume 30")) == []
    same_day = [(1_797_000_000.0 + round_ * 3600 + n * 20, text)
                for round_ in range(4) for n, text in enumerate(("open spotify", "volume 30"))]
    assert repeated_groups(same_day) == []
    apart = [(ts + number % 2 * 3600, text) for number, (ts, text)
             in enumerate(mornings(3, "open spotify", "volume 30"))]
    assert repeated_groups(apart) == []
    three = repeated_groups(mornings(3, "open spotify", "volume 30", "play music"))
    assert three[0][0] == ("open spotify", "play music", "volume 30") and len(three) == 4


async def test_a_habit_is_offered_once_as_a_protocol(jarvis):
    plugin = jarvis.manager.plugins["routines"].plugin
    said = mornings(3, "Open Spotify.", "Volume 30", "Play music")
    plugin.ctx.user_messages = lambda since: [row for row in said if row[0] > since]
    now = said[-1][0] + 60

    await plugin.offer_habit(now + 3600)
    assert jarvis.announced == []
    await plugin.offer_habit(now)
    assert jarvis.announced == [('You often say "open spotify", "play music" and "volume 30" '
                                 "together. Want one command for all of it? Just say: make "
                                 "that a protocol.")]
    plugin.ctx.store.execute("UPDATE offered SET ts = ?", (time.time(),))
    assert "protocols__save" in plugin.prompt_context()
    await plugin.offer_habit(now + 2 * 86400)
    said += [(now + 2 * 86400 - 30, "open spotify"), (now + 2 * 86400 - 10, "volume 30")]
    await plugin.offer_habit(now + 2 * 86400)
    assert len(jarvis.announced) == 1
    plugin.ctx.store.execute("UPDATE offered SET ts = 0")
    assert "protocols__save" not in plugin.prompt_context()


async def test_a_scheduled_task_runs_once_at_its_time(jarvis):
    from plugins.routines.plugin import days_text, schedule_due

    monday_9 = datetime(2026, 12, 14, 9, 0)
    assert schedule_due(monday_9, 540, [0], None)
    assert schedule_due(monday_9.replace(minute=10), 540, [0], None)
    assert not schedule_due(monday_9.replace(minute=11), 540, [0], None)
    assert not schedule_due(monday_9.replace(hour=8, minute=59), 540, [0], None)
    assert not schedule_due(monday_9, 540, [1], None)
    assert not schedule_due(monday_9, 540, [0], "2026-12-14")
    assert days_text([0, 1, 2, 3, 4]) == "on weekdays" and days_text([4]) == "on Friday"

    run = jarvis.manager.run_tool
    routine = await run("routines__schedule", {"kind": "routine", "what": "cinema", "time": "9:00"})
    bad_time = await run("routines__schedule", {"kind": "task", "what": "x", "time": "25:00"})
    assert "protocols__schedule" in routine.content and bad_time.is_error
    saved = await run("routines__schedule", {"kind": "ask", "what": "News?", "time": "09:00",
                                             "days": ["mon", "tue"]})
    assert saved.content.startswith("Scheduled for 09:00 on Monday, Tuesday.")
    await run("routines__schedule", {"kind": "task", "what": "Summarize my week", "time": "9:05"})
    listed = (await run("routines__list", {})).content
    assert "[1] 09:00 on Monday, Tuesday: Jarvis answers: News?" in listed
    assert "[2] 09:05 every day: background task: Summarize my week" in listed

    plugin = jarvis.manager.plugins["routines"].plugin
    started = []

    async def run_tool(name, args):
        started.append((name, args))
        return ToolResult("ok")

    asked = []

    async def on_ask(text):
        asked.append(text)

    jarvis.manager.bus.subscribe("ask", on_ask)
    real_run_tool, plugin.ctx.run_tool = plugin.ctx.run_tool, run_tool
    await plugin.run_due(datetime(2026, 12, 13, 9, 1))
    assert started == asked == [] and jarvis.announced == []
    await plugin.run_due(monday_9.replace(minute=1))
    await plugin.run_due(monday_9.replace(minute=2))
    assert asked == ["News?"]
    await plugin.run_due(monday_9.replace(minute=6))
    assert started[0][1].pop("_occurrence").endswith("/2026-12-14")
    assert started == [("tasks__start", {"goal": "Summarize my week"})]

    plugin.ctx.run_tool = real_run_tool
    assert (await run("routines__unschedule", {"id": 2})).content == "Removed."
    assert (await run("routines__unschedule", {"id": 1})).content == "Removed."
    assert (await run("routines__list", {})).content == "Nothing is scheduled."


async def test_claude_calls_are_logged_and_the_spend_is_said_per_source(jarvis):
    from core.usage import cost, log_usage, spend_since
    from plugins.spend.plugin import money, period_start

    assert cost("claude-haiku-5-5", 1_000_000, 0, 0, 0) == pytest.approx(0.10)
    assert cost("claude-opus-5-6", 1000, 500, 2000, 0) == pytest.approx(0.0144)
    assert cost("some-new-model", 0, 1_000_000, 0, 0) == pytest.approx(20)
    assert [money(d) for d in (0.004, 0.012, 0.034, 1.239)] == [
        "less than a cent", "1 cent", "3 cents", "$1.24"]
    wednesday = datetime(2026, 12, 16, 15, 30)
    assert period_start("today", wednesday) == datetime(2026, 12, 16)
    assert period_start("this week", wednesday) == datetime(2026, 12, 14)
    assert period_start("this month", wednesday) == datetime(2026, 12, 1)

    db = jarvis.manager.db
    assert await say(jarvis, "How much did I spend today?") == (
        "Nothing today: nothing that costs money was used.")
    log_usage(db, "voice", "claude-haiku-5-5", 4, 18, 10_000, 100)
    assert await say(jarvis, "What's my bill today?") == "Less than a cent today."
    log_usage(db, "voice", "claude-haiku-5-5", 100_000, 20_000, 400_000, 0)
    assert await say(jarvis, "How much did I spend today?") == "About 2 cents today."
    jarvis.manager.plugins["tasks"].plugin.ctx.log_usage("claude-opus-5-6", 50_000, 10_000, 0, 0)
    db.execute("INSERT INTO usage (id, ts, source, model, tokens_in, tokens_out, cache_read, cache_write, provider, dollars) VALUES "
               "(NULL, 1000, 'voice', 'claude-opus-5-6', 9000000, 0, 0, 0, 'Claude', NULL)")
    assert spend_since(db, 0)["questions"] > 36
    assert await say(jarvis, "What did Claude cost this month?") == (
        "About 42 cents this month: 40 cents for background tasks, 2 cents for questions.")


async def test_research_task_builds_a_board_with_cards_and_sources(jarvis, monkeypatch):
    async def search(args):
        return ToolResult("VR is growing.\nSources:\n- Quest sales — https://a.example/quest\n"
                          "- Market — https://b.example/vr", untrusted=True)

    monkeypatch.setattr(jarvis.manager.tools()["web__search"][1], "handler", search)
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("web__search", {"query": "state of VR"}), stop_reason="tool_use"),
        claude_says(tool_call("add_card", {"kind": "number", "title": "Headsets sold",
                                           "value": "≈20m", "text": "In 2026",
                                           "board_title": "State of VR"}, "c1"),
                    tool_call("add_card", {"kind": "bars", "title": "Share (%)",
                                           "bars": [{"label": "Quest", "value": 70},
                                                    {"label": "Other", "value": 30}]}, "c2"),
                    tool_call("add_card", {"kind": "bars", "title": "Too few",
                                           "bars": [{"label": "One", "value": 1}]}, "c3"),
                    stop_reason="tool_use"),
        claude_says(text("VR is growing, led by Quest.\n---\nMore details.")),
    ])
    shown, boards = [], []

    async def show(work):
        shown.append(work)

    async def board(value):
        boards.append(value)

    jarvis.manager.bus.subscribe("work", show)
    jarvis.manager.bus.subscribe("board", board)
    assert await say(jarvis, "show the report") == (
        "There's no report yet. Ask me to research something first.")
    await jarvis.manager.run_tool("tasks__start", {"goal": "Research the state of VR"})
    await plugin.latest.running

    names = [tool.get("name", tool.get("type")) for tool in sent[0]["tools"][-5:]]
    assert names == ["add_card", "update_plan", "set_deliverables", "use_computer",
                     "computer_toolset_20260801"]
    refused = sent[2]["messages"][-1]["content"][2]
    assert refused["is_error"] and "at least two bars" in refused["content"]
    assert [s["title"] for s in shown[-1]["steps"]] == ["Search the web"]
    assert shown[-1]["counts"] == {"cards": 2, "sources": 2, "step": 3, "steps": 40}
    assert jarvis.announced == [("Some steps need attention. Review the unfinished steps. The report "
                                 "has 2 cards from 2 sources. Say show the report to see it.")]

    assert await say(jarvis, "Show me the report on screen") == "Report's up: 2 cards, 2 sources."
    shown_board = boards[-1]
    assert shown[-1]["steps"][0]["sources"] == shown_board["sources"]
    assert shown_board["title"] == "State of VR"
    assert [card["kind"] for card in shown_board["cards"]] == ["number", "bars"]
    assert shown_board["cards"][0]["value"] == "≈20m"
    assert shown_board["sources"][0] == {"title": "Quest sales", "url": "https://a.example/quest"}
    assert await say(jarvis, "close the report") == "Report's away."
    assert boards[-1] is None


def test_cards_are_checked_before_they_go_on_the_board():
    from plugins.tasks.board import make_card

    assert make_card({"kind": "chart", "title": "X"}).startswith("A card needs a kind")
    assert make_card({"kind": "text", "title": "X"}) == "A text card needs text."
    assert make_card({"kind": "number", "title": "X"}) == "A number card needs a value."
    assert make_card({"kind": "list", "title": "X", "points": ["", " "]}) == "A list card needs points."
    listed = make_card({"kind": "list", "title": "Picks", "points": [str(n) for n in range(9)]})
    assert listed["points"] == ["0", "1", "2", "3", "4", "5"]
    bars = make_card({"kind": "bars", "title": "B", "bars": [
        {"label": "a", "value": 1}, {"label": "b", "value": "lots"}, {"label": "c", "value": 2.5}]})
    assert [bar["label"] for bar in bars["bars"]] == ["a", "c"]


async def saved_board(jarvis, monkeypatch, cards):
    """A finished research task whose board has these cards (add_card arguments)."""
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(*[tool_call("add_card", card, f"c{n}") for n, card in enumerate(cards)],
                    stop_reason="tool_use"),
        claude_says(text("Done.")),
    ])
    await jarvis.manager.run_tool("tasks__start", {"goal": "Research VR"})
    await plugin.latest.running
    return plugin


def listen(jarvis, topic):
    heard = []

    async def keep(value):
        heard.append(value)

    jarvis.manager.bus.subscribe(topic, keep)
    return heard


async def test_walking_through_the_report_speaks_card_by_card(jarvis, monkeypatch):
    plugin = await saved_board(jarvis, monkeypatch, [
        {"kind": "number", "title": "Headsets sold", "value": "≈20m", "board_title": "VR"},
        {"kind": "text", "title": "Why", "text": "Cheaper.", "say": "Mostly, they got cheaper."}])
    monkeypatch.setattr(sys.modules["jarvis_plugin_tasks"], "START_SPEAKING_SECS", 0.05)
    focus, said = listen(jarvis, "board_focus"), listen(jarvis, "announce")
    said.clear()
    assert await say(jarvis, "walk me through the report") == "Okay, here goes."
    await plugin.presenting
    assert said == ["Here's VR. Headsets sold: ≈20m.", "Mostly, they got cheaper.",
                    "That's the report."]
    assert focus == [0, 1, None]


async def test_the_presentation_waits_for_each_card_and_stops_when_the_user_talks(jarvis,
                                                                                   monkeypatch):
    plugin = await saved_board(jarvis, monkeypatch, [
        {"kind": "text", "title": "One", "text": "First."},
        {"kind": "text", "title": "Two", "text": "Second."}])
    focus, said = listen(jarvis, "board_focus"), listen(jarvis, "announce")
    said.clear()
    await jarvis.manager.run_tool("tasks__show_report", {"walk": True})

    async def engine(event):
        await jarvis.manager.bus.publish("engine", event)
        await asyncio.sleep(0)

    for value in ("speaking", "idle"):
        await engine({"type": "status", "value": value})
    assert focus == [0] and said == ["Here's Research VR. One. First."]
    await engine({"type": "status", "value": "speaking"})
    await engine({"type": "status", "value": "listening"})
    await plugin.presenting
    assert focus == [0, None] and len(said) == 1


async def test_picture_cards_only_use_pages_a_tool_returned(jarvis, monkeypatch):
    from plugins.tasks import pictures

    async def search(args):
        return ToolResult("Sources:\n- Quest 4 review — https://a.example/review", untrusted=True)

    async def page_picture(page):
        return "data:image/jpeg;base64,AAAA" if page == "https://a.example/review" else None

    async def thumbnail(video_id):
        return f"data:image/jpeg;base64,{video_id}"

    monkeypatch.setattr(jarvis.manager.tools()["web__search"][1], "handler", search)
    monkeypatch.setattr(pictures, "page_picture", page_picture)
    monkeypatch.setattr(pictures, "video_thumbnail", thumbnail)
    plugin, sent = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("web__search", {"query": "quest 4"}), stop_reason="tool_use"),
        claude_says(
            tool_call("add_card", {"kind": "picture", "title": "Quest 4",
                                   "page": "https://a.example/review"}, "c1"),
            tool_call("add_card", {"kind": "picture", "title": "Elsewhere",
                                   "page": "https://evil.example/x"}, "c2"),
            tool_call("add_card", {"kind": "video", "title": "Trailer",
                                   "page": "https://youtu.be/dQw4w9WgXcQ?t=3"}, "c3"),
            tool_call("add_card", {"kind": "video", "title": "Not YouTube",
                                   "page": "https://vimeo.com/1"}, "c4"),
            stop_reason="tool_use"),
        claude_says(text("Done.")),
    ])
    await jarvis.manager.run_tool("tasks__start", {"goal": "Quest 4"})
    await plugin.latest.running
    results = sent[2]["messages"][-1]["content"]
    assert [result["is_error"] for result in results] == [False, True, False, True]
    assert "one of the sources" in results[1]["content"]
    picture, video = plugin.newest_board()["cards"]
    assert picture["picture"] == "data:image/jpeg;base64,AAAA"
    assert video["page"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert video["picture"] == "data:image/jpeg;base64,dQw4w9WgXcQ"


async def test_pictures_come_only_from_public_https_addresses():
    from plugins.tasks import pictures

    for address in ("http://a.example/x", "https://localhost/x", "https://127.0.0.1/x",
                    "https://192.168.1.10/x", "https://[::1]/x", "file:///C:/x"):
        assert not await pictures.is_public(address), address
        assert await pictures.fetch(address, 100) is None
    assert pictures.youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1") == "dQw4w9WgXcQ"
    assert pictures.youtube_id("https://youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert pictures.youtube_id("https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ") is None
    html = ('<head><meta name="x" content="y"><meta content="/img/a.png?w=1&amp;h=2" '
            'property="og:image"></head>')
    assert pictures.preview_address("https://a.example/p/1", html) == (
        "https://a.example/img/a.png?w=1&h=2")
    assert pictures.preview_address("https://a.example/", "<p>no picture</p>") is None
    picture = io.BytesIO()
    Image.new("RGB", (2000, 1000), "red").save(picture, "PNG")
    small = pictures.small_jpeg(picture.getvalue())
    assert small.startswith("data:image/jpeg;base64,")
    with Image.open(io.BytesIO(base64.b64decode(small.split(",", 1)[1]))) as shown:
        assert shown.size == (720, 360)
    assert pictures.small_jpeg(b"<html>not a picture</html>") is None


async def test_personality_adds_the_chosen_style_and_name(jarvis):
    assert (await jarvis.manager.prompt_context()).get("personality", "") == ""
    await jarvis.manager.update_setting("personality", "style", "cheeky")
    await jarvis.manager.update_setting("personality", "call_me", "  boss ")
    context = (await jarvis.manager.prompt_context())["personality"]
    assert "cheeky" in context and 'called "boss"' in context


async def test_big_screen_by_voice_and_not_mistaken_for_an_app(jarvis):
    stage = listen(jarvis, "stage")
    assert await say(jarvis, "Big screen please") == "Going big."
    assert await say(jarvis, "hologram mode") == "Going big."
    assert await say(jarvis, "close the hologram") == "Back to normal."
    assert await say(jarvis, "back to normal") == "Back to normal."
    assert stage == [True, True, False, False]


async def test_delete_last_note_keeps_the_approved_target(jarvis):
    notes = jarvis.manager.plugins["notes"].plugin
    notes.add("original")
    await say(jarvis, "Delete the last note")
    assert jarvis.gate.pending.preview == "original"
    notes.add("newer")
    assert await confirm(jarvis) == "Deleted: original."
    assert notes.newest(1)[0][2] == "newer"


async def test_files_shutdown_waits_for_index_worker(jarvis, monkeypatch):
    import threading

    plugin = jarvis.manager.plugins["files"].plugin
    module = sys.modules["jarvis_plugin_files"]
    await plugin.on_settings_changed("search_inside", False)
    started = threading.Event()
    finished = threading.Event()

    def index(store, folders, stop, voice_busy):
        started.set()
        assert stop.wait(2)
        time.sleep(0.02)
        store.execute("SELECT 1")
        finished.set()
        return 0

    monkeypatch.setattr(module, "INDEX_START_SECS", 0)
    monkeypatch.setattr(module, "update_index", index)
    await plugin.on_settings_changed("search_inside", True)
    assert await asyncio.to_thread(started.wait, 2)
    await plugin.teardown()
    assert finished.is_set()


async def test_common_local_phrasings(jarvis):
    for question in ("Tell me what time it is", "What time is it right now?"):
        assert (await say(jarvis, question)).startswith("It's ")
    assert (await say(jarvis, "What's my volume set to?")).startswith("The volume is ")
    for text in ("Skip to the next track", "Go back one song", "What song is playing right now?",
                 "What's the name of this song?"):
        assert jarvis.router.safe_match(text)[0].name == "media"
    _, intent, match = jarvis.router.safe_match("What time is it right now in Rome?")
    assert intent.handler.__name__ == "say_time_in" and match.groups == {"place": "Rome"}
    assert not jarvis.router.safe_match("What song is playing right now in the movie?")


async def test_index_yields_during_voice_and_resumes(jarvis, my_files):
    plugin = jarvis.manager.plugins["files"].plugin
    bus = jarvis.manager.bus
    await bus.publish("engine", {"type": "status", "value": "listening"})
    task = asyncio.create_task(plugin.refresh_index())
    try:
        for status in ("thinking", "speaking"):
            await bus.publish("engine", {"type": "status", "value": status})
            assert plugin.voice_busy.is_set()
            await asyncio.sleep(0.1)
            assert not task.done()
            assert not plugin.newest(1)
    finally:
        await bus.publish("engine", {"type": "status", "value": "idle"})
    assert await asyncio.wait_for(task, timeout=5) == 3


async def test_old_job_statuses_move_to_the_shared_list(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [])
    store = plugin.ctx.store
    for status in ("review", "incomplete", "stopped", "done"):
        store.execute("INSERT INTO tasks (goal, status, result, started) VALUES (?, ?, '', 1)",
                      (status, status))
    await plugin.teardown()
    await plugin.setup()
    assert store.execute("SELECT goal, status FROM tasks ORDER BY id").fetchall() == [
        ("review", "partial"), ("incomplete", "partial"), ("stopped", "failed"), ("done", "done")]


async def test_an_unchecked_write_is_never_called_done(jarvis, monkeypatch):
    plugin, _ = tasks_with(jarvis, monkeypatch, [
        claude_says(tool_call("notes__add_note", {"text": "Flight: 120 euros"}), stop_reason="tool_use"),
        claude_says(text("Saved the note."))])

    async def no_proof(name, args):
        return ToolResult("Saved.")

    monkeypatch.setattr(plugin.ctx, "run_agent_tool", no_proof)
    await plugin.start({"goal": "Note the flight"})
    await plugin.latest.running
    assert plugin.newest()["status"] == "partial"
    assert "I couldn't check write a note" in plugin.newest()["result"]

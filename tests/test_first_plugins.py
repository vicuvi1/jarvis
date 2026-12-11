import json
import subprocess
import sys
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from brain.confirm import ConfirmGate
from brain.router import Router
from core.db import connect
from core.numbers import spoken_number
from core.paths import PLUGINS_DIR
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


@pytest.fixture
async def jarvis(tmp_path, monkeypatch):
    """All real plugins loaded with a temporary database; no PowerShell, speakers or web."""
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(
        stdout=json.dumps(FAKE_APPS)))
    monkeypatch.setattr("pycaw.pycaw.AudioUtilities.GetSpeakers",
                        lambda: SimpleNamespace(EndpointVolume=FakeSpeakers()))
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "d")
    await manager.load_all()
    announced = []

    async def on_announce(text):
        announced.append(text)

    manager.bus.subscribe("announce", on_announce)
    gate = ConfirmGate()
    yield SimpleNamespace(manager=manager, router=Router(manager, gate), gate=gate,
                          announced=announced)
    await manager.teardown_all()


async def say(jarvis, text: str) -> str:
    reply = await jarvis.router.answer(text)
    return reply.text if reply else None


async def confirm(jarvis) -> str:
    return await jarvis.gate.take().run()


def test_all_plugins_load(jarvis):
    statuses = {name: info.status for name, info in jarvis.manager.plugins.items()}
    names = ["briefing", "clipboard", "clock", "google", "media", "memory", "notes", "system",
             "timers", "weather", "web"]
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


async def test_timer_is_set_listed_and_announced(jarvis):
    assert await say(jarvis, "Set a timer for five minutes.") == "Timer set for 5 minutes."
    assert await say(jarvis, "How much time is left?") == (
        "The timer for 5 minutes has 5 minutes left.")
    plugin = jarvis.manager.plugins["timers"].plugin
    await plugin.announce_due(time.time() + 301)
    assert jarvis.announced == ["Your timer for 5 minutes is done."]
    assert await say(jarvis, "What timers do I have?") == "You have no timers or reminders."


async def test_reminders_and_cancel_needs_a_yes(jarvis):
    reply = await say(jarvis, "Remind me in 10 minutes to check the oven")
    assert reply == "Okay, in 10 minutes I'll remind you to check the oven."
    assert (await say(jarvis, "remind me tomorrow at 9 to call mom")).startswith(
        "Okay, I'll remind you at")
    assert await say(jarvis, "Cancel all my reminders") == (
        "Cancel all your timers and reminders? Say yes or no.")
    assert await confirm(jarvis) == "Cancelled 2."


async def test_notes(jarvis):
    assert await say(jarvis, "Note: buy milk") == "Noted."
    assert await say(jarvis, "Add call the bank to my notes") == "Noted."
    assert await say(jarvis, "What are my notes?") == "You have 2 notes: buy milk; call the bank."
    assert await say(jarvis, "Delete the last note") == "Delete your last note? Say yes or no."
    assert await confirm(jarvis) == "Deleted: call the bank."


async def test_weather_without_city_and_with_city(jarvis, monkeypatch):
    assert "Set your city" in await say(jarvis, "What's the weather?")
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


async def test_volume_changes_right_away(jarvis):
    FakeSpeakers.level = 0.5
    assert await say(jarvis, "Volume up") == "Volume 60."
    assert await say(jarvis, "Set the volume to 25%") == "Volume 25."
    assert await say(jarvis, "what's the volume") == "The volume is 25 percent."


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


async def test_lock_asks_first(jarvis, monkeypatch):
    locked = []
    monkeypatch.setattr(sys.modules["jarvis_plugin_system"], "lock_pc", lambda: locked.append(1))
    assert await say(jarvis, "Lock the computer") == "Lock the computer? Say yes or no."
    assert locked == []
    assert await confirm(jarvis) == "Locked."
    assert locked == [1]
    assert jarvis.manager.tools()["system__lock_pc"][1].risk == "confirm"

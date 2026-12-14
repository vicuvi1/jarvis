from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from core.alerts import TimerAlert
from tests.test_desktop_app import make_app
from tests.test_first_plugins import jarvis  # noqa: F401
from ui.app import Api
from voice.engine import VoiceEngine


async def test_notification_filters(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    api = Api(app)
    app.tray.notify = Mock()
    engine = SimpleNamespace(manager=app.manager, _announce=AsyncMock())
    api.set_alert("alerts_desktop", "timers")
    api.set_alert("alerts_voice", "off")
    await app.notify("Reminder: unrelated text")
    app.tray.notify.assert_not_called()
    await app.notify(TimerAlert("Time"))
    app.tray.notify.assert_called_once_with("Time")
    await VoiceEngine._notification(engine, TimerAlert("Time"))
    engine._announce.assert_not_awaited()
    api.set_alert("alerts_voice", "all")
    api.set_alert("alerts_until", 60)
    await VoiceEngine._notification(engine, "Finished")
    engine._announce.assert_not_awaited()
    api.set_alert("alerts_until", 0)
    await VoiceEngine._notification(engine, "Finished")
    engine._announce.assert_awaited_once_with("Finished")
    with pytest.raises(ValueError):
        api.set_alert("mini_seconds", -1)
    with pytest.raises(ValueError):
        api.set_alert("brain", "off")
    app.window = Mock()
    assert not app.big_screen
    for on in (True, True, False, False):
        assert app.set_big_screen(on) is on
    assert app.window.toggle_fullscreen.call_count == 2


async def test_alarm_push_filter(jarvis, monkeypatch):  # noqa: F811
    manager = jarvis.manager
    phone = manager.plugins["phone"].plugin
    manager.app_settings.set("alerts_phone", "timers")
    manager.app_settings.set("plugin.phone.only_when_away", False)
    monkeypatch.setattr(phone, "topic", lambda: "mock")
    monkeypatch.setattr(phone, "push", AsyncMock())
    await manager.bus.publish("announce", "Task finished")
    phone.push.assert_not_awaited()
    timers = manager.plugins["timers"].plugin
    timers.add(100, "reminder", "Call", "Call Alex")
    await timers.announce_due(101)
    phone.push.assert_awaited_once_with("Call Alex")

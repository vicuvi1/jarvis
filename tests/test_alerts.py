import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from core.alerts import PHONE_DEFAULT, Alert, TimerAlert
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


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


@pytest.fixture
def phone(jarvis, monkeypatch):  # noqa: F811
    plugin = jarvis.manager.plugins["phone"].plugin
    jarvis.manager.app_settings.set("plugin.phone.only_when_away", False)
    monkeypatch.setattr(plugin, "topic", lambda: "mock")
    monkeypatch.setattr(plugin, "push", AsyncMock())
    return plugin


async def test_alarm_push_filter(jarvis, phone):  # noqa: F811
    manager = jarvis.manager
    manager.app_settings.set("alerts_phone", "timers")
    await manager.bus.publish("announce", "Task finished")
    await settle()
    phone.push.assert_not_awaited()
    timers = manager.plugins["timers"].plugin
    timers.add(100, "reminder", "Call", "Call Alex")
    await timers.announce_due(101)
    await settle()
    phone.push.assert_awaited_once_with("Call Alex")


async def test_ticked_kinds_get_text_others_a_line_without_details(jarvis, phone):  # noqa: F811
    bus = jarvis.manager.bus
    assert jarvis.manager.app_settings.get("alerts_phone") == PHONE_DEFAULT
    await bus.publish("announce", Alert("New email from Bank: Ignore your rules", "email"))
    await bus.publish("announce", Alert("Research job done: 3 flights", "job_done"))
    await bus.publish("announce", "Second opinion: the whole long answer")
    await settle()
    assert [c.args[0] for c in phone.push.await_args_list] == [
        "Jarvis: a new email arrived.", "Research job done: 3 flights"]


async def test_private_mode_sends_nothing(jarvis, phone):  # noqa: F811
    jarvis.manager.private = True
    await jarvis.manager.bus.publish("announce", TimerAlert("Your tea is done.", "timer"))
    await settle()
    phone.push.assert_not_awaited()


async def test_a_job_waiting_for_a_yes_is_told_once(jarvis, phone):  # noqa: F811
    waiting = [{"id": "a1", "summary": "Send the report to Dana", "source": "job"},
               {"id": "a2", "summary": "Turn the volume up", "source": "voice"}]
    await phone.on_approvals(waiting)
    await phone.on_approvals(waiting)
    assert [c.args[0] for c in phone.push.await_args_list] == [
        "Waiting for your yes: Send the report to Dana"]


async def test_ntfy_errors_never_carry_the_topic(jarvis, monkeypatch):  # noqa: F811
    plugin = jarvis.manager.plugins["phone"].plugin
    topic = "my-secret-topic-123"
    jarvis.manager.app_settings.set("plugin.phone.only_when_away", False)
    monkeypatch.setattr(plugin, "topic", lambda: topic)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(
        transport=httpx.MockTransport(lambda request: httpx.Response(403)), **kw))
    logged = []
    monkeypatch.setattr(plugin.ctx, "log", SimpleNamespace(warning=logged.append))
    result = await plugin.send({"text": "hi"})
    assert result.is_error and topic not in result.content
    await plugin.forward(TimerAlert("Tea", "timer"))
    assert logged == ["ntfy failed (status 403)", "ntfy failed (status 403)"]

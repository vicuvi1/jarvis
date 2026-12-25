"""Phase G tests: live phone telemetry bridge (Android/iPhone), Companion HTTP endpoints & tools,
Telegram /phone command, Friend personality mode, and proactive friend check-ins."""
import sqlite3
import time
from datetime import datetime
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from core.phone_state import (
    PhoneBridge,
    format_phone_notifications,
    format_phone_status,
)
from plugins.companion.server import make_app
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_telegram import keys, owner, sent, telegram  # noqa: F401

# ---------------------------------------------------------------------------
# G.1 — PhoneBridge unit tests
# ---------------------------------------------------------------------------

def test_phone_bridge_state_merge_validation_and_low_battery():
    db = sqlite3.connect(":memory:")
    bridge = PhoneBridge(db)

    # Initial update with clamping & validation
    saved = bridge.update_state(1, "My iPhone", {
        "battery": 120,  # clamped to 100
        "charging": True,
        "network": "5G",
        "wifi_ssid": "HomeWiFi",
        "place": "Chisinau",
        "lat": 47.0105,
        "lon": 28.8638,
        "dnd": False,
        "active_app": "Telegram",
    })
    assert saved["battery"] == 100
    assert saved["charging"] == 1
    assert saved["network"] == "5g"
    assert saved["place"] == "Chisinau"
    assert bridge.low_battery_alerts() == []  # charging + 100%

    # Partial update preserves untouched fields (place, wifi_ssid)
    bridge.update_state(1, "My iPhone", {"battery": 12, "charging": False})
    states = bridge.latest_states()
    assert len(states) == 1
    assert states[0]["battery"] == 12
    assert states[0]["charging"] is False
    assert states[0]["place"] == "Chisinau"
    assert states[0]["wifi_ssid"] == "HomeWiFi"

    # Low battery alert triggers when <= 15% and not charging
    alerts = bridge.low_battery_alerts(threshold=15)
    assert len(alerts) == 1 and alerts[0]["battery"] == 12

    text = format_phone_status(states)
    assert "My iPhone" in text and "12% battery (not charging)" in text and "Chisinau" in text

    # Notifications ring buffer + formatting
    added = bridge.add_notifications(1, [
        {"app": "WhatsApp", "title": "Ana", "body": "On my way!"},
        {"app": "Empty", "title": "", "body": ""},
    ])
    assert added == 1
    notifs = bridge.recent_notifications()
    assert len(notifs) == 1
    formatted = format_phone_notifications(notifs)
    assert "WhatsApp — Ana: On my way!" in formatted

    # clear_device removes telemetry and notifications
    bridge.clear_device(1)
    assert bridge.latest_states() == []
    assert bridge.recent_notifications() == []


# ---------------------------------------------------------------------------
# G.1b — Companion HTTP endpoints, tools, high-priority intent, and Telegram /phone
# ---------------------------------------------------------------------------

async def test_companion_phone_endpoints_tools_and_intent(jarvis, monkeypatch):  # noqa: F811
    comp = jarvis.manager.plugins["companion"].plugin
    comp.hosts = {"127.0.0.1"}
    monkeypatch.setattr(comp, "host_allowed", lambda host: True)

    code = comp.devices.new_code()
    token = comp.devices.pair(code, "1234", "Pixel 9")
    assert token
    headers = {"Authorization": f"Bearer {token}"}

    async with TestClient(TestServer(make_app(comp))) as client:
        # Unauthenticated request rejected
        resp_unauth = await client.post("/api/phone/state", json={"battery": 50})
        assert resp_unauth.status == 401

        # Authenticated telemetry POST (works for PWA, iOS Shortcuts, Android MacroDroid)
        resp = await client.post("/api/phone/state", headers=headers, json={
            "battery": 64,
            "charging": False,
            "wifi_ssid": "Office-5G",
            "place": "Office",
            "notifications": [
                {"app": "Calendar", "title": "Dentist", "body": "In 30 minutes"},
            ],
        })
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] and body["state"]["battery"] == 64

        # GET /api/phone/state returns live snapshot
        resp_get = await client.get("/api/phone/state", headers=headers)
        assert resp_get.status == 200
        phones = (await resp_get.json())["phones"]
        assert len(phones) == 1 and phones[0]["name"] == "Pixel 9" and phones[0]["battery"] == 64

        # POST /api/phone/notifications appends notification
        resp_n = await client.post("/api/phone/notifications", headers=headers, json={
            "app": "Telegram", "title": "Mom", "body": "Call me when free",
        })
        assert resp_n.status == 200
        assert (await resp_n.json())["added"] == 1

        # Private mode blocks telemetry POST
        jarvis.manager.private = True
        resp_priv = await client.post("/api/phone/state", headers=headers, json={"battery": 40})
        assert resp_priv.status == 403
        jarvis.manager.private = False

    # Tools return live phone status and untrusted notifications
    status_res = await jarvis.manager.run_tool("companion__phone_status", {})
    assert not status_res.is_error
    assert "Pixel 9" in status_res.content and "64% battery" in status_res.content and "Office" in status_res.content

    notif_res = await jarvis.manager.run_tool("companion__phone_notifications", {"limit": 5})
    assert not notif_res.is_error
    assert notif_res.untrusted is True
    assert "Telegram — Mom: Call me when free" in notif_res.content

    # High-priority intent answers "How's my phone battery?" from Companion (not pc_health!)
    reply = await jarvis.router.answer("How's my phone battery?")
    assert reply is not None and reply.plugin == "companion"
    assert "Pixel 9" in reply.text and "64% battery" in reply.text


async def test_telegram_phone_command(owner, jarvis, monkeypatch):  # noqa: F811
    comp = jarvis.manager.plugins["companion"].plugin
    comp.phone_bridge.update_state(9, "iPhone 16", {"battery": 81, "charging": True, "place": "Home"})

    await owner.answer("/phone")
    assert "iPhone 16" in sent(owner)[-1] and "81% battery (charging)" in sent(owner)[-1]
    assert owner.asked == []

    monkeypatch.setattr(owner.ctx, "is_private", lambda: True)
    await owner.answer("/phone")
    assert "Private chat is on" in sent(owner)[-1]


# ---------------------------------------------------------------------------
# G.2 — Friend personality mode
# ---------------------------------------------------------------------------

async def test_friend_personality_style_context(jarvis):  # noqa: F811
    await jarvis.manager.update_setting("personality", "style", "friend")
    await jarvis.manager.update_setting("personality", "call_me", "Victor")
    context = (await jarvis.manager.prompt_context())["personality"]
    assert "close friend" in context.lower()
    assert "Victor" in context


# ---------------------------------------------------------------------------
# G.3 — Proactive friend check-ins & low phone battery alert
# ---------------------------------------------------------------------------

async def test_watchers_phone_battery_alert_and_telegram_checkin(jarvis, monkeypatch):  # noqa: F811
    watchers = jarvis.manager.plugins["watchers"].plugin
    comp = jarvis.manager.plugins["companion"].plugin
    announced = []
    to_phone = []
    jarvis.manager.bus.subscribe("announce", lambda msg: announced.append(str(msg)))
    jarvis.manager.bus.subscribe("phone", lambda msg: to_phone.append(str(msg)))

    comp.phone_bridge.update_state(42, "My Phone", {"battery": 11, "charging": False})
    await jarvis.manager.update_setting("watchers", "checkin_to_telegram", True)
    noon = datetime(2026, 12, 25, 13, 0)

    # First check announces low battery on PC + Telegram
    await watchers.check_phone_battery(noon)
    assert any("11% battery" in msg for msg in announced)
    assert any("11% battery" in msg for msg in to_phone)

    # Second check within 2 hours does NOT spam
    before = len(announced)
    await watchers.check_phone_battery(noon)
    assert len(announced) == before

    # Quiet hours suppress alert
    watchers.phone_battery_warned.clear()
    late_night = datetime(2026, 12, 25, 23, 30)
    await watchers.check_phone_battery(late_night)
    assert len(announced) == before

    # Away-from-PC check-in reaches Telegram when checkin_to_telegram=True
    monkeypatch.setattr("jarvis_plugin_watchers.seconds_since_input", lambda: 600.0)
    monkeypatch.setattr("jarvis_plugin_watchers.env_var", lambda k: "sk-test")
    watchers.checkin.started(noon.timestamp() - 4 * 3600)
    assert watchers.check_in_due(noon) is True

    async def fake_look(now, drafts):
        return "Hey — Ana is still waiting on your reply about Friday."

    monkeypatch.setattr(watchers.checkin, "look", fake_look)
    await watchers.check_in(noon)
    assert any("Ana is still waiting" in msg for msg in to_phone)

    # When checkin_to_telegram=False and user is away, check_in_due is False
    await jarvis.manager.update_setting("watchers", "checkin_to_telegram", False)
    watchers.checkin.started(noon.timestamp() - 4 * 3600)
    assert watchers.check_in_due(noon) is False


async def test_watchers_ask_haiku_uses_friend_tone_when_selected(jarvis, monkeypatch):  # noqa: F811
    watchers = jarvis.manager.plugins["watchers"].plugin
    await jarvis.manager.update_setting("personality", "style", "friend")
    seen_system = []

    async def fake_complete(messages, *, system="", **kwargs):
        seen_system.append(system)
        return SimpleNamespace(text='{"say": "", "email": null}', stop_reason="end_turn")

    monkeypatch.setattr("jarvis_plugin_watchers.llm.complete", fake_complete)
    await watchers.ask_haiku("Base system.", "Check items")
    assert seen_system and "close friend" in seen_system[0].lower()
    # Keep time import used cleanly
    assert time.time() > 0

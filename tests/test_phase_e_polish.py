"""Regression tests for Phase E: Phone App 2.0 (Knowledge search + PIN-gated device actions),
real-time debounced knowledge sync, dynamic STT keyterms, and deterministic Intent priority."""
import asyncio

from aiohttp.test_utils import TestClient, TestServer

from core import nodes
from core.db import connect
from core.plugin import BasePlugin, Intent
from core.plugin_manager import PluginInfo, PluginManager
from core.settings import Settings
from plugins.companion.server import make_app
from tests.test_first_plugins import jarvis  # noqa: F401
from voice.engine import VoiceEngine


async def test_intent_priority_orders_matches_deterministically(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, data_dir=tmp_path / "d")

    async def generic(match):
        return "generic"

    async def specific(match):
        return "specific"

    # Plugin "alpha" comes first alphabetically, but "zeta" has higher priority.
    manager.plugins["alpha"] = PluginInfo(
        name="alpha", status="loaded", plugin=BasePlugin(None),
        intents=manager._checked_intents([Intent(patterns=[r"open .+"], handler=generic, priority=0)]),
    )
    manager.plugins["zeta"] = PluginInfo(
        name="zeta", status="loaded", plugin=BasePlugin(None),
        intents=manager._checked_intents([Intent(patterns=[r"open notes"], handler=specific, priority=10)]),
    )
    found = manager.match("open notes")
    assert found and found[0].name == "zeta"
    db.close()


async def test_dynamic_stt_words_merges_custom_words_people_and_projects(jarvis):  # noqa: F811
    jarvis.manager.app_settings.set("custom_words", "Chișinău, Obsidian")
    people_store = jarvis.manager.plugins["people"].store
    people_store.execute("INSERT INTO people (name, relation, email, last_heard, source) VALUES (?, ?, ?, ?, ?)",
                         ("Ana-Maria", "sister", "ana@example.com", 0.0, "said"))
    projects_store = jarvis.manager.plugins["projects"].store
    projects_store.execute("INSERT INTO projects (name) VALUES (?)", ("Moldova Trip",))

    engine = VoiceEngine.__new__(VoiceEngine)
    engine.manager = jarvis.manager
    words = engine._stt_words()
    assert words[:2] == ["Chișinău", "Obsidian"]
    assert "Ana-Maria" in words
    assert "Moldova Trip" in words


async def test_knowledge_debounced_live_sync_on_bus_events(jarvis, monkeypatch):  # noqa: F811
    plugin = jarvis.manager.plugins["knowledge"].plugin
    synced = []

    async def fake_sync():
        synced.append(True)

    monkeypatch.setattr("jarvis_plugin_knowledge.DEBOUNCE_SYNC_SECS", 0.02)
    monkeypatch.setattr(plugin, "sync_now", fake_sync)

    await jarvis.manager.bus.publish("reply", {"text": "Remembered."})
    await jarvis.manager.bus.publish("knowledge_dirty", {})
    await asyncio.sleep(0.08)
    assert len(synced) == 1, "multiple rapid dirty events should coalesce into one incremental sync"


async def test_phone_api_knowledge_search_and_pin_gated_node_controls(jarvis, monkeypatch):  # noqa: F811
    companion = jarvis.manager.plugins["companion"].plugin
    monkeypatch.setattr(companion, "host_allowed", lambda host: True)
    jarvis.manager.plugins["memory"].plugin.remember("My gym locker code is stored in KeePass.")
    await jarvis.manager.plugins["knowledge"].plugin.sync_now()

    code = companion.devices.new_code()
    token = companion.devices.pair(code, "1234", "Victor Phone")
    assert token

    sent_wol = []
    monkeypatch.setattr(nodes, "send_wake_on_lan", lambda mac, *a: (sent_wol.append(mac), mac)[1])

    async def fake_send(payload):
        if payload.get("type") == "invoke":
            companion.node_hub.handle_message("dev-99", {
                "type": "result", "id": payload["id"], "ok": True, "result": "Locked workstation.",
            })

    companion.node_hub.register(
        "dev-99", "Office PC", "desktop", ["info", "lock"], fake_send, mac="aa:bb:cc:dd:ee:ff",
    )

    app = make_app(companion)
    async with TestServer(app) as server, TestClient(server) as client:
        headers = {"Authorization": f"Bearer {token}"}

        k_resp = await client.get("/api/knowledge?q=KeePass", headers=headers)
        assert k_resp.status == 200
        k_data = await k_resp.json()
        assert any("KeePass" in item["snippet"] or "KeePass" in item["title"] for item in k_data["items"])

        # PIN is required before running actions on another device or waking it.
        need_pin = await client.post("/api/nodes/dev-99/run", json={"action": "lock"}, headers=headers)
        assert need_pin.status == 403 and (await need_pin.json()).get("need_pin") is True

        ran = await client.post("/api/nodes/dev-99/run", json={"action": "lock", "pin": "1234"}, headers=headers)
        assert ran.status == 200 and "Locked" in (await ran.json())["said"]

        woke = await client.post("/api/nodes/dev-99/wake", json={}, headers=headers)
        assert woke.status == 200 and sent_wol == ["AA:BB:CC:DD:EE:FF"]

        jarvis.manager.private = True
        try:
            blocked = await client.get("/api/knowledge?q=KeePass", headers=headers)
            assert blocked.status == 403
        finally:
            jarvis.manager.private = False

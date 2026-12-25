"""Regression tests for Phase D: Real Phone Neural TTS, Multi-Device WebSocket Mesh,
Wake-on-LAN, and Headless Always-On JarvisHub with concurrent sessions."""
import asyncio
import json
import sqlite3
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer

from core import nodes
from core.hub import JarvisHub
from core.nodes import NodeHub, normalize_mac, send_wake_on_lan
from plugins.companion.server import make_app
from tests.test_first_plugins import jarvis  # noqa: F401
from voice import phone_tts


async def test_phone_tts_picks_english_and_romanian_voices_and_synthesizes(monkeypatch):
    settings = {
        "language": "en",
        "both_languages": True,
        "edge_voice": "en-GB-RyanNeural",
        "edge_voice_ro": "ro-RO-EmilNeural",
        "tts_engine": "auto",
    }
    assert phone_tts.pick_edge_voice("Good morning, how are you?", settings) == "en-GB-RyanNeural"
    assert phone_tts.pick_edge_voice("Bună dimineața, cât e ceasul?", settings) == "ro-RO-EmilNeural"

    seen = []

    async def fake_edge(text, voice):
        seen.append((text, voice))
        return b"ID3-fake-mp3"

    monkeypatch.setattr(phone_tts, "_edge_mp3", fake_edge)
    audio = await phone_tts.speak_mp3("Hello there.\n---\nExtra written table", settings)
    assert audio == b"ID3-fake-mp3"
    assert seen == [("Hello there.", "en-GB-RyanNeural")]


async def test_node_hub_registry_persistence_fuzzy_find_and_wol(tmp_path, monkeypatch):
    db = sqlite3.connect(tmp_path / "nodes.db")
    hub = NodeHub(db)
    sent = []

    async def send_fn(payload):
        sent.append(payload)
        if payload.get("type") == "invoke":
            hub.handle_message("dev-1", {
                "type": "result",
                "id": payload["id"],
                "ok": True,
                "result": "Found report.pdf",
            })

    hub.register(
        "dev-1", "Work Laptop", "laptop", ["info", "find_file", "lock"], send_fn,
        platform="Windows 11", mac="aa-bb-cc-dd-ee-ff",
    )
    found = hub.find("my laptop", capability="find_file", online_only=True)
    assert found and found.node_id == "dev-1" and found.mac == "AA:BB:CC:DD:EE:FF"

    outcome = await hub.invoke("dev-1", "find_file", {"query": "report"})
    assert outcome["ok"] is True and "report.pdf" in outcome["result"]
    assert sent[0]["action"] == "find_file"

    hub.unregister("dev-1")
    reloaded = NodeHub(db)
    offline = reloaded.find("Work Laptop")
    assert offline and not offline.online and offline.mac == "AA:BB:CC:DD:EE:FF"
    db.close()

    packets = []

    class FakeSock:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def setsockopt(self, *args):
            pass

        def sendto(self, data, addr):
            packets.append((data, addr))

    monkeypatch.setattr(nodes.socket, "socket", lambda *args: FakeSock())
    mac = send_wake_on_lan("aa:bb:cc:dd:ee:ff", "192.168.1.255")
    assert mac == normalize_mac("aabbccddeeff")
    assert len(packets[0][0]) == 102
    assert packets[0][0] == b"\xff" * 6 + bytes.fromhex("AABBCCDDEEFF") * 16
    assert packets[0][1] == ("192.168.1.255", 9)


async def test_companion_server_speak_and_websocket_node_mesh_end_to_end(jarvis, monkeypatch):  # noqa: F811
    companion = jarvis.manager.plugins["companion"].plugin
    devices_plugin = jarvis.manager.plugins["devices"].plugin
    monkeypatch.setattr(companion, "host_allowed", lambda host: True)

    async def fake_speak(text, settings):
        return b"ID3-real-voice"

    monkeypatch.setattr("jarvis_plugin_companion.speak_mp3", fake_speak)

    code = companion.devices.new_code()
    token = companion.devices.pair(code, "1234", "Studio Laptop")
    assert token

    app = make_app(companion)
    async with TestServer(app) as server, TestClient(server) as client:
        headers = {"Authorization": f"Bearer {token}"}

        speak_resp = await client.post("/api/speak", json={"text": "Hello from Jarvis"}, headers=headers)
        assert speak_resp.status == 200
        assert speak_resp.content_type == "audio/mpeg"
        assert await speak_resp.read() == b"ID3-real-voice"

        async with client.ws_connect("/api/node/ws", headers=headers) as ws:
            await ws.send_json({
                "type": "hello",
                "name": "Studio Laptop",
                "kind": "laptop",
                "capabilities": ["info", "find_file"],
                "platform": "Linux",
                "mac": "11:22:33:44:55:66",
            })
            welcome = await ws.receive_json()
            assert welcome["type"] == "welcome"

            nodes_resp = await client.get("/api/nodes", headers=headers)
            nodes_data = await nodes_resp.json()
            assert any(n["name"] == "Studio Laptop" and n["online"] for n in nodes_data["nodes"])

            listed = await devices_plugin.list_devices({})
            assert "Studio Laptop" in listed.content and "online" in listed.content

            async def responder():
                msg = await ws.receive_json()
                assert msg["type"] == "invoke" and msg["action"] == "info"
                await ws.send_json({"type": "result", "id": msg["id"], "ok": True, "result": "Studio Laptop Linux"})

            task = asyncio.create_task(responder())
            run_res = await devices_plugin.run_on_device({"device": "Studio Laptop", "action": "info", "args": {}})
            await task
            assert not run_res.is_error and run_res.untrusted is True
            assert "Studio Laptop Linux" in run_res.content

        await asyncio.sleep(0.05)
        after_resp = await client.get("/api/nodes", headers=headers)
        after_data = await after_resp.json()
        assert all(not n["online"] for n in after_data["nodes"])


async def test_headless_jarvis_hub_concurrent_sessions_and_confirm_gate(tmp_path, monkeypatch):
    active = 0
    max_active = 0
    seen_calls = []

    async def fake_complete(messages, **kwargs):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.06)
        active -= 1
        last = messages[-1]["content"]
        seen_calls.append(last)
        if isinstance(last, str) and "wake my pc" in last.lower():
            return SimpleNamespace(
                content=[SimpleNamespace(type="tool_use", id="t1", name="devices__wake",
                                         input={"device": "AA:BB:CC:DD:EE:FF"})],
                tool_calls=[SimpleNamespace(type="tool_use", id="t1", name="devices__wake",
                                            input={"device": "AA:BB:CC:DD:EE:FF"})],
                text="",
                model="claude-haiku-5-5",
            )
        if isinstance(last, list):
            payload = json.loads(last[0]["content"])
            assert payload["status"] == "waiting_for_approval"
            return SimpleNamespace(
                content=[SimpleNamespace(type="text", text="I asked for your confirmation first.")],
                tool_calls=[],
                text="I asked for your confirmation first.",
                model="claude-haiku-5-5",
            )
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=f"Echo: {last.splitlines()[0]}")],
            tool_calls=[],
            text=f"Echo: {last.splitlines()[0]}",
            model="claude-haiku-5-5",
        )

    monkeypatch.setattr("core.hub.llm.complete", fake_complete)

    hub = JarvisHub(db_path=tmp_path / "jarvis.db", data_dir=tmp_path / "plugins")
    await hub.start()
    try:
        instant = await hub.ask("What time is it?", channel="phone", session_id="p1")
        assert instant.startswith("It's")
        assert seen_calls == []

        r1, r2 = await asyncio.gather(
            hub.ask("Hello from phone", channel="phone", session_id="p1"),
            hub.ask("Hello from telegram", channel="telegram", session_id="t1"),
        )
        assert "Hello from phone" in r1 and "Hello from telegram" in r2
        assert max_active == 2, "different devices must run concurrently without blocking each other"
        assert hub.sessions.active_keys() == ["phone:p1", "telegram:t1"]

        confirm_reply = await hub.ask("Please wake my pc", channel="phone", session_id="p1")
        assert "confirmation" in confirm_reply.lower()
        assert hub.manager.approvals.open_list(), "confirm tool must be parked in approvals, never auto-executed"

        replies = []
        hub.manager.bus.subscribe("reply", lambda ev: replies.append(ev))
        await hub.manager.bus.publish("ask", {"text": "What time is it?", "request_id": "req-9", "channel": "phone"})
        for _ in range(30):
            if replies:
                break
            await asyncio.sleep(0.02)
        assert replies and replies[0]["request_id"] == "req-9" and replies[0]["text"].startswith("It's")
    finally:
        await hub.stop()

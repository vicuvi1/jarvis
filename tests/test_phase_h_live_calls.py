"""Phase H tests: bi-directional WebSocket voice call (/api/call/ticket + /api/call/ws),
Telegram /call one-tap launcher, and owner-locked inbound Telnyx phone calling."""
import asyncio

from aiohttp.test_utils import TestClient, TestServer

from plugins.calls.plugin import make_inbound_app, normalize_phone
from plugins.companion.server import make_app
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_telegram import keys, owner, sent, telegram  # noqa: F401

# ---------------------------------------------------------------------------
# H.1 — Full-duplex WebSocket streaming voice call (/api/call/ticket + /api/call/ws)
# ---------------------------------------------------------------------------

async def test_companion_websocket_voice_call_and_barge_in(jarvis, monkeypatch):  # noqa: F811
    comp = jarvis.manager.plugins["companion"].plugin
    comp.hosts = {"127.0.0.1"}
    monkeypatch.setattr(comp, "host_allowed", lambda host: True)

    code = comp.devices.new_code()
    token = comp.devices.pair(code, "1234", "iPhone")
    assert token
    headers = {"Authorization": f"Bearer {token}"}

    async def fake_hear(audio):
        return "What's on my calendar?"

    async def fake_speak(text):
        return b"ID3-mp3-stream-bytes"

    async def fake_ask_handler(event):
        if "slow" in event["text"].lower():
            await asyncio.sleep(5)
        await jarvis.manager.bus.publish("reply", {
            "request_id": event["request_id"],
            "channel": "phone",
            "text": "You have a dentist appointment at 10.",
        })

    monkeypatch.setattr(comp, "hear", fake_hear)
    monkeypatch.setattr(comp, "speak", fake_speak)
    unsub = jarvis.manager.bus.subscribe("ask", fake_ask_handler, background=True)
    try:
        async with TestClient(TestServer(make_app(comp))) as client:
            # Unauthenticated ticket & ws rejected
            assert (await client.post("/api/call/ticket")).status == 401
            resp_bad_ws = await client.get("/api/call/ws?ticket=bogus")
            assert resp_bad_ws.status == 401

            # Issue single-use ticket
            t_resp = await client.post("/api/call/ticket", headers=headers)
            assert t_resp.status == 200
            ticket = (await t_resp.json())["ticket"]
            assert len(ticket) >= 20

            # Connect streaming WebSocket with ticket
            async with client.ws_connect(f"/api/call/ws?ticket={ticket}") as ws:
                first = await ws.receive_json()
                assert first == {"type": "status", "state": "listening"}

                # Ping/pong works
                await ws.send_json({"type": "ping"})
                assert await ws.receive_json() == {"type": "pong"}

                # Binary audio utterance -> transcript -> asked -> reply_text -> speaking -> MP3 bytes -> audio_end
                await ws.send_bytes(b"fake-webm-audio")
                seen_types = []
                got_audio = b""
                for _ in range(8):
                    msg = await ws.receive(timeout=5)
                    if msg.type.name == "BINARY":
                        got_audio = msg.data
                        seen_types.append("binary")
                    else:
                        data = msg.json()
                        seen_types.append((data.get("type"), data.get("state") or data.get("text")))
                        if data.get("type") == "status" and data.get("state") == "listening":
                            break
                assert seen_types[-1] == ("status", "listening")
                assert ("transcript", "What's on my calendar?") in seen_types
                assert ("reply_text", "You have a dentist appointment at 10.") in seen_types
                assert got_audio == b"ID3-mp3-stream-bytes"

                # Barge-in interrupt cancels a slow in-flight turn immediately
                await ws.send_json({"type": "text", "text": "slow question please"})
                thinking = await ws.receive_json(timeout=5)
                assert thinking == {"type": "status", "state": "thinking"}
                assert (await ws.receive_json(timeout=5))["type"] == "asked"
                await ws.send_json({"type": "interrupt"})
                interrupted = await ws.receive_json(timeout=5)
                assert interrupted == {"type": "status", "state": "listening"}

            # Reusing the same single-use ticket is rejected
            assert (await client.get(f"/api/call/ws?ticket={ticket}")).status == 401

            # Private mode blocks ticket issuance
            jarvis.manager.private = True
            assert (await client.post("/api/call/ticket", headers=headers)).status == 403
            jarvis.manager.private = False
    finally:
        unsub()


# ---------------------------------------------------------------------------
# H.2 — Telegram /call one-tap launcher
# ---------------------------------------------------------------------------

async def test_telegram_call_command_inline_button_and_fallback(owner, jarvis, monkeypatch):  # noqa: F811
    comp = jarvis.manager.plugins["companion"].plugin

    # Companion not running -> helpful fallback mentioning voice notes
    comp.runner = None
    comp.url = ""
    await owner.answer("/call")
    assert "voice notes" in sent(owner)[-1].lower()
    assert owner.asked == []

    # Companion live -> sends inline keyboard button pointing to ?tab=chat&call=1
    comp.runner = object()
    comp.url = "https://mypc.tail123.ts.net:8443"
    await owner.answer("/call")
    method, body = owner.calls[-1]
    assert method == "sendMessage"
    button = body["reply_markup"]["inline_keyboard"][0][0]
    assert "Call Jarvis" in button["text"]
    assert button["url"] == "https://mypc.tail123.ts.net:8443/?tab=chat&call=1"

    # Private mode blocks /call
    monkeypatch.setattr(owner.ctx, "is_private", lambda: True)
    await owner.answer("/call")
    assert "Private chat is on" in sent(owner)[-1]
    comp.runner = None


# ---------------------------------------------------------------------------
# H.3 — Owner-locked inbound Telnyx phone calling
# ---------------------------------------------------------------------------

def test_normalize_phone():
    assert normalize_phone("+40 721-123-456") == "+40721123456"
    assert normalize_phone("00373 (69) 123 456") == "+37369123456"
    assert normalize_phone("37369123456") == "+37369123456"
    assert normalize_phone("112") == ""
    assert normalize_phone("not-a-phone") == ""


async def test_inbound_calls_strictly_locked_to_owner_mobile(jarvis, monkeypatch):  # noqa: F811
    calls = jarvis.manager.plugins["calls"].plugin
    await jarvis.manager.update_setting("calls", "provider", "telnyx")
    await jarvis.manager.update_setting("calls", "your_name", "Victor")
    await jarvis.manager.update_setting("calls", "your_mobile", "+373 69 123 456")
    await jarvis.manager.update_setting("calls", "funnel_host", "mypc.tail123.ts.net")
    await jarvis.manager.update_setting("calls", "allow_inbound_from_owner", True)
    monkeypatch.setattr(calls, "key", lambda: "KEY-test")
    monkeypatch.setattr(
        calls.ctx.settings,
        "get",
        lambda k, orig=calls.ctx.settings.get: (
            "whsec_999" if k == "inbound_webhook_secret" else orig(k)
        ),
    )

    events = []

    async def fake_answer(key, call_id, stream_url=""):
        events.append(("answer", call_id, stream_url))

    async def fake_reject(key, call_id, cause="CALL_REJECTED"):
        events.append(("reject", call_id, cause))

    async def fake_speak(key, call_id, text, language="en-US"):
        events.append(("speak", call_id, text, language))

    monkeypatch.setattr("plugins.calls.telnyx.answer", fake_answer)
    monkeypatch.setattr("plugins.calls.telnyx.reject", fake_reject)
    monkeypatch.setattr("plugins.calls.telnyx.speak", fake_speak)

    def webhook_payload(event_type, caller, ccid="v3:ccid-1"):
        return {"data": {"event_type": event_type, "payload": {
            "call_control_id": ccid, "from": caller, "to": "+40310000000",
        }}}

    async with TestClient(TestServer(make_inbound_app(calls))) as client:
        # Wrong secret -> 403
        r_bad = await client.post(
            "/telnyx/inbound?token=wrong",
            json=webhook_payload("call.initiated", "+37369123456"),
        )
        assert r_bad.status == 403

        # Stranger caller -> rejected immediately
        r_stranger = await client.post(
            "/telnyx/inbound?token=whsec_999",
            json=webhook_payload("call.initiated", "+37369999999", "v3:stranger"),
        )
        assert r_stranger.status == 200
        assert (await r_stranger.json())["action"] == "rejected"
        assert events[-1] == ("reject", "v3:stranger", "CALL_REJECTED")

        # Private mode rejects even owner
        jarvis.manager.private = True
        r_priv = await client.post(
            "/telnyx/inbound?token=whsec_999",
            json=webhook_payload("call.initiated", "+37369123456", "v3:priv"),
        )
        assert (await r_priv.json())["action"] == "rejected"
        jarvis.manager.private = False

        # Exact owner mobile -> answered with Funnel stream_url + warm greeting
        r_ok = await client.post(
            "/telnyx/inbound?token=whsec_999",
            json=webhook_payload("call.initiated", "00373-69-123-456", "v3:owner-1"),
        )
        assert r_ok.status == 200
        body = await r_ok.json()
        assert body["action"] == "answered" and body["call_id"]
        assert any(e[0] == "answer" and e[1] == "v3:owner-1" and "wss://mypc.tail123.ts.net:8443/telnyx/" in e[2] for e in events)
        assert any(e[0] == "speak" and "Victor" in e[2] for e in events)

        # Hangup closes the DB record cleanly
        r_end = await client.post(
            "/telnyx/inbound?token=whsec_999",
            json=webhook_payload("call.hangup", "+37369123456", "v3:owner-1"),
        )
        assert (await r_end.json())["action"] == "ended"
        row = calls.ctx.store.execute(
            "SELECT status FROM calls WHERE provider_call_id = ?", ("v3:owner-1",)
        ).fetchone()
        assert row == ("done",)

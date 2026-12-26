"""Calling Jarvis from your own mobile (plugins/calls/inbound.py), with a pretend Telnyx that
signs its webhooks with its own key and sends the call's sound over the WebSocket."""
import asyncio
import base64
import json
import socket
import time

import numpy as np
import pytest
from aiohttp import ClientConnectionError, ClientSession, WSMsgType
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from plugins.calls import inbound
from plugins.calls.inbound import (
    FRAME,
    Listener,
    from_ulaw,
    normalize_phone,
    public_key,
    signed,
    to_ulaw,
)
from tests.test_calls import calls, planned, pretend_line  # noqa: F401
from tests.test_companion import waiting
from tests.test_first_plugins import jarvis  # noqa: F401

MOBILE = "+40 721 123 456"
PIN = "4821"
TELNYX_KEY = Ed25519PrivateKey.generate()


def public_of(key: Ed25519PrivateKey) -> str:
    return base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


def voice(secs: float) -> bytes:
    """Somebody speaking, as the phone network's sound."""
    times = np.arange(int(secs * 8000)) / 8000
    return to_ulaw((8000 * np.sin(2 * np.pi * 300 * times)).astype(np.int16))


def quiet(secs: float) -> bytes:
    return to_ulaw(np.zeros(int(secs * 8000), np.int16))


class Telnyx:
    """What our code told Telnyx, and Telnyx's side of one call."""

    def __init__(self, plugin, client, monkeypatch):
        self.plugin, self.client = plugin, client
        self.did = []
        self.stream_url = ""
        for name in ("answer", "reject", "hangup", "speak"):
            monkeypatch.setattr(f"plugins.calls.telnyx.{name}", self.note(name))

    def note(self, name):
        async def call(key, control_id, *more):
            self.did.append((name, control_id, *more))
            if name == "answer":
                self.stream_url = more[0]

        return call

    def names(self) -> list[str]:
        return [one[0] for one in self.did]

    async def tells(self, event: str, control_id: str = "cc-1", key=TELNYX_KEY, stamp: float | None = None,
                    signature: bool = True, **payload) -> tuple[int, dict]:
        body = json.dumps({"data": {"event_type": event, "payload": {"call_control_id": control_id, **payload}}}).encode()
        stamp = str(int(time.time() if stamp is None else stamp))
        headers = {"telnyx-timestamp": stamp, "Content-Type": "application/json"}
        if signature:
            headers["telnyx-signature-ed25519"] = base64.b64encode(key.sign(stamp.encode() + b"|" + body)).decode()
        response = await self.client.post("/telnyx/inbound", data=body, headers=headers)
        return response.status, (await response.json() if response.status == 200 else {})

    async def rings(self, caller: str = MOBILE, control_id: str = "cc-1") -> str:
        status, answer = await self.tells("call.initiated", control_id, direction="incoming", to="+40311234567",
                                          **{"from": caller})
        assert status == 200
        return answer["action"]

    def media_path(self) -> str:
        assert self.stream_url.startswith("wss://pc.tail1.ts.net/telnyx/media?token=")
        return self.stream_url.removeprefix("wss://pc.tail1.ts.net")

    async def connects(self, control_id: str = "cc-1"):
        ws = await self.client.ws_connect(self.media_path())
        await ws.send_json({"event": "connected", "version": "1.0.0"})
        await ws.send_json({"event": "start", "start": {"call_control_id": control_id,
                                                       "media_format": {"encoding": "PCMU", "sample_rate": 8000}}})
        return ws

    async def calls_in(self):
        """Your mobile calls, Jarvis answers and the call's sound is connected."""
        assert await self.rings() == "answered"
        ws = await self.connects()
        await said(self.plugin, "Hi. Type your PIN.")
        return ws


async def keys(ws, digits: str):
    for digit in digits:
        await ws.send_json({"event": "dtmf", "dtmf": {"digit": digit}})


async def sound(ws, data: bytes):
    for start in range(0, len(data), FRAME):
        piece = base64.b64encode(data[start:start + FRAME]).decode()
        await ws.send_json({"event": "media", "media": {"track": "inbound", "payload": piece}})


async def soon(check, secs: float = 5.0):
    """Waits until check() is true."""
    until = time.monotonic() + secs
    while not check():
        assert time.monotonic() < until, "it never happened"
        await asyncio.sleep(0.02)


async def said(plugin, sentence: str):
    """Jarvis said it, and (a short one) is through with it."""
    await soon(lambda: sentence in plugin.spoken)
    await asyncio.sleep(min(plugin.voice_secs, 0.1) + 0.05)


async def events_of(ws, secs: float = 0.3) -> list[str]:
    """The kinds of message Telnyx got on the sound socket until it stays quiet."""
    seen = []
    while True:
        try:
            message = await ws.receive(timeout=secs)
        except TimeoutError:
            return seen
        if message.type != WSMsgType.TEXT:
            return [*seen, "closed"]
        seen.append(json.loads(message.data)["event"])


@pytest.fixture
async def line(calls, jarvis, monkeypatch):  # noqa: F811
    """The calls plugin set up for calls to Jarvis, its server, and a pretend Telnyx."""
    calls.saved |= {"allow_inbound_from_owner": True, "your_mobile": MOBILE, "inbound_pin": PIN,
                    "telnyx_public_key": public_of(TELNYX_KEY), "from_number": "+40311234567"}
    calls.spoken, calls.heard, calls.questions = [], ["What's on today?"], []
    calls.voice_secs = 0.1

    async def hear(samples):
        return calls.heard.pop(0) if calls.heard else ""

    async def speak(text):
        calls.spoken.append(text)
        return quiet(calls.voice_secs)

    async def on_ask(question):
        calls.questions.append(question)

    monkeypatch.setattr(calls.inbound, "hear", hear)
    monkeypatch.setattr(calls.inbound, "speak", speak)
    jarvis.manager.bus.subscribe("ask", on_ask)
    calls.approved = []

    async def on_approval(answer):
        calls.approved.append(answer)

    jarvis.manager.bus.subscribe("answer_approval", on_approval)
    async with TestClient(TestServer(calls.inbound.make_app())) as client:
        calls.telnyx = Telnyx(calls, client, monkeypatch)
        yield calls
        await calls.inbound.stop()


async def answers(line, text: str):
    await line.manager.bus.publish("reply", {"text": text, "channel": "phone",
                                             "request_id": line.questions[-1]["request_id"]})


def test_the_phone_networks_sound_and_back():
    samples = (np.sin(np.arange(800) / 5) * 20000).astype(np.int16)
    back = from_ulaw(to_ulaw(samples))
    assert np.max(np.abs(back.astype(int) - samples)) < 1000
    assert to_ulaw(np.zeros(2, np.int16)) == b"\xff\xff" and list(from_ulaw(b"\xff\x7f\x00\x80")) == [0, 0, -32124, 32124]
    assert normalize_phone("+40 721-123-456") == "+40721123456" and normalize_phone("00373 (69) 123 456") == "+37369123456"
    assert normalize_phone("112") == "" and normalize_phone("not-a-phone") == ""


def test_a_sentence_ends_after_a_pause_and_noise_is_not_one():
    listener = Listener()
    assert listener.feed(from_ulaw(quiet(0.5))) is None
    assert listener.feed(from_ulaw(voice(0.04))) is None, "a click"
    assert listener.feed(from_ulaw(quiet(1.0))) is None
    assert listener.feed(from_ulaw(voice(0.6))) is None and listener.talking
    sentence = listener.feed(from_ulaw(quiet(1.0)))
    assert sentence is not None and 1.0 < len(sentence) / 8000 < 2.0
    assert not listener.talking


def test_only_what_telnyx_signed_a_moment_ago_counts():
    key, body, now = public_key(public_of(TELNYX_KEY)), b'{"data": 1}', 1_800_000_000

    def headers(stamp, signer=TELNYX_KEY, signed_body=body):
        return {"telnyx-timestamp": str(stamp),
                "telnyx-signature-ed25519": base64.b64encode(signer.sign(f"{stamp}|".encode() + signed_body)).decode()}

    assert signed(key, headers(now), body, now)
    assert not signed(key, headers(now, Ed25519PrivateKey.generate()), body, now), "another key"
    assert not signed(key, headers(now, signed_body=b'{"data": 2}'), body, now), "another body"
    assert not signed(key, headers(now - 301), body, now), "an old one, sent again"
    assert not signed(key, headers(now + 301), body, now)
    assert not signed(key, {}, body, now) and not signed(key, {"telnyx-timestamp": "x"}, body, now)
    assert not signed(None, headers(now), body, now)
    assert public_key("") is None and public_key("not a key") is None and public_key(base64.b64encode(b"short").decode()) is None


async def test_a_forged_unsigned_or_replayed_webhook_is_refused(line):
    ring = {"direction": "incoming", "from": MOBILE}
    assert (await line.telnyx.tells("call.initiated", key=Ed25519PrivateKey.generate(), **ring))[0] == 403
    assert (await line.telnyx.tells("call.initiated", signature=False, **ring))[0] == 403
    assert (await line.telnyx.tells("call.initiated", stamp=time.time() - 600, **ring))[0] == 403
    assert line.telnyx.did == [] and line.inbound.call is None
    response = await line.telnyx.client.post("/telnyx/inbound", data=b"x" * 70_000)
    assert response.status == 413


async def test_junk_from_anybody_never_keeps_telnyx_out(line, monkeypatch):
    monkeypatch.setattr(inbound, "UNSIGNED_A_MINUTE", 3)
    junk = [(await line.telnyx.tells("call.initiated", signature=False, direction="incoming"))[0] for _ in range(6)]
    assert junk == [403, 403, 403, 429, 429, 429]
    assert await line.telnyx.rings() == "answered", "what Telnyx signed is never counted"
    assert [(await line.telnyx.tells("call.answered"))[0] for _ in range(8)] == [200] * 8


async def test_a_webhook_telnyx_sends_twice_never_refuses_the_call_that_is_on(line, monkeypatch):
    picked_up = asyncio.Event()

    async def slow_answer(key, control_id, stream_url):
        line.telnyx.did.append(("answer", control_id))
        line.telnyx.stream_url = stream_url
        await picked_up.wait()

    monkeypatch.setattr("plugins.calls.telnyx.answer", slow_answer)
    first = asyncio.create_task(line.telnyx.rings())
    await soon(lambda: line.telnyx.did)
    assert await line.telnyx.rings() == "ignored", "again, while Jarvis is still picking up"
    picked_up.set()
    assert await first == "answered"
    ws = await line.telnyx.connects()
    await keys(ws, PIN)
    await said(line, "I'm listening.")
    assert await line.telnyx.rings() == "ignored", "again, during the talk"
    assert line.inbound.call is not None and line.telnyx.names() == ["answer"]
    await ws.close()
    await soon(lambda: line.inbound.call is None)
    assert await line.telnyx.rings() == "ignored", "and after it is over"
    assert "reject" not in line.telnyx.names()


async def test_another_caller_is_refused_at_once(line):
    assert await line.telnyx.rings("+40 722 000 111") == "rejected"
    assert await line.telnyx.rings("") == "rejected"
    assert line.telnyx.did == [("reject", "cc-1", "CALL_REJECTED")] * 2
    assert line.inbound.call is None


async def test_a_call_jarvis_makes_itself_is_left_alone(line):
    status, answer = await line.telnyx.tells("call.initiated", "cc-out", direction="outgoing", **{"from": "+40311234567"})
    assert (status, answer) == (200, {"action": "ignored"})
    assert (await line.telnyx.tells("call.hangup", "cc-out"))[1] == {"action": "ignored"}
    assert line.telnyx.did == []


async def test_the_pin_then_a_question_and_its_answer(line):
    ws = await line.telnyx.calls_in()
    assert "enable" not in line.telnyx.stream_url
    await sound(ws, voice(0.6) + quiet(1.0))
    await asyncio.sleep(0.2)
    assert line.questions == [], "nothing is asked before the PIN"
    for digit in PIN:  # Telnyx tells each key twice: in the sound socket and as a webhook
        await keys(ws, digit)
        await line.telnyx.tells("call.dtmf.received", digit=digit)
    await said(line, "I'm listening.")
    assert line.inbound.call.wrong == 0
    await sound(ws, voice(0.6) + quiet(1.0))
    await soon(lambda: line.questions)
    assert line.questions[0]["text"] == "What's on today?" and line.questions[0]["channel"] == "phone"
    await answers(line, "The dentist at ten.\n---\n| a table |")
    await said(line, "The dentist at ten.")
    assert set(await events_of(ws)) == {"media"}
    line.heard.append("yes")
    await sound(ws, voice(0.6) + quiet(1.0))
    await soon(lambda: len(line.questions) == 2)
    assert line.questions[1]["text"] == "yes" and line.questions[1]["channel"] == "phone"
    assert line.approved == [], "a yes on the phone is only a question for Jarvis"
    assert (await line.telnyx.tells("call.hangup"))[1] == {"action": "noted"}
    await soon(lambda: line.inbound.call is None)
    row = line.ctx.store.execute("SELECT status, how_ended, plan FROM calls WHERE provider_call_id='cc-1'").fetchone()
    assert row[:2] == ("done", "You hung up") and "721" not in row[2]
    assert line.ctx.store.execute("SELECT COUNT(*) FROM call_turns").fetchone()[0] == 0, "what was said isn't kept here"


async def test_three_wrong_pins_hang_up_and_five_in_a_day_close_the_line(line, jarvis):  # noqa: F811
    ws = await line.telnyx.calls_in()
    await keys(ws, "0000" + "1111")
    await said(line, "Wrong PIN. Try again.")
    await keys(ws, "2222")
    await said(line, "Wrong PIN. Goodbye.")
    await soon(lambda: line.inbound.call is None)
    assert "closed" in await events_of(ws)
    assert ("hangup", "cc-1") in line.telnyx.did and line.questions == []
    assert any("wrong PIN 3 times" in one for one in jarvis.announced)
    assert await line.telnyx.rings(control_id="cc-2") == "answered"
    ws = await line.telnyx.connects("cc-2")
    await keys(ws, "3333" + "4444" + PIN)
    await soon(lambda: line.inbound.call is None)
    assert "I'm listening." not in line.spoken, "the fifth wrong one ended it; the right one after it came too late"
    assert await line.telnyx.rings(control_id="cc-3") == "rejected"
    line.ctx.store.execute("UPDATE inbound_wrong SET day='2020-01-01'")
    assert await line.telnyx.rings(control_id="cc-4") == "answered"


async def test_the_sound_socket_opens_once_with_the_calls_own_token(line):
    assert (await line.telnyx.client.get("/telnyx/media?token=guess")).status == 403
    assert (await line.telnyx.client.get("/telnyx/media")).status == 403
    ws = await line.telnyx.calls_in()
    assert (await line.telnyx.client.get(line.telnyx.media_path())).status == 403, "the token worked once"
    await ws.close()
    await soon(lambda: line.inbound.call is None)
    assert (await line.telnyx.client.get(line.telnyx.media_path())).status == 403


async def test_sound_that_names_another_call_is_dropped(line):
    assert await line.telnyx.rings() == "answered"
    ws = await line.telnyx.connects("cc-other")
    await keys(ws, PIN)
    assert "closed" in await events_of(ws, 2)
    await soon(lambda: ("hangup", "cc-1") in line.telnyx.did)
    assert line.spoken == [] and line.inbound.call is None


async def test_talking_over_the_answer_stops_it_and_is_heard(line):
    ws = await line.telnyx.calls_in()
    await keys(ws, PIN)
    await said(line, "I'm listening.")
    await sound(ws, voice(0.6) + quiet(1.0))
    await soon(lambda: line.questions)
    line.voice_secs = 20
    await answers(line, "A very long answer.")
    await said(line, "A very long answer.")
    await soon(lambda: not line.inbound.call.thinking)
    await events_of(ws)
    line.heard.append("No, tomorrow.")
    await sound(ws, voice(0.1))
    assert "clear" not in await events_of(ws), "a short noise doesn't stop Jarvis"
    await sound(ws, quiet(1.0) + voice(0.6))
    assert "clear" in await events_of(ws)
    await sound(ws, quiet(1.0))
    await soon(lambda: len(line.questions) == 2)
    assert line.questions[1]["text"] == "No, tomorrow."


async def test_a_slow_answer_is_said_when_it_comes(line, monkeypatch):
    monkeypatch.setattr(inbound, "ANSWER_SECS", 0.2)
    ws = await line.telnyx.calls_in()
    await keys(ws, PIN)
    await sound(ws, voice(0.6) + quiet(1.0))
    await said(line, "Still working on it.")
    await soon(lambda: not line.inbound.call.thinking)
    await answers(line, "Here is your week.")
    await said(line, "Here is your week.")


async def test_private_chat_refuses_the_call_and_ends_one_that_is_on(line, jarvis):  # noqa: F811
    jarvis.manager.private = True
    assert await line.telnyx.rings() == "rejected"
    jarvis.manager.private = False
    ws = await line.telnyx.calls_in()
    await keys(ws, PIN)
    await said(line, "I'm listening.")
    jarvis.manager.private = True
    await sound(ws, voice(0.6) + quiet(1.0))
    await said(line, "Private chat is on at the PC. Bye.")
    await soon(lambda: line.inbound.call is None)
    assert line.questions == []


async def test_one_call_at_a_time_and_the_longest_call(line):
    line.saved["max_minutes"] = 2
    await line.telnyx.calls_in()
    assert await line.telnyx.rings(control_id="cc-2") == "rejected"
    assert ("reject", "cc-2", "USER_BUSY") in line.telnyx.did
    placing = await line.place_tool({"plan_id": await planned(line)})
    assert placing.is_error and "already on a call" in placing.content
    call = line.inbound.call
    assert 110 < call.timers[1].when() - asyncio.get_running_loop().time() <= 120
    line.inbound.time_over(call)
    await said(line, "I have to hang up now. Bye.")
    await soon(lambda: line.inbound.call is None)
    assert line.ctx.store.execute("SELECT how_ended FROM calls WHERE provider_call_id='cc-1'").fetchone()[0] == "The longest call"


async def test_calls_to_jarvis_cost_but_never_use_up_the_calls_jarvis_may_make(line, jarvis):  # noqa: F811
    line.saved["calls_per_day"] = 1
    for control_id in ("cc-a", "cc-b"):
        assert await line.telnyx.rings(control_id=control_id) == "answered", "calls per day isn't for these"
        await (await line.telnyx.connects(control_id)).close()
        await soon(lambda: line.inbound.call is None)
    assert line.over_limit(free=False) is None, "and they leave Jarvis its own call of the day"
    stop = pretend_line(jarvis.manager, [])
    assert not (await line.place_tool({"plan_id": await planned(line)})).is_error
    await soon(lambda: line.session is None)
    stop()
    assert "calls allowed today" in line.over_limit(free=False)
    assert await line.telnyx.rings(control_id="cc-c") == "answered", "Jarvis's own calls don't close the line either"
    await (await line.telnyx.connects("cc-c")).close()
    await soon(lambda: line.inbound.call is None)
    line.ctx.store.execute("UPDATE calls SET cost = 6 WHERE provider_call_id IN ('cc-a', 'cc-b')")
    assert "This month's calls have cost about $12.00" in line.over_limit(free=False, inbound=True)
    line.saved["calls_per_day"] = 5
    assert "This month's calls have cost about $12.00" in line.over_limit(free=False), "what they cost counts for both"
    assert await line.telnyx.rings(control_id="cc-d") == "rejected"
    assert line.telnyx.did[-1] == ("reject", "cc-d", "USER_BUSY")


async def test_a_yes_said_on_the_phone_approves_nothing(line, jarvis):  # noqa: F811
    action, ran = waiting(jarvis.manager, "Send the report to Dana")
    ws = await line.telnyx.calls_in()
    await keys(ws, PIN)
    await said(line, "I'm listening.")
    line.heard[:] = ["yes", "yes, send it"]
    for count in (1, 2):
        await sound(ws, voice(0.6) + quiet(1.0))
        await soon(lambda count=count: len(line.questions) == count)
        await answers(line, "That one waits for you at the PC.")
        await said(line, "That one waits for you at the PC.")
        line.spoken.clear()
    assert [(one["text"], one["channel"]) for one in line.questions] == [("yes", "phone"), ("yes, send it", "phone")]
    assert ran == [] and line.approved == []
    assert [one["id"] for one in jarvis.manager.approvals.open_list()] == [action.id]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def test_the_server_runs_only_while_switched_on_and_set_up(line):
    port = line.saved["inbound_port"] = free_port()
    line.saved["inbound_pin"] = "12"
    await line.on_settings_changed("inbound_pin", "12")
    assert line.inbound.runner is None and "PIN of 4 to 8 digits" in line.problem()
    line.saved["inbound_pin"] = PIN
    await line.on_settings_changed("inbound_pin", PIN)
    assert line.problem() is None
    async with ClientSession() as session:
        assert (await session.get(f"http://127.0.0.1:{port}/telnyx/media")).status == 403
        line.saved["allow_inbound_from_owner"] = False
        await line.on_settings_changed("allow_inbound_from_owner", False)
        assert line.inbound.runner is None and line.problem() is None
        with pytest.raises(ClientConnectionError):
            await session.get(f"http://127.0.0.1:{port}/telnyx/media")
    assert await line.telnyx.rings() == "rejected", "switched off, even if something still reaches it"


async def test_a_call_jarvis_makes_goes_on_as_before(line, jarvis):  # noqa: F811
    over = asyncio.Event()

    async def their_side(event):
        event["accepted"] = True

        async def talk():
            event["ready"].set()
            await over.wait()
            event["session"].ended = "they hung up"
            event["done"].set_result(event["session"])

        line.their_side = asyncio.create_task(talk())

    jarvis.manager.bus.subscribe("call_start", their_side)
    result = await line.place_tool({"plan_id": await planned(line)})
    assert not result.is_error and line.dialled == ["+40211234567"]
    assert await line.telnyx.rings(control_id="cc-in") == "rejected", "the line is taken"
    for event in ("call.initiated", "call.answered", "call.dtmf.received", "call.hangup"):
        assert (await line.telnyx.tells(event, "cc-1", direction="outgoing", digit="1"))[1] == {"action": "ignored"}
    assert line.session is not None and line.telnyx.names() == ["reject"]
    over.set()
    await soon(lambda: line.session is None)

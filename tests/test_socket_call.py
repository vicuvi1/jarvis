"""A live call over the page's own connection (SocketLine): what runs when a firewall or a network lets no
direct line (WebRTC) through. Both sides still talk at once, and the call keeps the same rules."""
import asyncio
import time
import wave

import numpy as np
import pytest
from pipecat.frames.frames import TTSAudioRawFrame
from playwright.sync_api import expect

from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_live_call import (
    LOUD,
    DoneAtOnce,
    Hears,
    LoudnessVad,
    all_hung_up,
    desk,  # noqa: F401
    until,
)
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_page import FAKE_MICROPHONE, GALAXY, use
from tests.test_whole_engine import whole_engine  # noqa: F401
from voice.live_call import SOCKET_RATE, LiveCall, SocketLine, only_tailscale

TONE = (np.sin(np.arange(24000) * 2 * np.pi * 300 / 24000) * 12000).astype(np.int16).tobytes()
NO_DIRECT_LINE = """() => {
    window.tries = 0;
    window.RTCPeerConnection = function () { tries += 1; throw new Error("nothing gets through"); };
}"""


class SocketPhone:
    """The phone's side of the socket: 16 kHz sound up, Jarvis's voice and messages down."""

    def __init__(self, engine):
        self.engine = engine
        self.messages, self.loud_at, self.asked = [], [], []
        self.talking = self.closed = False
        self.heard_bytes = 0

    async def send(self, what):
        if isinstance(what, dict):
            self.messages.append(what)
            return
        self.heard_bytes += len(what)
        if np.abs(np.frombuffer(what, np.int16)).max() > LOUD:
            self.loud_at.append(time.monotonic())

    async def close(self):
        self.closed = True

    async def on_pc(self, coroutine):
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coroutine, self.engine.loop))

    async def call(self, **more):
        async def ask(words, request_id):
            self.asked.append(words)
            await self.engine.manager.bus.publish("ask", {"text": words, "request_id": request_id,
                                                          "channel": "phone", "call": 7})

        event = {"device": 7, "socket": (self.send, self.close), "address": "", "ask": ask, **more}
        await self.on_pc(self.engine.manager.bus.publish("live_call", event))
        self.line = event.get("call")
        if self.line:
            self.microphone = asyncio.ensure_future(self.speak())
            await until(lambda: self.states()[-1:] == ["listening"])
            await asyncio.sleep(0.3)
        return self.line

    async def speak(self):
        at = 0
        while not self.closed:
            tone = np.sin((np.arange(320) + at) * 2 * np.pi * 300 / 16000) * (12000 if self.talking else 0)
            at += 320
            await self.on_pc(self.line.connection.microphone.take(tone.astype(np.int16).tobytes()))
            await asyncio.sleep(0.02)

    async def say(self, seconds=0.7):
        self.talking = True
        await asyncio.sleep(seconds)
        self.talking = False

    def states(self):
        return [one["state"] for one in self.messages if one["type"] == "state"]

    def hears_jarvis(self):
        return bool(self.loud_at) and time.monotonic() - self.loud_at[-1] < 0.15


async def test_a_question_over_the_socket_is_answered_there_and_not_at_the_pc(desk):  # noqa: F811
    Hears.lines = ["What time is it?"]
    phone = SocketPhone(desk.engine)
    assert await phone.call()
    await phone.say()
    await until(phone.hears_jarvis)
    await until(lambda: phone.states()[-1] == "listening", 12)
    assert phone.asked == ["What time is it?"]
    assert phone.states() == ["listening", "hearing", "thinking", "speaking", "listening"]
    assert phone.heard_bytes == pytest.approx(2 * 2 * SOCKET_RATE, rel=0.05), "the whole answer, and no silence"
    assert desk.card.played == 0
    phone.engine.run(phone.engine._on_live_call_end({"device": 7}))
    await until(lambda: phone.closed)


async def test_talking_over_jarvis_works_over_the_socket_too(desk):  # noqa: F811
    Hears.lines = ["What time is it?", "What's the date?"]
    phone = SocketPhone(desk.engine)
    assert await phone.call()
    await phone.say()
    await until(phone.hears_jarvis)
    await phone.say()
    await until(lambda: len(phone.asked) == 2)
    assert phone.asked == ["What time is it?", "What's the date?"]
    phone.closed = True


async def test_when_jarvis_called_it_says_why_first(desk):  # noqa: F811
    Hears.lines = ["What time is it?"]
    phone = SocketPhone(desk.engine)
    assert await phone.call(first_words=lambda: "Your laundry is done.")
    await until(phone.hears_jarvis)
    await until(lambda: phone.states()[-1] == "listening", 12)
    assert phone.states() == ["listening", "speaking", "listening"]
    assert desk.card.played == 0, "said on the phone only"
    assert not phone.asked and not desk.replies
    await phone.say()  # and the call goes on like any other
    await until(lambda: phone.asked == ["What time is it?"])
    phone.closed = True


def test_the_pc_only_knocks_on_the_phones_tailscale_address():
    head = "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"
    ours = "a=candidate:1 1 udp 2122260223 100.101.102.103 50000 typ host\r\n"
    others = ("a=candidate:2 1 udp 2122194687 192.168.1.20 50001 typ host\r\n"
              "a=candidate:3 1 udp 2122129151 f1ab-22.local 50002 typ host\r\n")
    assert only_tailscale(head + others + ours) == head + ours
    assert only_tailscale(head + others) == head + others, "without one nothing is taken away"


async def test_the_page_talks_over_its_own_connection_when_no_direct_line_joins(companion, app, tmp_path, monkeypatch):  # noqa: F811
    quiet = np.zeros(48000 * 2, np.int16)
    with wave.open(str(tmp_path / "mic.wav"), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(48000)
        file.writeframes(np.concatenate([quiet, np.frombuffer(TONE, np.int16).repeat(2), quiet, quiet]).tobytes())
    monkeypatch.setattr("voice.wake_word.SileroVADAnalyzer", LoudnessVad)
    Hears.lines = ["What time is it?"] * 9
    calls, running = [], []

    async def take(event):
        async def cut():
            pass

        assert "offer" not in event, "no direct line in this test"
        call = event["call"] = LiveCall(event["ask"], cut, socket=SocketLine(*event["socket"]))
        await call.start(None, Hears(), DoneAtOnce())
        calls.append(call)
        running.append(asyncio.create_task(call.run()))

    async def on_ask(question):
        calls[-1].play(TTSAudioRawFrame(TONE, 24000, 1))
        calls[-1].answered(question["request_id"])
        await companion.manager.bus.publish("reply", {"text": "Ten past six.", "request_id": question["request_id"]})

    companion.manager.bus.subscribe("live_call", take)
    companion.manager.bus.subscribe("ask", on_ask)

    def go(phone):
        page = phone.page
        page.evaluate(NO_DIRECT_LINE)
        page.evaluate("""() => {
            window.loudest = 0;
            const connect = AudioNode.prototype.connect;
            AudioNode.prototype.connect = function (to, ...more) { // what the page gives to the phone's speaker
              if (to instanceof AudioDestinationNode && this instanceof AudioWorkletNode) {
                const ear = this.context.createAnalyser();
                connect.call(this, ear);
                setInterval(() => { const got = new Float32Array(1024); ear.getFloatTimeDomainData(got);
                                    loudest = Math.max(loudest, ...got); }, 30);
              }
              return connect.call(this, to, ...more);
            };
        }""")
        page.click("#call")
        expect(page.locator("#call-path")).to_have_text("Live", timeout=10000)
        expect(page.locator("#chat .msg.you").first).to_have_text("What time is it?", timeout=20000)
        expect(page.locator("#chat .msg.jarvis").first).to_have_text("Ten past six.")
        expect(page.locator("#call-state")).to_have_text("Listening…", timeout=8000)
        assert page.evaluate("loudest") > 0.2, "Jarvis was heard on the phone"
        assert phone.sticks_out() == []
        calls[0].hang_up()  # Jarvis's side is gone: the phone calls back by itself, this way at once
        page.wait_for_timeout(300)
        expect(page.locator("#call-path")).to_have_text("Live", timeout=10000)
        assert page.evaluate("tries") == 1, "the way that worked is tried first"
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()

    try:
        await use(companion, GALAXY, go, args=(*FAKE_MICROPHONE, f"--use-file-for-fake-audio-capture={tmp_path / 'mic.wav'}"))
        await until(lambda: all(call.over.is_set() for call in calls))
    finally:
        await all_hung_up(calls, running)
    assert len(calls) == 2


async def test_a_socket_needs_a_ticket_an_engine_and_no_private_chat(companion):  # noqa: F811
    headers = await paired(companion)
    assert (await companion.client.get("/api/call/live")).status == 401
    assert (await companion.client.get("/api/call/live?ticket=wrong")).status == 401
    ticket = (await (await companion.client.post("/api/call/ticket", json={}, headers=headers)).json())["ticket"]
    ws = await companion.client.ws_connect(f"/api/call/live?ticket={ticket}")
    assert await ws.receive_json() == {"type": "busy"}, "nobody takes calls (the hub, Jarvis still starting)"
    assert (await companion.client.get(f"/api/call/live?ticket={ticket}")).status == 401, "a ticket works once"
    companion.manager.private = True
    assert (await companion.client.get("/api/call/live", headers=headers)).status == 403

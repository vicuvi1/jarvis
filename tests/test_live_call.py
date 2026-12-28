"""A live call from the phone, over a real WebRTC line on this PC and through the whole engine. Only the phone's
microphone, speech recognition, the voice detector, the speech models and the PC's speakers are stand-ins."""
import asyncio
import fractions
import json
import os
import time
import wave
from types import SimpleNamespace
from typing import ClassVar

import numpy as np
import pytest
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import MediaStreamError, MediaStreamTrack
from av import AudioFrame
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    InputAudioRawFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.transports.local.audio import LocalAudioTransportParams
from playwright.sync_api import expect

import voice.engine as engine_module
from tests.test_companion import companion, paired  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_phone_app import app  # noqa: F401
from tests.test_phone_page import FAKE_MICROPHONE, USUAL, use
from tests.test_wake_word import FakeTurnModel
from tests.test_whole_engine import PassOn, whole_engine  # noqa: F401
from voice.echo import EchoCancellingOutput
from voice.live_call import LiveCall, PhoneVoice, only_from

LOUD = 1500
RATE = 48000


class PhoneMicrophone(MediaStreamTrack):
    kind = "audio"

    def __init__(self):
        super().__init__()
        self.talking = False
        self.began, self.sent = time.monotonic(), 0

    async def recv(self):
        if self.readyState != "live":
            raise MediaStreamError
        await asyncio.sleep(max(0, self.began + self.sent / RATE - time.monotonic()))
        wave = np.sin((np.arange(960) + self.sent) * 2 * np.pi * 300 / RATE) * (12000 if self.talking else 0)
        frame = AudioFrame.from_ndarray(wave.astype(np.int16)[None, :], layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = RATE, self.sent, fractions.Fraction(1, RATE)
        self.sent += 960
        return frame


class Phone:
    """The phone's side of the line, as live.js does it."""

    def __init__(self, engine):
        self.engine = engine
        self.asked, self.messages, self.loud_at = [], [], []
        self.pc = RTCPeerConnection()
        self.microphone = PhoneMicrophone()
        self.pc.addTrack(self.microphone)
        self.line = self.pc.createDataChannel("jarvis")
        self.line.on("message", self.take)
        self.pc.on("track", lambda track: setattr(self, "listening", asyncio.ensure_future(self.listen(track))))

    def take(self, message):
        self.messages.append(json.loads(message))

    async def listen(self, track):
        try:
            while True:
                frame = await track.recv()
                if np.abs(frame.to_ndarray()).max() > LOUD:
                    self.loud_at.append(time.monotonic())
        except MediaStreamError:
            return

    async def on_pc(self, coroutine):
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coroutine, self.engine.loop))

    async def call(self) -> bool:
        async def ask(words, request_id):
            self.asked.append(words)
            await self.engine.manager.bus.publish("ask", {"text": words, "request_id": request_id,
                                                          "channel": "phone", "call": 7})

        await self.pc.setLocalDescription(await self.pc.createOffer())
        offer = {"sdp": self.pc.localDescription.sdp, "type": "offer"}
        event = {"device": 7, "offer": offer, "address": "", "ask": ask}
        await self.on_pc(self.engine.manager.bus.publish("live_call", event))
        if not event.get("answer"):
            return False
        await self.pc.setRemoteDescription(RTCSessionDescription(**event["answer"]))
        await until(lambda: self.pc.connectionState == "connected" and self.states()[-1:] == ["listening"])
        await asyncio.sleep(0.3)
        return True

    async def say(self, seconds=0.7):
        self.microphone.talking = True
        await asyncio.sleep(seconds)
        self.microphone.talking = False

    def states(self):
        return [one["state"] for one in self.messages if one["type"] == "state"]

    def hears_jarvis(self, within=0.15) -> bool:
        return bool(self.loud_at) and time.monotonic() - self.loud_at[-1] < within


def keep_trace(page, name: str):
    """The line's steps of this run (live.js, "jarvis-trace"), in order, with a joined line in them. With
    JARVIS_TRACE_FOLDER set they are also written there, for comparing runs and machines."""
    trace = page.evaluate("window.lineTrace || []")
    steps = [one["step"] for one in trace if one["try"] == 1]
    order = ["microphone ready", "offer made", "the PC answered 2xx", "answer taken", "joined"]
    assert [step for step in steps if step in order] == order, steps
    folder = os.environ.get("JARVIS_TRACE_FOLDER")
    if folder:
        with open(os.path.join(folder, f"{name}-{int(time.time() * 1000)}.json"), "w", encoding="utf-8") as file:
            json.dump(trace, file)


async def all_hung_up(calls, running, seconds=10):
    """The end of a test with real calls, also a failed one: every call hangs up and its task ends within
    the time, or is cancelled. Without this a call left running keeps pytest from ever finishing."""
    for call in calls:
        call.hang_up()
    if running:
        _, late = await asyncio.wait(running, timeout=seconds)
        for task in late:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        assert not late, f"{len(late)} call(s) did not end within {seconds} s"


async def until(true, seconds=10):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        await asyncio.sleep(0.02)


class LoudnessVad:
    """Stands in for Silero: loud is speech."""

    def __init__(self, params=None):
        self.params = params
        self.quiet = 0

    def set_sample_rate(self, rate):
        pass

    def set_params(self, params):
        self.params = params

    async def analyze_audio(self, audio):
        if np.abs(np.frombuffer(audio, np.int16)).max(initial=0) > LOUD:
            self.quiet = 0
            return VADState.SPEAKING
        self.quiet += 1
        return VADState.QUIET if self.quiet > 10 else VADState.STOPPING


class DoneAtOnce(FakeTurnModel):
    async def analyze_end_of_turn(self):
        return EndOfTurnState.COMPLETE, None


class Hears(FrameProcessor):
    """Speech recognition with a script: one line for each recording, "" for no words."""

    on_nothing_heard = None
    lines: ClassVar[list[str]] = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if not isinstance(frame, InputAudioRawFrame):
            await self.push_frame(frame, direction)
        elif line := self.lines.pop(0):
            await self.push_frame(TranscriptionFrame(line, "", ""))
        else:
            self.on_nothing_heard()


class Voice(FrameProcessor):
    """Turns what Jarvis says into two seconds of a tone, a moment after the text is complete."""

    def __init__(self):
        super().__init__()
        self._register_event_handler("on_tts_request")
        self.said = 0

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            self.said += 1
            context = f"c{self.said}"
            await self._call_event_handler("on_tts_request", context, frame.text)
            await asyncio.sleep(0.3)
            await self.push_frame(TTSStartedFrame(context_id=context))
            tone = (np.sin(np.arange(24000) * 2 * np.pi * 300 / 24000) * 12000).astype(np.int16).tobytes()
            for _ in range(2):
                await self.push_frame(TTSAudioRawFrame(tone, 24000, 1, context_id=context))
            await self.push_frame(TTSStoppedFrame(context_id=context))


class SoundCard:
    """The PC's sound card: takes as long as real sound does, and counts what isn't silence."""

    def __init__(self):
        self.played = 0

    def get_format_from_width(self, width):
        return width

    def open(self, rate, **_options):
        self.rate = rate
        return self

    def write(self, audio):
        time.sleep(len(audio) / 2 / self.rate)
        self.played += int(np.abs(np.frombuffer(audio, np.int16)).max(initial=0) > LOUD)

    def get_output_latency(self):
        return 0.01

    def start_stream(self):
        pass

    stop_stream = close = start_stream


@pytest.fixture
def desk(whole_engine, monkeypatch):  # noqa: F811
    """The whole engine again, with speakers that count and a voice that takes its time."""
    engine, card = whole_engine.engine, SoundCard()
    quiet_echo = SimpleNamespace(lost_db=lambda: 0.0, played=lambda audio, rate: None, clear_played=lambda: None,
                                 set_headset_mode=lambda on: None,
                                 canceller=SimpleNamespace(set_stream_delay_ms=lambda ms: None))

    def output():
        return EchoCancellingOutput(card, LocalAudioTransportParams(audio_out_enabled=True), quiet_echo)

    monkeypatch.setattr(engine_module, "EchoCancellingTransport", lambda params: SimpleNamespace(
        input=PassOn, output=output, echo=quiet_echo))
    monkeypatch.setattr(engine_module, "make_stt", lambda *args: Hears())
    monkeypatch.setattr(engine_module, "make_tts", lambda *args: Voice())
    monkeypatch.setattr(engine_module, "load_turn_model", DoneAtOnce)
    monkeypatch.setattr(engine_module, "MIC_SILENT_RESTART_SECS", 999)  # nobody talks at the PC
    monkeypatch.setattr("voice.wake_word.SileroVADAnalyzer", LoudnessVad)
    engine.run(engine._restart(whole_engine.settings.all(), "key"))
    replies = []

    async def on_reply(event):
        replies.append(event)

    engine.manager.bus.subscribe("reply", on_reply)
    yield SimpleNamespace(engine=engine, card=card, replies=replies, events=whole_engine.events)
    engine.run(engine._on_live_call_end({}))
    engine.run(asyncio.sleep(0.3))


async def on_the_phone(desk, lines, do):
    Hears.lines = list(lines)
    phone = Phone(desk.engine)
    try:
        assert await phone.call()
        await do(phone)
    finally:
        await phone.pc.close()


async def test_a_question_on_the_phone_is_answered_with_jarvis_s_voice_there_and_not_at_the_pc(desk):
    async def do(phone):
        await phone.say()
        await until(phone.hears_jarvis)
        await until(lambda: phone.states()[-1] == "listening", 12)
        assert phone.asked == ["What time is it?"]
        assert phone.states() == ["listening", "hearing", "thinking", "speaking", "listening"]
        assert len(phone.loud_at) * 0.02 > 1.7, "the whole answer was heard"
        heard = next(one for one in phone.messages if one["type"] == "heard")
        assert [one["request_id"] for one in desk.replies] == [heard["request_id"]]
        assert desk.card.played == 0

    await on_the_phone(desk, ["What time is it?"], do)


async def test_talking_over_jarvis_stops_it_and_asks_the_new_question(desk):
    async def do(phone):
        await phone.say()
        await until(phone.hears_jarvis)
        await asyncio.sleep(0.3)
        began = time.monotonic()
        await phone.say(0.8)
        assert phone.loud_at[-1] - began < 0.6, "Jarvis was quiet while the user still talked"
        await until(lambda: phone.asked == ["What time is it?", "What day is it?"])
        await until(phone.hears_jarvis)
        await until(lambda: phone.states()[-1] == "listening", 12)
        assert len(desk.replies) == 2 and len({one["request_id"] for one in desk.replies}) == 2

    await on_the_phone(desk, ["What time is it?", "What day is it?"], do)


@pytest.mark.parametrize("sound", ["", "Mm-hmm."])
async def test_a_cough_or_mm_hmm_only_pauses_jarvis(desk, sound):
    async def do(phone):
        await phone.say()
        await until(phone.hears_jarvis)
        await phone.say(0.5)
        await until(lambda: phone.states()[-1] == "listening", 12)
        assert phone.asked == ["What time is it?"]
        assert len(phone.loud_at) * 0.02 > 1.7, "nothing of the answer was lost"

    await on_the_phone(desk, ["What time is it?", sound], do)


async def test_stop_and_a_tap_end_the_answer_without_a_question(desk):
    async def do(phone):
        await phone.say()
        await until(phone.hears_jarvis)
        await phone.say(0.5)
        await until(lambda: phone.states()[-1] == "listening")
        await phone.say()
        await until(phone.hears_jarvis)
        phone.line.send('{"type": "quiet"}')
        await until(lambda: phone.states()[-1] == "listening")
        await asyncio.sleep(0.5)
        assert not phone.hears_jarvis(0.3)
        assert phone.asked == ["What time is it?", "What time is it?"]

    await on_the_phone(desk, ["What time is it?", "Stop.", "What time is it?"], do)


async def test_hanging_up_private_chat_and_a_second_call_end_the_line(desk):
    engine = desk.engine

    async def do(phone):
        first = engine.live_calls[7]
        again = Phone(engine)
        assert await again.call()  # the same phone, after its line dropped
        assert engine.live_calls[7] is not first and first.over.is_set()
        await again.pc.close()
        await until(lambda: not engine.live_calls)

    await on_the_phone(desk, [], do)

    async def private(phone):
        await phone.on_pc(engine._change_privacy(True))
        await until(lambda: not engine.live_calls)
        assert not await Phone(engine).call()
        await phone.on_pc(engine._change_privacy(False))

    await on_the_phone(desk, [], private)


async def test_a_typed_phone_question_stays_quiet_at_the_pc_until_its_voice_is_over(desk):
    """The answer's text is complete long before its sound: that sound used to come out at the PC."""
    engine = desk.engine
    ask = {"text": "What time is it?", "request_id": "phone0000001", "channel": "phone"}
    engine.run(engine.manager.bus.publish("ask", ask))
    await until(lambda: desk.replies)
    await until(lambda: engine.status == "idle" and not engine._phone_is_quiet())
    assert desk.card.played == 0
    engine.run(engine._send_text("What time is it?"))
    await until(lambda: desk.card.played > 0)


async def test_a_turn_at_the_pc_is_never_cut_by_the_phone(desk):
    engine = desk.engine

    async def do(phone):
        await phone.on_pc(engine._send_text("What time is it?"))
        await until(lambda: desk.card.played > 0)
        await phone.on_pc(engine._cut_call(7))
        assert engine.status == "speaking" and not phone.hears_jarvis()

    await on_the_phone(desk, [], do)


TONE = (np.sin(np.arange(24000) * 2 * np.pi * 300 / 24000) * 12000).astype(np.int16).tobytes()


async def test_the_page_calls_talks_calls_back_and_hangs_up(companion, app, tmp_path, monkeypatch):  # noqa: F811
    """The phone app in Chromium with a made-up microphone (quiet, 1 s of a tone, quiet), joined to a real call."""
    quiet = np.zeros(RATE * 2, np.int16)
    with wave.open(str(tmp_path / "mic.wav"), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(np.concatenate([quiet, quiet, np.frombuffer(TONE, np.int16).repeat(2), quiet, quiet]).tobytes())
    monkeypatch.setattr("voice.wake_word.SileroVADAnalyzer", LoudnessVad)
    Hears.lines = ["What time is it?"] * 9
    calls, running = [], []

    async def take(event):
        async def cut():
            pass

        call = LiveCall(event["ask"], cut)
        event["answer"] = await call.start(event["offer"], Hears(), DoneAtOnce())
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
        page.evaluate("""() => {
            window.lines = [];
            const Real = RTCPeerConnection;
            window.RTCPeerConnection = function () { const pc = new Real(); lines.push(pc); return pc; };
            localStorage.setItem("jarvis-trace", "1");
        }""")
        page.click("#call")
        # The live line itself: a call that fell back to taking turns fails here and says so.
        mode = page.evaluate("""async () => {
            for (let i = 0; i < 200 && !call.mode; i++) await new Promise((done) => setTimeout(done, 100));
            return call.mode; }""")
        assert mode == "live", ("the page fell back to voice messages instead of the live line. Reason: "
                                + str(page.evaluate("call.why")) + ". The line's steps: "
                                + json.dumps(page.evaluate("window.lineTrace || []")))
        assert page.is_hidden("#call-why")
        expect(page.locator("#chat .msg.you").first).to_have_text("What time is it?", timeout=20000)
        expect(page.locator("#chat .msg.jarvis").first).to_have_text("Ten past six.")
        expect(page.locator("#call-state")).to_have_text("Listening…", timeout=8000)
        assert page.evaluate("""async () => [...(await lines[0].getStats()).values()]
            .find((one) => one.type === 'inbound-rtp').totalAudioEnergy""") > 0.001, "Jarvis was heard on the phone"
        calls[0].hang_up()  # Jarvis's side is gone
        expect(page.locator("#call-state")).to_have_text("Listening…", timeout=10000)
        assert page.evaluate("""async () => {
            for (let i = 0; i < 100 && !(lines.length === 2 && call.live); i++) await new Promise((done) => setTimeout(done, 100));
            return Boolean(lines.length === 2 && call.live);
        }"""), "the phone called back by itself"
        expect(page.locator("#call-words")).not_to_be_empty()
        keep_trace(page, "ordinary")
        page.click("#hang-up")
        expect(page.locator("#call-screen")).to_be_hidden()
        assert page.evaluate("lines.every((one) => one.connectionState === 'closed') && !call.live")
        companion.manager.private = True
        page.click("#call")
        expect(page.locator("#toast")).to_contain_text("Private chat is on")
        assert not page.evaluate("call.on")

    try:
        await use(companion, USUAL, go, args=(*FAKE_MICROPHONE, f"--use-file-for-fake-audio-capture={tmp_path / 'mic.wav'}"))
    finally:
        await all_hung_up(calls, running)
    assert len(calls) == 2


async def test_a_broken_offer_leaves_nothing_behind(desk):
    engine = desk.engine
    event = {"device": 7, "offer": {"type": "offer", "sdp": "nonsense"}, "ask": None}
    engine.run(engine.manager.bus.publish("live_call", event))
    assert "answer" not in event and not engine.live_calls


async def test_the_voice_may_change_in_the_middle_of_a_call():
    changes = []
    voice = PhoneVoice(lambda: changes.append(len(voice.sound)))
    for rate in (24000, 22050, 24000):
        voice.play(TTSAudioRawFrame(bytes(rate * 2), rate, 1))
    assert abs(len(voice.sound) / 2 / RATE - 3) < 0.01 and len(changes) == 1
    voice.clear()
    assert changes[-1] == 0


async def test_the_phone_only_learns_the_tailscale_address():
    sdp = "a=candidate:1 1 udp 1 192.168.1.5 5000 typ host\r\na=candidate:2 1 udp 1 100.64.0.9 5001 typ host\r\na=x\r\n"
    assert only_from(sdp, "100.64.0.9") == "a=candidate:2 1 udp 1 100.64.0.9 5001 typ host\r\na=x\r\n"
    assert only_from(sdp, "") == sdp


async def test_the_offer_needs_a_paired_phone_and_an_engine(companion):  # noqa: F811
    offer = {"type": "offer", "sdp": "v=0"}
    assert (await companion.client.post("/api/call/offer", json=offer)).status == 401
    headers = await paired(companion)
    assert (await companion.client.post("/api/call/offer", json={"type": "answer", "sdp": "v=0"}, headers=headers)).status == 400
    assert (await companion.client.post("/api/call/offer", json=offer, headers=headers)).status == 503

    asked = []

    async def take(event):
        event["answer"] = {"type": "answer", "sdp": "v=0"}
        await event["ask"]("What time is it?", "live00000001")

    async def on_ask(question):
        asked.append(question)

    companion.manager.bus.subscribe("live_call", take)
    companion.manager.bus.subscribe("ask", on_ask)
    response = await companion.client.post("/api/call/offer", json=offer, headers=headers)
    assert await response.json() == {"type": "answer", "sdp": "v=0"}
    device = companion.phones()[0]["id"]
    assert asked == [{"text": "What time is it?", "request_id": "live00000001", "channel": "phone",
                      "device_id": device, "call": device}]
    companion.manager.private = True
    assert (await companion.client.post("/api/call/offer", json=offer, headers=headers)).status == 403

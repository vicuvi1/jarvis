"""A whole call over the WebSocket, the way Telnyx streams it, against the pretend business
(tests/calls/fake_business.py). Speech recognition and the voice are stand-ins; the pipeline,
the serializer, the start-event check, the turn taking and the hang-up are real."""
import asyncio
import socket
import struct
import time

from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from brain.calls import CallSession
from tests.calls.fake_business import call as business_call
from tests.test_calls import USER, ScriptedClaude, dentist_plan, text, tool
from voice.call_pipeline import run_call


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class StandInSTT(FrameProcessor):
    """Hears a burst of sound followed by 0.4 s of quiet as the script's next sentence."""

    def __init__(self, lines):
        super().__init__()
        self.lines = list(lines)
        self.loud = False
        self.quiet_ms = 0.0

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            count = len(frame.audio) // 2
            samples = struct.unpack(f"<{count}h", frame.audio[:count * 2]) if count else ()
            level = max((abs(s) for s in samples), default=0)
            ms = count / frame.sample_rate * 1000
            if level > 2000:
                self.loud, self.quiet_ms = True, 0.0
            elif self.loud:
                self.quiet_ms += ms
                if self.quiet_ms >= 400 and self.lines:
                    self.loud = False
                    await self.push_frame(TranscriptionFrame(self.lines.pop(0), "them", str(time.time())))
            return
        await self.push_frame(frame, direction)


class StandInTTS(FrameProcessor):
    """Turns each sentence into a short stretch of sound."""

    def __init__(self):
        super().__init__()
        self.said = []

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            self.said.append(frame.text)
            await self.push_frame(TTSAudioRawFrame(audio=bytes(16000 * 2 // 4), sample_rate=16000,
                                                   num_channels=1, context_id="c"))
            return
        await self.push_frame(frame, direction)


async def run_with(lines, claude, call_id="cc-1", given_id="cc-1"):
    port = free_port()
    session = CallSession(plan=dentist_plan(), user=USER, client=claude)
    events = []

    async def on_event(kind, data):
        events.append((kind, data))

    ready = asyncio.Event()
    tts = StandInTTS()
    call = {"port": port, "check_id": True, "call_control_id": call_id}
    running = asyncio.create_task(run_call(call, session, on_event, stt=StandInSTT(lines), tts=tts, ready=ready))
    await ready.wait()
    await asyncio.sleep(0.3)
    heard = await business_call(port, lines, given_id)
    done = await asyncio.wait_for(running, 20)
    return done, heard, tts, events


async def test_a_call_over_the_websocket_discloses_first_and_hangs_up():
    claude = ScriptedClaude(
        [tool("note_option", day="2026-12-22", time="15:30")],
        [text("Tuesday at 15:30 could work. I'll confirm with Victor.")],
        [text("Thank you, goodbye."), tool("end", reason="options collected")])
    started = time.monotonic()
    session, heard, tts, events = await run_with(
        ["Dental clinic, hello.", "Tuesday at 15:30.", "Fine, bye."], claude)
    assert tts.said[0].startswith("Hello, this is Jarvis, an AI assistant calling on behalf of Victor.")
    assert session.ended == "options collected"
    assert session.options[0]["time"] == "15:30"
    assert heard["media"] > 0 and heard["closed"]
    assert ("status", {"status": "talking"}) in events
    replies = [data["ms"] for kind, data in events if kind == "turn" and "ms" in data]
    assert replies and max(replies) < 2000
    assert time.monotonic() - started < 30


async def test_someone_else_on_the_line_is_not_heard():
    session, _heard, tts, events = await run_with(["Hello?"], ScriptedClaude(), call_id="cc-1",
                                                 given_id="cc-someone-else")
    assert tts.said == [] and not any(kind == "turn" for kind, _ in events)
    assert session.ended == "line dropped"


async def test_voicemail_over_the_websocket_hangs_up_silently():
    session, heard, tts, _events = await run_with(["Please leave a message after the tone."], ScriptedClaude())
    assert session.voicemail and tts.said == [] and heard["closed"]

"""The Pipecat side of a phone call: one pipeline per call, separate from the desk microphone.

    WebSocket server (Telnyx media stream) in → Silero VAD → STT → CallTurns → TTS → out

The carrier connects to our WebSocket (through the tunnel) and streams 8 kHz mu-law audio;
the serializer turns it into frames. CallTurns hands each sentence heard to the call's
CallSession (brain/calls.py: the guard, the limits, the four tools) and speaks its reply. The
calls plugin owns plans, approvals and storage; it starts a call with bus topic "call_start"
and gets "call_event" (each turn, option, status) and "call_end" (the finished session) back.
Plugins never import Pipecat, so this file is the only one that does for calls.
"""
import asyncio
import json
import time

import aiohttp
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStoppedSpeakingFrame,
    EndFrame,
    EndWorkerFrame,
    Frame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.transports.websocket.server import (
    SingleClientWebsocketServerParams,
    SingleClientWebsocketServerTransport,
)
from pipecat.workers.runner import WorkerRunner

from brain.calls import LAST_WORDS, CallSession

ANSWER_WAIT_SECS = 45
CHECK_EVERY_SECS = 1.0
CALL_VAD = VADParams(stop_secs=0.6)


class CallTurns(FrameProcessor):
    """Each sentence heard goes to the session; its reply is spoken. Ends the call once the
    last words were spoken, when the time is up or after 20 s of silence."""

    def __init__(self, session: CallSession, events, **kwargs):
        super().__init__(**kwargs)
        self.session = session
        self.events = events
        self.ending = False
        self.speaking_last = False
        self.after_last = ""
        self.thinking = False
        self.connected = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            await self.hear(frame.text)
            return
        if isinstance(frame, BotStoppedSpeakingFrame):
            self.session.last_heard = time.time()  # their turn: the silence starts now
        if isinstance(frame, BotStoppedSpeakingFrame) and self.speaking_last:
            if self.after_last == "handover":
                await self.events("handover", {})
            await self.hang_up()
        await self.push_frame(frame, direction)

    async def hear(self, text: str):
        text = (text or "").strip()
        if not text or self.ending:
            return
        await self.events("turn", {"who": "them", "text": text})
        started = time.monotonic()
        self.thinking = True
        try:
            reply = await self.session.heard(text)
        finally:
            self.thinking = False
            self.session.last_heard = time.time()
        if reply:
            await self.events("turn", {"who": "jarvis", "text": reply,
                                       "ms": round((time.monotonic() - started) * 1000)})
            await self.push_frame(TTSSpeakFrame(reply))
        if self.session.ended:
            await self.finish(spoken=bool(reply))

    async def finish(self, spoken: bool):
        """End after the last words are out (or at once when nothing is being said)."""
        if self.ending:
            return
        self.ending = True
        if spoken:
            self.speaking_last = True
        else:
            await self.hang_up()

    async def say_last(self, text: str):
        self.session.say(text)
        await self.events("turn", {"who": "jarvis", "text": text})
        self.ending = True
        self.speaking_last = True
        await self.push_frame(TTSSpeakFrame(text))

    async def hang_up(self):
        self.speaking_last = False
        await self.push_frame(EndWorkerFrame(reason=self.session.ended))

    async def watch(self):
        """The limits our code keeps: nobody answering, time, silence, the user hanging up or
        taking the call over."""
        started = time.monotonic()
        while not self.ending:
            await asyncio.sleep(CHECK_EVERY_SECS)
            if not self.connected.is_set():
                if self.session.ended:
                    await self.hang_up()
                elif time.monotonic() - started > ANSWER_WAIT_SECS:
                    self.session.ended = "no answer"
                    await self.hang_up()
                continue
            if self.thinking:
                continue
            if self.session.handover:
                self.after_last = "handover"
                await self.say_last(f"Let me pass you to {self.session.user}. One moment, please.")
            elif self.session.ended:
                await self.say_last("I'm sorry, I have to go now. Thank you, goodbye.")
            elif self.session.over_time():
                await self.say_last(LAST_WORDS)
            elif self.session.silent_too_long():
                self.session.ended = "silence"
                await self.say_last("I can't hear anyone, so I'll hang up now. Goodbye.")


class CheckedSerializer(TelnyxFrameSerializer):
    """Telnyx's protocol, but audio counts only after the stream's start event names the call
    we dialled: someone else reaching the Funnel address first gets nothing."""

    def __init__(self, call: dict, **kwargs):
        super().__init__(**kwargs)
        self.call = call
        self.verified = not call.get("check_id")

    async def deserialize(self, data):
        if not self.verified:
            try:
                message = json.loads(data)
            except (TypeError, ValueError):
                return None
            if message.get("event") == "start":
                given = (message.get("start") or {}).get("call_control_id")
                self.verified = bool(given) and given == self.call.get("call_control_id")
            return None
        return await super().deserialize(data)


def serializer_for(call: dict) -> CheckedSerializer:
    """Telnyx's media stream protocol. We hang up through the REST API ourselves."""
    return CheckedSerializer(call, stream_id="", outbound_encoding="PCMU", inbound_encoding="PCMU",
                             params=TelnyxFrameSerializer.InputParams(auto_hang_up=False))


async def run_call(call: dict, session: CallSession, events, *, stt=None, tts=None,
                   ready: asyncio.Event | None = None) -> CallSession:
    """Runs one call until it ends; returns the session (turns, options, how it ended).
    call: host, port and the provider's ids. stt/tts: given by tests (stand-ins)."""
    if stt is None or tts is None:
        from voice.speech import make_tts
        from voice.stt import make_stt

        http = aiohttp.ClientSession()
        stt = stt or make_stt(call.get("stt", "deepgram"), http, call.get("language", "en"))
        tts = tts or make_tts(call.get("language", "en"), call.get("tts", "piper"))
    else:
        http = None
    transport = SingleClientWebsocketServerTransport(
        SingleClientWebsocketServerParams(audio_in_enabled=True, audio_out_enabled=True,
                                          add_wav_header=False, serializer=serializer_for(call),
                                          session_timeout=session.plan["max_minutes"] * 60 + 30,
                                          allowed_origins=[]),
        host=call.get("host", "127.0.0.1"), port=call["port"])
    turns = CallTurns(session, events)

    @transport.event_handler("on_client_connected")
    async def connected(_transport, _client):
        session.picked_up()
        turns.connected.set()
        await events("status", {"status": "talking"})

    @transport.event_handler("on_client_disconnected")
    async def gone(_transport, _client):
        if not turns.ending:
            session.ended = session.ended or "line dropped"
            turns.ending = True
            await worker.queue_frame(EndFrame())

    pipeline = Pipeline([transport.input(), VADProcessor(vad_analyzer=SileroVADAnalyzer(params=CALL_VAD)),
                         stt, turns, tts, transport.output()])
    worker = PipelineWorker(pipeline, params=PipelineParams(audio_in_sample_rate=16000),
                            cancel_on_idle_timeout=False)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    watcher = asyncio.create_task(turns.watch())
    if ready:
        ready.set()
    try:
        await runner.run()
    except Exception:  # noqa: BLE001 - a broken call must not stop Jarvis
        logger.exception("The call pipeline stopped")
        session.ended = session.ended or "line dropped"
    finally:
        watcher.cancel()
        if http:
            await http.close()
    return session

"""The Pipecat side of a phone call: one pipeline per call, separate from the desk microphone.

    WebSocket server (Telnyx media stream) in → Silero VAD → STT → CallTurns → TTS → out

The carrier connects to our WebSocket (through the tunnel) and streams 8 kHz mu-law audio;
the serializer turns it into frames. CallTurns hands each sentence heard to the call's
CallSession (brain/calls.py: the guard, the limits, the four tools) and speaks its reply. The
calls plugin owns plans, approvals and storage; it starts a call with bus topic "call_start"
and gets "call_event" (each turn, option, status) and "call_end" (the finished session) back.
Plugins never import Pipecat, so this file is the only one that does for calls.

A call in WhatsApp or Viber runs through the same pipeline with other ends (voice/app_audio.py):

    the app's own sound in → Silero VAD → STT → CallTurns → TTS → virtual cable (the app's mic)

There the plugin watches the app's window and says when the call was answered or is over, through
the events call["answered"] and call["gone"]. The other side's words count as an answer too.
"""
import asyncio
import json
import time

import aiohttp
import pyaudio
from loguru import logger
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    BotStoppedSpeakingFrame,
    EndWorkerFrame,
    Frame,
    InputAudioRawFrame,
    StartFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.local.audio import LocalAudioOutputTransport, LocalAudioTransportParams
from pipecat.transports.websocket.server import (
    SingleClientWebsocketServerParams,
    SingleClientWebsocketServerTransport,
)
from pipecat.workers.runner import WorkerRunner

from brain.calls import CallSession, saying
from voice.app_audio import NO_CABLE, RATE, AppSound, AudioError, cable_speaker

ANSWER_WAIT_SECS = 45
APP_OPEN_SECS = 60  # in an app, its chat is opened first; the app itself stops ringing
CHECK_EVERY_SECS = 1.0
GREET_AFTER_SECS = 3.0
CALL_VAD = VADParams(stop_secs=0.6)


class CallTurns(FrameProcessor):
    """Each sentence heard goes to the session; its reply is spoken. Ends the call once the
    last words were spoken, when the time is up or after 20 s of silence."""

    def __init__(self, session: CallSession, events, in_app: bool = False, **kwargs):
        super().__init__(**kwargs)
        self.session = session
        self.events = events
        self.in_app = in_app  # we know the moment they picked up, so Jarvis may speak first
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
        await self.picked_up()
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

    async def picked_up(self):
        if self.connected.is_set():
            return
        self.session.picked_up()
        self.connected.set()
        await self.events("status", {"status": "talking"})

    async def greet(self):
        """They picked up and wait for us to speak."""
        spoken = self.session.greet()
        await self.events("turn", {"who": "jarvis", "text": spoken})
        await self.push_frame(TTSSpeakFrame(spoken))

    async def gone(self):
        """The other side, or the line, ended the call."""
        if self.ending:
            return
        self.session.ended = self.session.ended or ("line dropped" if self.connected.is_set() else "no answer")
        self.ending = True
        await self.push_frame(EndWorkerFrame(reason=self.session.ended))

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
        plan = self.session.plan
        answer_wait = ANSWER_WAIT_SECS + (APP_OPEN_SECS if self.in_app else 0)
        while not self.ending:
            await asyncio.sleep(CHECK_EVERY_SECS)
            if self.ending:  # they hung up meanwhile: no goodbye to an empty line
                return
            if not self.connected.is_set():
                if self.session.ended:
                    await self.hang_up()
                elif time.monotonic() - started > answer_wait:
                    self.session.ended = "no answer"
                    await self.hang_up()
                continue
            if self.thinking:
                continue
            if self.session.handover:
                self.after_last = "handover"
                await self.say_last(saying(plan, "handover", user=self.session.user))
            elif self.session.ended:
                await self.say_last(saying(plan, "hang_up"))
            elif self.session.over_time():
                await self.say_last(saying(plan, "time_up"))
            elif self.session.silent_too_long():
                self.session.ended = "silence"
                await self.say_last(saying(plan, "silence"))
            elif (self.in_app and not self.session.greeted()
                    and time.time() - self.session.started > GREET_AFTER_SECS):
                await self.greet()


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


class AppSoundInput(BaseInputTransport):
    """What the other side says, taken from the app that runs the call. app_ends() starts the sound
    before the pipeline runs, so a call that couldn't be heard is never placed."""

    def __init__(self, process_id: int, params: LocalAudioTransportParams):
        super().__init__(params)
        self.sound = AppSound(process_id, self.on_audio)
        self.running = False

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)
        self.running = True

    async def cleanup(self):
        self.running = False
        await asyncio.to_thread(self.sound.stop)
        await super().cleanup()

    def on_audio(self, audio: bytes):
        """Called from the sound's own thread."""
        if not self.running:
            return
        frame = InputAudioRawFrame(audio=audio, sample_rate=RATE, num_channels=1)
        asyncio.run_coroutine_threadsafe(self.push_audio_frame(frame), self.get_event_loop())


def app_ends(call: dict) -> tuple:
    """The two ends of a call in an app: (hears the app, speaks into the cable, PyAudio)."""
    cable = cable_speaker()
    if cable is None:
        raise AudioError(NO_CABLE)
    params = LocalAudioTransportParams(audio_in_enabled=True, audio_in_sample_rate=RATE,
                                       audio_out_enabled=True, output_device_index=cable)
    hears = AppSoundInput(call["process_id"], params)
    hears.sound.start()
    audio = pyaudio.PyAudio()
    return hears, LocalAudioOutputTransport(audio, params), audio


async def follow_app(call: dict, turns: CallTurns):
    """Pass on what the plugin sees in the app's window."""
    async def when(event: asyncio.Event, then):
        await event.wait()
        await then()

    await asyncio.gather(when(call["answered"], turns.picked_up), when(call["gone"], turns.gone))


def phone_ends(call: dict, session: CallSession, turns: CallTurns) -> tuple:
    """The two ends of a phone call: the carrier's WebSocket, in and out."""
    transport = SingleClientWebsocketServerTransport(
        SingleClientWebsocketServerParams(audio_in_enabled=True, audio_out_enabled=True,
                                          add_wav_header=False, serializer=serializer_for(call),
                                          session_timeout=session.plan["max_minutes"] * 60 + 30,
                                          allowed_origins=[]),
        host=call.get("host", "127.0.0.1"), port=call["port"])

    @transport.event_handler("on_client_connected")
    async def connected(_transport, _client):
        await turns.picked_up()

    @transport.event_handler("on_client_disconnected")
    async def gone(_transport, _client):
        await turns.gone()

    return transport.input(), transport.output()


async def run_call(call: dict, session: CallSession, events, *, stt=None, tts=None,
                   ready: asyncio.Event | None = None) -> CallSession:
    """Runs one call until it ends; returns the session (turns, options, how it ended).
    call: host, port and the provider's ids, or app and process_id for a call in WhatsApp or Viber.
    stt/tts: given by tests (stand-ins)."""
    if stt is None or tts is None:
        from voice.speech import make_tts
        from voice.stt import make_stt

        http = aiohttp.ClientSession()
        stt = stt or make_stt(call.get("stt", "deepgram"), http, call.get("language", "en"))
        tts = tts or make_tts(call.get("language", "en"), call.get("tts", "piper"))
    else:
        http = None
    in_app = bool(call.get("app"))
    turns = CallTurns(session, events, in_app)
    if in_app:
        try:
            hears, speaks, audio = await asyncio.to_thread(app_ends, call)
        except BaseException:
            if http:
                await http.close()
            raise
    else:
        audio = None
        hears, speaks = phone_ends(call, session, turns)

    pipeline = Pipeline([hears, VADProcessor(vad_analyzer=SileroVADAnalyzer(params=CALL_VAD)),
                         stt, turns, tts, speaks])
    worker = PipelineWorker(pipeline, params=PipelineParams(audio_in_sample_rate=16000),
                            cancel_on_idle_timeout=False)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    watchers = [asyncio.create_task(turns.watch())]
    if in_app:
        watchers.append(asyncio.create_task(follow_app(call, turns)))
    if ready:
        ready.set()
    try:
        await runner.run()
    except Exception:  # noqa: BLE001 - a broken call must not stop Jarvis
        logger.exception("The call pipeline stopped")
        session.ended = session.ended or "line dropped"
    finally:
        for watcher in watchers:
            watcher.cancel()
        if audio:
            await asyncio.to_thread(audio.terminate)
        if http:
            await http.close()
    return session

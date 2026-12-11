"""Voice engine: the Pipecat pipeline, run in a background thread, reporting events to the UI.

Pipeline:
    mic -> PushToTalkGate -> STT -> RouterProcessor -> user aggregator -> Haiku (plugin tools)
        -> Piper or Kokoro -> speakers -> assistant aggregator

The router answers plugin intents itself (no Haiku); see brain/pipeline.py.
"""
import asyncio
import threading
import time
from collections.abc import Callable

import aiohttp
from loguru import logger
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ErrorFrame,
    LLMFullResponseEndFrame,
    LLMTextFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from pipecat.workers.runner import WorkerRunner

from brain.mcp_servers import McpManager
from brain.pipeline import build_brain
from core.plugin_manager import PluginManager
from voice.push_to_talk import PushToTalkGate
from voice.speech import make_tts, warm_up
from voice.stt import make_stt
from voice.wake_word import WakeWordGate, load_turn_model, load_wake_model

NO_TRANSCRIPT_TIMEOUT_SECS = 10


class EventTap(FrameProcessor):
    """Passes every frame on, and hands frames of the given types to a callback."""

    def __init__(self, types: tuple, callback: Callable):
        super().__init__()
        self.types = types
        self.callback = callback

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, self.types):
            self.callback(frame)
        await self.push_frame(frame, direction)


class VoiceEngine:
    """Starts, stops and talks to the voice pipeline. Safe to call from any thread.

    Events sent to on_event (dicts): status (loading / idle / listening / thinking /
    speaking), user (transcript), assistant (streamed text), assistant_end, latency, error,
    level (mic volume in dBFS while listening), confirm (prompt waiting for a yes, or None).
    Plugins and MCP servers are loaded on the engine's own event loop the first time it starts.
    """

    def __init__(
        self, on_event: Callable[[dict], None], manager: PluginManager, mcp: McpManager
    ):
        self.on_event = on_event
        self.manager = manager
        self.mcp = mcp
        self.manager.bus.subscribe("announce", self._announce)
        self.manager.bus.subscribe("ask", self._send_text)
        self.plugins_loaded = False
        self.muted = False
        self.brain = None
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.runner: WorkerRunner | None = None
        self.run_task: asyncio.Task | None = None
        self.session: aiohttp.ClientSession | None = None
        self.gate: PushToTalkGate | None = None
        self.transcript_tap: EventTap | None = None
        self.turn: dict = {}

    def start(self, settings: dict, api_key: str):
        asyncio.run_coroutine_threadsafe(self._restart(settings, api_key), self.loop)

    def stop(self):
        asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop).result(timeout=10)

    def run(self, coroutine, timeout: float = 30):
        """Run a coroutine on the engine's loop (where the plugins live) and return its result."""
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout=timeout)

    def press(self):
        asyncio.run_coroutine_threadsafe(self._press(), self.loop)

    def set_muted(self, muted: bool):
        """Mute: the microphone audio is dropped completely, wake word included."""
        self.muted = muted
        asyncio.run_coroutine_threadsafe(self._apply_mute(), self.loop)

    async def _apply_mute(self):
        if not self.gate:
            return
        self.gate.muted = self.muted
        if self.muted and isinstance(self.gate, WakeWordGate) and self.gate.by_wake:
            await self.gate.end_wake_turn()
        elif self.muted:
            await self._release()

    def release(self):
        asyncio.run_coroutine_threadsafe(self._release(), self.loop)

    def send_text(self, text: str):
        """A typed question: handled exactly like a spoken one, from the transcript on."""
        asyncio.run_coroutine_threadsafe(self._send_text(text), self.loop)

    async def _restart(self, settings: dict, api_key: str):
        await self._stop()
        self.on_event({"type": "status", "value": "loading"})
        try:
            await self._start(settings, api_key)
        except Exception as error:  # noqa: BLE001
            logger.exception("Voice engine failed to start")
            self.on_event({"type": "error", "message": f"Voice engine failed to start: {error}"})
            return
        self.on_event({"type": "status", "value": "idle"})

    async def _start(self, settings: dict, api_key: str):
        if not self.plugins_loaded:
            await self.manager.load_all()
            await self.mcp.start_all()
            self.plugins_loaded = True
        self.session = aiohttp.ClientSession()
        transport = LocalAudioTransport(
            LocalAudioTransportParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                input_device_index=settings["input_device"],
            )
        )
        if settings["listen_mode"] == "wake_word":
            model = await asyncio.to_thread(load_wake_model)
            turn_model = await asyncio.to_thread(load_turn_model)
            self.gate = WakeWordGate(settings["gain"], model, turn_model,
                                     self._on_wake, self._after_turn, on_level=self._on_level)
        else:
            self.gate = PushToTalkGate(gain=settings["gain"], on_level=self._on_level)
        self.gate.muted = self.muted
        language = settings["language"]
        stt = await asyncio.to_thread(make_stt, settings["stt"], self.session, language)
        tts = await asyncio.to_thread(
            make_tts, language, settings["tts"], settings["kokoro_voice"]
        )
        await warm_up(tts)
        brain = self.brain = build_brain(
            self.manager, api_key, self._on_say, language, self.mcp, self._on_confirm
        )
        self.transcript_tap = EventTap((TranscriptionFrame,), self._on_transcript)
        pipeline = Pipeline([
            transport.input(),
            self.gate,
            EventTap((ErrorFrame,), self._on_error),
            stt,
            self.transcript_tap,
            brain.router,
            brain.user_aggregator,
            brain.llm,
            EventTap((LLMTextFrame, LLMFullResponseEndFrame), self._on_llm),
            tts,
            EventTap(
                (TTSAudioRawFrame, BotStartedSpeakingFrame, BotStoppedSpeakingFrame),
                self._on_audio,
            ),
            transport.output(),
            brain.assistant_aggregator,
        ])
        self.runner = WorkerRunner(handle_sigint=False)
        await self.runner.add_workers(PipelineWorker(pipeline, cancel_on_idle_timeout=False))
        self.run_task = asyncio.create_task(self.runner.run())

    async def shutdown(self):
        await self._stop()
        await self.manager.teardown_all()
        await self.mcp.stop_all()

    async def _stop(self):
        if self.runner:
            await self.runner.cancel()
            await self.run_task
        if self.session:
            await self.session.close()
        self.runner = self.run_task = self.session = self.gate = self.brain = None
        self.transcript_tap = None

    async def _press(self):
        if self.gate:
            self.on_event({"type": "status", "value": "listening"})
            await self.gate.press()

    async def _release(self):
        if not self.gate or not self.gate.held:
            return
        self._after_turn(await self.gate.release())

    async def _send_text(self, text: str):
        if not self.transcript_tap:
            self.on_event({"type": "error", "message": "Jarvis is still starting. Try again."})
            return
        self.turn = {}
        self.on_event({"type": "user", "text": text})
        self.on_event({"type": "status", "value": "thinking"})
        frame = TranscriptionFrame(text=text, user_id="", timestamp=str(time.time()),
                                   finalized=True)
        await self.transcript_tap.push_frame(ProposedUserStartedSpeakingFrame())
        await self.transcript_tap.push_frame(frame)
        await self.transcript_tap.push_frame(ProposedUserStoppedSpeakingFrame())

    def _after_turn(self, had_speech: bool):
        if not had_speech:
            self.on_event({"type": "status", "value": "idle"})
            return
        self.turn = {"released": self.gate.released_at}
        self.on_event({"type": "status", "value": "thinking"})
        asyncio.create_task(self._watch_for_transcript(self.turn))

    def _on_level(self, dbfs: float):
        self.on_event({"type": "level", "value": dbfs})

    def _on_wake(self):
        self.on_event({"type": "status", "value": "listening"})

    async def _watch_for_transcript(self, turn: dict):
        await asyncio.sleep(NO_TRANSCRIPT_TIMEOUT_SECS)
        if self.turn is turn and "stt" not in turn:
            self.on_event({"type": "status", "value": "idle"})
            self.on_event({"type": "error", "message": "Didn't catch that. Try again."})

    def _ms_since_release(self) -> int:
        return round((time.perf_counter() - self.turn["released"]) * 1000)

    def _on_error(self, frame: ErrorFrame):
        self.on_event({"type": "error", "message": str(frame.error)})

    def _on_transcript(self, frame: TranscriptionFrame):
        if self.turn and "stt" not in self.turn:
            self.turn["stt"] = self._ms_since_release()
        self.on_event({"type": "user", "text": frame.text.strip()})

    async def _announce(self, text: str):
        """A plugin wants Jarvis to speak on its own (a timer is done, a reminder is due)."""
        self._on_say(text)
        if self.brain:
            await self.brain.router.push_frame(TTSSpeakFrame(text, append_to_context=False))

    def _on_confirm(self, prompt: str | None):
        self.on_event({"type": "confirm", "prompt": prompt})

    def _on_say(self, text: str):
        self.on_event({"type": "assistant", "text": text})
        self.on_event({"type": "assistant_end"})

    def _on_llm(self, frame):
        if isinstance(frame, LLMTextFrame):
            if self.turn and "llm" not in self.turn:
                self.turn["llm"] = self._ms_since_release()
            self.on_event({"type": "assistant", "text": frame.text})
        else:
            self.on_event({"type": "assistant_end"})

    def _on_audio(self, frame):
        if isinstance(frame, TTSAudioRawFrame):
            if self.turn and "audio" not in self.turn and "stt" in self.turn:
                self.turn["audio"] = self._ms_since_release()
                self.on_event({"type": "latency", **{k: v for k, v in self.turn.items()
                                                      if k != "released"}})
        elif isinstance(frame, BotStartedSpeakingFrame):
            self.on_event({"type": "status", "value": "speaking"})
        elif not (self.gate and self.gate.held):
            self.on_event({"type": "status", "value": "idle"})
            if isinstance(self.gate, WakeWordGate):
                self.gate.open_follow_up()

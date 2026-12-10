"""Voice engine: the Pipecat pipeline, run in a background thread, reporting events to the UI.

Pipeline:
    mic -> PushToTalkGate -> STT -> user aggregator -> Haiku -> Piper -> speakers
                                                                     -> assistant aggregator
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
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from pipecat.turns.user_start.external_user_turn_start_strategy import (
    ExternalUserTurnStartStrategy,
)
from pipecat.turns.user_stop.external_user_turn_stop_strategy import ExternalUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner

from voice.push_to_talk import PushToTalkGate
from voice.speech import make_llm, make_tts
from voice.stt import make_stt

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
    speaking), user (transcript), assistant (streamed text), assistant_end, latency, error.
    """

    def __init__(self, on_event: Callable[[dict], None]):
        self.on_event = on_event
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.runner: WorkerRunner | None = None
        self.run_task: asyncio.Task | None = None
        self.session: aiohttp.ClientSession | None = None
        self.gate: PushToTalkGate | None = None
        self.turn: dict = {}

    def start(self, settings: dict, api_key: str):
        asyncio.run_coroutine_threadsafe(self._restart(settings, api_key), self.loop)

    def stop(self):
        asyncio.run_coroutine_threadsafe(self._stop(), self.loop).result(timeout=10)

    def press(self):
        asyncio.run_coroutine_threadsafe(self._press(), self.loop)

    def release(self):
        asyncio.run_coroutine_threadsafe(self._release(), self.loop)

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
        self.session = aiohttp.ClientSession()
        transport = LocalAudioTransport(
            LocalAudioTransportParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                input_device_index=settings["input_device"],
            )
        )
        self.gate = PushToTalkGate(gain=settings["gain"])
        stt = await asyncio.to_thread(make_stt, settings["stt"], self.session)
        tts = await asyncio.to_thread(make_tts)
        aggregators = LLMContextAggregatorPair(
            LLMContext(),
            user_params=LLMUserAggregatorParams(
                user_turn_strategies=UserTurnStrategies(
                    start=[ExternalUserTurnStartStrategy()],
                    stop=[ExternalUserTurnStopStrategy()],
                )
            ),
        )
        pipeline = Pipeline([
            transport.input(),
            self.gate,
            EventTap((ErrorFrame,), self._on_error),
            stt,
            EventTap((TranscriptionFrame,), self._on_transcript),
            aggregators.user(),
            make_llm(api_key),
            EventTap((LLMTextFrame, LLMFullResponseEndFrame), self._on_llm),
            tts,
            EventTap(
                (TTSAudioRawFrame, BotStartedSpeakingFrame, BotStoppedSpeakingFrame),
                self._on_audio,
            ),
            transport.output(),
            aggregators.assistant(),
        ])
        self.runner = WorkerRunner(handle_sigint=False)
        await self.runner.add_workers(PipelineWorker(pipeline, cancel_on_idle_timeout=False))
        self.run_task = asyncio.create_task(self.runner.run())

    async def _stop(self):
        if self.runner:
            await self.runner.cancel()
            await self.run_task
        if self.session:
            await self.session.close()
        self.runner = self.run_task = self.session = self.gate = None

    async def _press(self):
        if self.gate:
            self.on_event({"type": "status", "value": "listening"})
            await self.gate.press()

    async def _release(self):
        if not self.gate or not self.gate.held:
            return
        if not await self.gate.release():
            self.on_event({"type": "status", "value": "idle"})
            return
        self.turn = {"released": self.gate.released_at}
        self.on_event({"type": "status", "value": "thinking"})
        asyncio.create_task(self._watch_for_transcript(self.turn))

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
        else:
            self.on_event({"type": "status", "value": "idle"})

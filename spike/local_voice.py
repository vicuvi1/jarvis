"""Spike: smallest Pipecat voice loop.

Local mic -> Silero VAD -> STT (CPU) -> Claude Haiku -> Piper -> speakers.
Prints "end of speech -> first audio" for every turn and the average on exit.

    python spike/local_voice.py                 Moonshine base (CPU, ONNX) - default
    python spike/local_voice.py --stt whisper   Whisper base.en (int8, CPU)

Needs ANTHROPIC_API_KEY in the environment. Ctrl+C to stop.
"""
import argparse
import asyncio
import os
import statistics
import time

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import TTSAudioRawFrame, VADUserStoppedSpeakingFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.services.anthropic.llm import AnthropicLLMService
from pipecat.services.piper.tts import PiperTTSService
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import (
    SpeechTimeoutUserTurnStopStrategy,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner

SYSTEM_PROMPT = (
    "You are Jarvis, a voice assistant. Answer in one or two short spoken sentences. "
    "No markdown, no lists."
)
VAD_STOP_SECS = 0.3


class LatencyProbe(FrameProcessor):
    """Measures time from the user's real end of speech to the first TTS audio frame.

    Silero only reports "stopped" after VAD_STOP_SECS of silence, so the real end of
    speech is that much earlier.
    """

    def __init__(self):
        super().__init__()
        self.speech_ended_at = None
        self.results = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, VADUserStoppedSpeakingFrame):
            self.speech_ended_at = time.perf_counter() - VAD_STOP_SECS
        elif isinstance(frame, TTSAudioRawFrame) and self.speech_ended_at is not None:
            ms = (time.perf_counter() - self.speech_ended_at) * 1000
            self.speech_ended_at = None
            self.results.append(ms)
            print(f">>> end of speech -> first audio: {ms:.0f} ms")
        await self.push_frame(frame, direction)


def make_stt(name: str):
    if name == "moonshine":
        from pipecat.services.moonshine.stt import MoonshineSTTService

        return MoonshineSTTService(settings=MoonshineSTTService.Settings(model="base"))
    return WhisperSTTService(
        device="cpu", compute_type="int8", settings=WhisperSTTService.Settings(model="base.en")
    )


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stt", default="moonshine", choices=["moonshine", "whisper"])
    args = parser.parse_args()

    transport = LocalAudioTransport(
        LocalAudioTransportParams(audio_in_enabled=True, audio_out_enabled=True)
    )
    llm = AnthropicLLMService(
        api_key=os.environ["ANTHROPIC_API_KEY"],
        settings=AnthropicLLMService.Settings(model="claude-haiku-5-5"),
    )
    tts = PiperTTSService(settings=PiperTTSService.Settings(voice="en_US-lessac-medium"))

    context = LLMContext([{"role": "system", "content": SYSTEM_PROMPT}])
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=VAD_STOP_SECS)),
            user_turn_strategies=UserTurnStrategies(
                stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.0)]
            ),
        ),
    )
    probe = LatencyProbe()

    pipeline = Pipeline([
        transport.input(),
        make_stt(args.stt),
        aggregators.user(),
        llm,
        tts,
        probe,
        transport.output(),
        aggregators.assistant(),
    ])
    worker = PipelineWorker(pipeline, cancel_on_idle_timeout=False)
    runner = WorkerRunner(handle_sigint=True)
    await runner.add_workers(worker)
    print(f"Listening (STT: {args.stt})... ask a question. Ctrl+C to stop.")
    try:
        await runner.run()
    finally:
        if probe.results:
            avg = statistics.mean(probe.results)
            print(f"\nTurns: {len(probe.results)}  average end of speech -> first audio: {avg:.0f} ms")


if __name__ == "__main__":
    asyncio.run(main())

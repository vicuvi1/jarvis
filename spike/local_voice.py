"""Spike: smallest Pipecat voice loop.

Local mic -> Silero VAD -> STT (CPU) -> Claude Haiku -> Piper -> speakers.
Prints "end of speech -> first audio" for every turn and the average on exit.

    python spike/local_voice.py                     Moonshine, voice prompt, clause chunking
    python spike/local_voice.py --stt whisper       Whisper base.en (int8, CPU)
    python spike/local_voice.py --vad-stop 0.2      VAD silence before end of turn (default 0.3)
    python spike/local_voice.py --chunking sentence TTS chunking: clause (default) or sentence
    python spike/local_voice.py --debug             show Pipecat's DEBUG logs

Needs ANTHROPIC_API_KEY in the environment. Ctrl+C to stop.
"""
import argparse
import asyncio
import statistics
import time

import voice_common
from pipecat.frames.frames import (
    LLMFullResponseEndFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams
from pipecat.workers.runner import WorkerRunner


class TranscriptPrinter(FrameProcessor):
    """Prints what the user said. Sits before the user aggregator, which consumes transcripts."""

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            print(f"You:    {frame.text.strip()}")
        await self.push_frame(frame, direction)


class LatencyProbe(FrameProcessor):
    """Measures time from the user's real end of speech to the first TTS audio frame.

    Silero only reports "stopped" after vad_stop_secs of silence, so the real end of
    speech is that much earlier.
    """

    def __init__(self, vad_stop_secs: float):
        super().__init__()
        self.vad_stop_secs = vad_stop_secs
        self.speech_ended_at = None
        self.results = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, VADUserStoppedSpeakingFrame):
            self.speech_ended_at = time.perf_counter() - self.vad_stop_secs
        elif isinstance(frame, TTSAudioRawFrame) and self.speech_ended_at is not None:
            ms = (time.perf_counter() - self.speech_ended_at) * 1000
            self.speech_ended_at = None
            self.results.append(ms)
            print(f"        >>> end of speech -> first audio: {ms:.0f} ms")
        await self.push_frame(frame, direction)


class ReplyPrinter(FrameProcessor):
    """Prints Haiku's reply as it streams."""

    def __init__(self):
        super().__init__()
        self.started = False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMTextFrame):
            if not self.started:
                print("Jarvis: ", end="")
                self.started = True
            print(frame.text, end="", flush=True)
        elif isinstance(frame, LLMFullResponseEndFrame) and self.started:
            print()
            self.started = False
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
    parser.add_argument("--vad-stop", type=float, default=voice_common.DEFAULT_VAD_STOP_SECS)
    parser.add_argument("--chunking", default="clause", choices=["clause", "sentence"])
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    voice_common.setup_logging(args.debug)

    transport = LocalAudioTransport(
        LocalAudioTransportParams(audio_in_enabled=True, audio_out_enabled=True)
    )
    context = LLMContext([{"role": "system", "content": voice_common.VOICE_SYSTEM_PROMPT}])
    aggregators = LLMContextAggregatorPair(
        context, user_params=voice_common.make_user_params(args.vad_stop)
    )
    probe = LatencyProbe(args.vad_stop)

    pipeline = Pipeline([
        transport.input(),
        make_stt(args.stt),
        TranscriptPrinter(),
        aggregators.user(),
        voice_common.make_llm(),
        ReplyPrinter(),
        voice_common.make_tts("en_US-lessac-medium", args.chunking),
        probe,
        transport.output(),
        aggregators.assistant(),
    ])
    worker = PipelineWorker(pipeline, cancel_on_idle_timeout=False)
    runner = WorkerRunner(handle_sigint=True)
    await runner.add_workers(worker)
    print(f"Listening (STT {args.stt}, VAD stop {args.vad_stop} s, chunking {args.chunking})... "
          "ask a question. Ctrl+C to stop.")
    try:
        await runner.run()
    finally:
        if probe.results:
            avg = statistics.mean(probe.results)
            print(f"\nTurns: {len(probe.results)}  average end of speech -> first audio: {avg:.0f} ms")


if __name__ == "__main__":
    asyncio.run(main())

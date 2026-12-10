"""Spike benchmark: same pipeline as local_voice.py, but fed from WAV files instead of a mic.

Generates 10 spoken questions with a Piper voice, streams each one into the pipeline in real
time (20 ms chunks, then silence), and measures true end of speech -> first TTS audio frame.

    python spike/bench.py                    full pipeline (needs ANTHROPIC_API_KEY)
    python spike/bench.py --no-llm           no API key: measures the local legs only
                                             (VAD + STT in Pipecat, then Piper first audio)
    python spike/bench.py --stt moonshine    STT choice: moonshine (default), moonshine-small,
                                             whisper, whisper-tiny
"""
import argparse
import asyncio
import os
import statistics
import time
from pathlib import Path

import numpy as np

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    EndFrame,
    InputAudioRawFrame,
    StartFrame,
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
from pipecat.services.piper.tts import PiperTTSService
from pipecat.services.whisper.stt import WhisperSTTService
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import (
    SpeechTimeoutUserTurnStopStrategy,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner

QUESTIONS = [
    "What is the capital of Australia?",
    "How many minutes are in a day?",
    "Give me a quick tip for sleeping better.",
    "What is the boiling point of water in Fahrenheit?",
    "Who wrote Romeo and Juliet?",
    "How far away is the moon?",
    "What should I cook for dinner tonight?",
    "Why is the sky blue?",
    "Convert ten kilometers to miles.",
    "Tell me a fun fact about octopuses.",
]
# Typical first spoken sentence of an answer, used for the Piper leg in --no-llm mode.
FIRST_SENTENCES = [
    "The capital of Australia is Canberra.",
    "There are one thousand four hundred and forty minutes in a day.",
    "Try to go to bed at the same time every night.",
    "Water boils at two hundred and twelve degrees Fahrenheit.",
    "Romeo and Juliet was written by William Shakespeare.",
    "The moon is about three hundred and eighty four thousand kilometers away.",
    "How about a quick vegetable stir fry with rice?",
    "Sunlight scatters off air molecules, and blue light scatters the most.",
    "Ten kilometers is about six point two miles.",
    "Octopuses have three hearts and blue blood.",
]
SAMPLE_RATE = 16000
CHUNK_MS = 20
VAD_STOP_SECS = 0.3
MODELS_DIR = Path(__file__).parent / "models"
QUESTION_VOICE = "en_US-ryan-medium"
ANSWER_VOICE = "en_US-lessac-medium"


def make_question_audio() -> list[np.ndarray]:
    """Synthesize the questions with Piper and return 16 kHz int16 arrays."""
    from piper import PiperVoice
    from piper.download_voices import download_voice

    MODELS_DIR.mkdir(exist_ok=True)
    if not (MODELS_DIR / f"{QUESTION_VOICE}.onnx").exists():
        download_voice(QUESTION_VOICE, MODELS_DIR)
    voice = PiperVoice.load(MODELS_DIR / f"{QUESTION_VOICE}.onnx")
    clips = []
    for text in QUESTIONS:
        audio = np.concatenate([c.audio_int16_array for c in voice.synthesize(text)])
        src_rate = voice.config.sample_rate
        n = int(len(audio) * SAMPLE_RATE / src_rate)
        resampled = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio)
        clips.append(resampled.astype(np.int16))
    return clips


class WavSource(FrameProcessor):
    """Stands in for the mic: streams each clip in real time, waits for the reply, repeats."""

    def __init__(self, clips, probe):
        super().__init__()
        self.clips = clips
        self.probe = probe

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            asyncio.create_task(self.play_all())

    async def push_audio(self, samples: np.ndarray):
        step = SAMPLE_RATE * CHUNK_MS // 1000
        start = time.perf_counter()
        for i in range(0, len(samples), step):
            chunk = samples[i : i + step].tobytes()
            await self.push_frame(InputAudioRawFrame(audio=chunk, sample_rate=SAMPLE_RATE, num_channels=1))
            target = start + (i + step) / SAMPLE_RATE
            await asyncio.sleep(max(0, target - time.perf_counter()))

    async def play_all(self):
        silence = np.zeros(SAMPLE_RATE, dtype=np.int16)
        await self.push_audio(silence)
        for clip in self.clips:
            self.probe.arm()
            await self.push_audio(clip)
            self.probe.speech_ended_at = time.perf_counter()
            while not self.probe.done.is_set():
                await self.push_audio(silence[: SAMPLE_RATE // 10])
            await self.push_audio(silence)
        await self.task.queue_frame(EndFrame())


class Probe(FrameProcessor):
    """Records end of speech -> first frame of the watched type."""

    def __init__(self, watch):
        super().__init__()
        self.watch = watch
        self.results = []
        self.texts = []
        self.done = asyncio.Event()
        self.speech_ended_at = None

    def arm(self):
        self.done.clear()
        self.speech_ended_at = None

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            self.texts.append(frame.text)
        if isinstance(frame, self.watch) and self.speech_ended_at and not self.done.is_set():
            self.results.append((time.perf_counter() - self.speech_ended_at) * 1000)
            self.done.set()
        await self.push_frame(frame, direction)


def user_aggregator_params():
    return LLMUserAggregatorParams(
        vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=VAD_STOP_SECS)),
        user_turn_strategies=UserTurnStrategies(
            stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.0)]
        ),
    )


def make_stt(name: str):
    if name.startswith("moonshine"):
        from pipecat.services.moonshine.stt import MoonshineSTTService

        model = "small-streaming" if name == "moonshine-small" else "base"
        return MoonshineSTTService(settings=MoonshineSTTService.Settings(model=model))
    model = "tiny.en" if name == "whisper-tiny" else "base.en"
    return WhisperSTTService(
        device="cpu", compute_type="int8", settings=WhisperSTTService.Settings(model=model)
    )


async def run(pipeline_items, source):
    worker = PipelineWorker(Pipeline(pipeline_items))
    source.task = worker
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await runner.run()


async def run_full(clips, stt_name):
    from pipecat.services.anthropic.llm import AnthropicLLMService

    llm = AnthropicLLMService(
        api_key=os.environ["ANTHROPIC_API_KEY"],
        settings=AnthropicLLMService.Settings(model="claude-haiku-5-5"),
    )
    tts = PiperTTSService(settings=PiperTTSService.Settings(voice=ANSWER_VOICE), download_dir=MODELS_DIR)
    context = LLMContext([{"role": "system", "content": "You are Jarvis, a voice assistant. "
                           "Answer in one or two short spoken sentences. No markdown."}])
    agg = LLMContextAggregatorPair(context, user_params=user_aggregator_params())
    probe = Probe(TTSAudioRawFrame)
    source = WavSource(clips, probe)
    await run([source, make_stt(stt_name), agg.user(), llm, tts, probe, agg.assistant()], source)
    return probe


async def run_stt_leg(clips, stt_name):
    context = LLMContext()
    agg = LLMContextAggregatorPair(context, user_params=user_aggregator_params())
    probe = Probe(TranscriptionFrame)
    source = WavSource(clips, probe)
    await run([source, make_stt(stt_name), probe, agg.user()], source)
    return probe


def piper_first_audio_ms() -> list[float]:
    from piper import PiperVoice
    from piper.download_voices import download_voice

    if not (MODELS_DIR / f"{ANSWER_VOICE}.onnx").exists():
        download_voice(ANSWER_VOICE, MODELS_DIR)
    voice = PiperVoice.load(MODELS_DIR / f"{ANSWER_VOICE}.onnx")
    next(iter(voice.synthesize("Warm up.")))
    results = []
    for text in FIRST_SENTENCES:
        start = time.perf_counter()
        next(iter(voice.synthesize(text)))
        results.append((time.perf_counter() - start) * 1000)
    return results


def report(name, values):
    print(f"{name:<38} avg {statistics.mean(values):6.0f} ms   "
          f"min {min(values):5.0f}   max {max(values):5.0f}")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--stt", default="moonshine",
                        choices=["moonshine", "moonshine-small", "whisper", "whisper-tiny"])
    args = parser.parse_args()

    clips = make_question_audio()
    if args.no_llm:
        probe = await run_stt_leg(clips, args.stt)
        tts_ms = piper_first_audio_ms()
        print("\nTranscripts:", *probe.texts, sep="\n  ")
        print(f"\nSTT: {args.stt}")
        report("end of speech -> transcript (VAD+STT)", probe.results)
        report("Piper first audio (first sentence)", tts_ms)
    else:
        probe = await run_full(clips, args.stt)
        print("\nTranscripts:", *probe.texts, sep="\n  ")
        print()
        report("end of speech -> first audio", probe.results)
    print(f"turns measured: {len(probe.results)}/{len(clips)}")


if __name__ == "__main__":
    asyncio.run(main())

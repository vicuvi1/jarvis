"""Spike benchmark: same pipeline as local_voice.py, but fed from WAV files instead of a mic.

Generates 10 spoken questions with a Piper voice, streams each one into the pipeline in real
time (20 ms chunks, then silence), and measures from the true end of speech to: transcript,
Haiku's first token, and first TTS audio.

    python spike/bench.py                   optimized: voice prompt, clause chunking, caching
    python spike/bench.py --baseline        original spike settings, for before/after
    python spike/bench.py --vad-stop 0.2    VAD silence before end of turn (default 0.3 s)
    python spike/bench.py --chunking sentence   TTS chunking: clause (default) or sentence
    python spike/bench.py --no-llm          no API key: local legs only (VAD + STT, Piper)
    python spike/bench.py --stt whisper     moonshine (default), moonshine-small, whisper,
                                            whisper-tiny
    python spike/bench.py --debug           show Pipecat's DEBUG logs
"""
import argparse
import asyncio
import statistics
import time
from pathlib import Path

import numpy as np

import voice_common
from pipecat.frames.frames import (
    EndFrame,
    InputAudioRawFrame,
    LLMTextFrame,
    StartFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.services.whisper.stt import WhisperSTTService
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
# Long first sentences, as the old prompt produced them. Used for the Piper leg in --no-llm.
FIRST_SENTENCES = [
    "The capital of Australia is Canberra, not Sydney as many people think.",
    "There are one thousand four hundred and forty minutes in a day.",
    "Try to go to bed and wake up at the same time every day, even on weekends.",
    "Water boils at two hundred and twelve degrees Fahrenheit at sea level.",
    "Romeo and Juliet was written by William Shakespeare in the early fifteen nineties.",
    "The moon is about three hundred and eighty four thousand kilometers away from Earth.",
    "How about a quick vegetable stir fry with rice, garlic and a little soy sauce?",
    "Sunlight scatters off air molecules, and blue light scatters the most.",
    "Ten kilometers is about six point two miles, a typical distance for a road race.",
    "Octopuses have three hearts, blue blood and can change color in a fraction of a second.",
]
OLD_SYSTEM_PROMPT = (
    "You are Jarvis, a voice assistant. Answer in one or two short spoken sentences. No markdown."
)
SAMPLE_RATE = 16000
CHUNK_MS = 20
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


class Timeline:
    """Per-turn timestamps, measured from the true end of speech."""

    def __init__(self, final_stage: str):
        self.final_stage = final_stage
        self.turns = []
        self.done = asyncio.Event()
        self.speech_ended_at = None

    def start_turn(self):
        self.done.clear()
        self.speech_ended_at = None
        self.turns.append({"transcript": "", "reply": "", "ms": {}})

    def mark(self, stage: str):
        if self.speech_ended_at is None or not self.turns:
            return
        times = self.turns[-1]["ms"]
        if stage not in times:
            times[stage] = (time.perf_counter() - self.speech_ended_at) * 1000
        if stage == self.final_stage:
            self.done.set()

    def values(self, stage: str) -> list[float]:
        return [t["ms"][stage] for t in self.turns if stage in t["ms"]]


class StageProbe(FrameProcessor):
    """Marks a stage in the timeline when a frame of the watched type passes."""

    def __init__(self, timeline: Timeline, stage: str, watch):
        super().__init__()
        self.timeline = timeline
        self.stage = stage
        self.watch = watch

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, self.watch):
            self.timeline.mark(self.stage)
            turn = self.timeline.turns[-1] if self.timeline.turns else None
            if turn is not None and isinstance(frame, TranscriptionFrame):
                turn["transcript"] += frame.text
            if turn is not None and isinstance(frame, LLMTextFrame):
                turn["reply"] += frame.text
        await self.push_frame(frame, direction)


class WavSource(FrameProcessor):
    """Stands in for the mic: streams each clip in real time, waits for the reply, repeats."""

    def __init__(self, clips, timeline: Timeline):
        super().__init__()
        self.clips = clips
        self.timeline = timeline
        self.worker = None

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
            self.timeline.start_turn()
            await self.push_audio(clip)
            self.timeline.speech_ended_at = time.perf_counter()
            waited = 0.0
            while not self.timeline.done.is_set() and waited < 15:
                await self.push_audio(silence[: SAMPLE_RATE // 10])
                waited += 0.1
            await self.push_audio(silence)
        await self.worker.queue_frame(EndFrame())


def make_stt(name: str):
    if name.startswith("moonshine"):
        from pipecat.services.moonshine.stt import MoonshineSTTService

        model = "small-streaming" if name == "moonshine-small" else "base"
        return MoonshineSTTService(settings=MoonshineSTTService.Settings(model=model))
    model = "tiny.en" if name == "whisper-tiny" else "base.en"
    return WhisperSTTService(
        device="cpu", compute_type="int8", settings=WhisperSTTService.Settings(model=model)
    )


async def run(pipeline_items, source: WavSource):
    worker = PipelineWorker(Pipeline(pipeline_items))
    source.worker = worker
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await runner.run()


async def run_full(clips, args) -> Timeline:
    timeline = Timeline(final_stage="first audio")
    prompt = OLD_SYSTEM_PROMPT if args.baseline else voice_common.VOICE_SYSTEM_PROMPT
    context = LLMContext([{"role": "system", "content": prompt}])
    agg = LLMContextAggregatorPair(context, user_params=voice_common.make_user_params(args.vad_stop))
    source = WavSource(clips, timeline)
    await run([
        source,
        make_stt(args.stt),
        StageProbe(timeline, "transcript", TranscriptionFrame),
        agg.user(),
        voice_common.make_llm(),
        StageProbe(timeline, "LLM first token", LLMTextFrame),
        voice_common.make_tts(ANSWER_VOICE, args.chunking, download_dir=MODELS_DIR),
        StageProbe(timeline, "first audio", TTSAudioRawFrame),
        agg.assistant(),
    ], source)
    return timeline


async def run_stt_leg(clips, args) -> Timeline:
    timeline = Timeline(final_stage="transcript")
    agg = LLMContextAggregatorPair(LLMContext(), user_params=voice_common.make_user_params(args.vad_stop))
    source = WavSource(clips, timeline)
    await run([
        source,
        make_stt(args.stt),
        StageProbe(timeline, "transcript", TranscriptionFrame),
        agg.user(),
    ], source)
    return timeline


async def first_chunk(text: str, chunking: str) -> str:
    """The first piece of `text` that TTS would receive, with the given chunking."""
    if chunking == "sentence":
        aggregator = voice_common.SimpleTextAggregator()
    else:
        aggregator = voice_common.FirstClauseAggregator()
    async for aggregation in aggregator.aggregate(text + " Next sentence. "):
        return aggregation.text
    return text


async def piper_first_audio(chunking: str) -> tuple[list[float], list[str]]:
    from piper import PiperVoice
    from piper.download_voices import download_voice

    if not (MODELS_DIR / f"{ANSWER_VOICE}.onnx").exists():
        download_voice(ANSWER_VOICE, MODELS_DIR)
    voice = PiperVoice.load(MODELS_DIR / f"{ANSWER_VOICE}.onnx")
    next(iter(voice.synthesize("Warm up.")))
    times, chunks = [], []
    for text in FIRST_SENTENCES:
        chunk = await first_chunk(text, chunking)
        start = time.perf_counter()
        next(iter(voice.synthesize(chunk)))
        times.append((time.perf_counter() - start) * 1000)
        chunks.append(chunk)
    return times, chunks


def report(name: str, values: list[float]):
    if values:
        print(f"  {name:<34} avg {statistics.mean(values):6.0f} ms   "
              f"min {min(values):5.0f}   max {max(values):5.0f}   (n={len(values)})")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm", action="store_true")
    parser.add_argument("--baseline", action="store_true",
                        help="original spike settings: old prompt, sentence chunking, 0.3 s VAD")
    parser.add_argument("--stt", default="moonshine",
                        choices=["moonshine", "moonshine-small", "whisper", "whisper-tiny"])
    parser.add_argument("--vad-stop", type=float, default=voice_common.DEFAULT_VAD_STOP_SECS)
    parser.add_argument("--chunking", default="clause", choices=["clause", "sentence"])
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    if args.baseline:
        args.chunking, args.vad_stop = "sentence", voice_common.DEFAULT_VAD_STOP_SECS
    voice_common.setup_logging(args.debug)

    clips = make_question_audio()
    timeline = await (run_stt_leg(clips, args) if args.no_llm else run_full(clips, args))

    print("\nTranscripts" + ("" if args.no_llm else " -> replies") + ":")
    for turn in timeline.turns:
        line = f"  {turn['transcript'].strip()!r}"
        if not args.no_llm:
            line += f"\n      -> {turn['reply'].strip()!r}"
        print(line)

    mode = "baseline" if args.baseline else "optimized"
    print(f"\nSTT {args.stt}, VAD stop {args.vad_stop:.1f} s, chunking {args.chunking}"
          + ("" if args.no_llm else f", {mode}") + ":")
    report("end of speech -> transcript", timeline.values("transcript"))
    if args.no_llm:
        times, chunks = await piper_first_audio(args.chunking)
        report("Piper first audio of first chunk", times)
        print("  first chunks sent to Piper:", *chunks, sep="\n    ")
    else:
        report("end of speech -> LLM first token", timeline.values("LLM first token"))
        report("end of speech -> first audio", timeline.values("first audio"))
    print(f"  turns completed: {len(timeline.values(timeline.final_stage))}/{len(clips)}")


if __name__ == "__main__":
    asyncio.run(main())

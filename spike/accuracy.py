"""Compare STT options on your own recordings (made with record.py).

Prints word error rate (WER), words invented on the silence clip, and average
transcription time per option. Uses the same Pipecat STT services the app will use.

    python spike/accuracy.py                 all options (Deepgram only if DEEPGRAM_API_KEY is set)
    python spike/accuracy.py --gain 12       boost every clip by 12 dB first
    python spike/accuracy.py --gain auto     boost each clip so its loudest sample is at -3 dBFS
    python spike/accuracy.py --only moonshine-base whisper-small.en
    python spike/accuracy.py --details       print every transcript
    python spike/accuracy.py --threads 8     CPU threads for the "-fast" Whisper options

"-fast" Whisper options use greedy decoding (beam size 1) and --threads CPU threads; the plain
Whisper options use Pipecat's defaults (beam size 5, 4 threads).
    python spike/accuracy.py --dir other/folder

WER = (substituted + deleted + inserted words) / words in the phrases, after lowercasing,
removing punctuation and writing digits as words ("10" = "ten"). Lower is better.
"""
import argparse
import asyncio
import functools
import os
import re
import statistics
import time
from pathlib import Path

import aiohttp
import numpy as np
import voice_common
from audio_utils import (
    VOICE_DIR,
    apply_gain,
    audio_level,
    auto_gain_db,
    format_level,
    level_advice,
    load_manifest,
    load_wav,
)
from num2words import num2words
from pipecat.frames.frames import ErrorFrame, TranscriptionFrame

OPTIONS = [
    "moonshine-base",
    "moonshine-small",
    "whisper-base.en",
    "whisper-small.en",
    "whisper-base.en-fast",
    "whisper-small.en-fast",
    "whisper-distil-small.en-fast",
    "whisper-distil-medium.en-fast",
    "whisper-large-v3-turbo-fast",
    "parakeet-tdt-v2-int8",
    "parakeet-tdt-v2",
    "deepgram",
]
WHISPER_MODELS = {
    "distil-small.en": "Systran/faster-distil-whisper-small.en",
    "distil-medium.en": "Systran/faster-distil-whisper-medium.en",
    "large-v3-turbo": "deepdml/faster-whisper-large-v3-turbo-ct2",
}
FAST_THREADS = 8


def tuned_whisper(model: str, threads: int):
    """Pipecat's Whisper with greedy decoding and our own CPU thread count."""
    from faster_whisper import WhisperModel
    from pipecat.services.whisper.stt import WhisperSTTService

    class TunedWhisperSTTService(WhisperSTTService):
        def _load(self):
            whisper = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=threads)
            whisper.transcribe = functools.partial(whisper.transcribe, beam_size=1)
            self._model = whisper

    return TunedWhisperSTTService(settings=WhisperSTTService.Settings(model=model))


class ParakeetSTT:
    """NVIDIA Parakeet TDT 0.6B (English) on CPU via onnx-asr, with the same run_stt() as Pipecat."""

    def __init__(self, quantization: str | None):
        import onnx_asr

        self.model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v2", quantization=quantization)

    async def run_stt(self, audio: bytes):
        waveform = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768
        text = await asyncio.to_thread(self.model.recognize, waveform, sample_rate=16000)
        yield TranscriptionFrame(text=text, user_id="", timestamp="")


def make_stt(option: str, session: aiohttp.ClientSession, threads: int):
    if option.startswith("parakeet"):
        return ParakeetSTT("int8" if option.endswith("-int8") else None)
    if option.startswith("moonshine"):
        from pipecat.services.moonshine.stt import MoonshineSTTService

        model = "small-streaming" if option == "moonshine-small" else "base"
        return MoonshineSTTService(settings=MoonshineSTTService.Settings(model=model))
    if option.startswith("whisper") and option.endswith("-fast"):
        model = option.removeprefix("whisper-").removesuffix("-fast")
        return tuned_whisper(WHISPER_MODELS.get(model, model), threads)
    if option.startswith("whisper"):
        from pipecat.services.whisper.stt import WhisperSTTService

        model = option.removeprefix("whisper-")
        return WhisperSTTService(
            device="cpu", compute_type="int8", settings=WhisperSTTService.Settings(model=model)
        )
    from pipecat.services.deepgram.stt import DeepgramSegmentedSTTService

    return DeepgramSegmentedSTTService(api_key=os.environ["DEEPGRAM_API_KEY"], aiohttp_session=session)


async def transcribe(stt, samples) -> str:
    texts = []
    async for frame in stt.run_stt(samples.tobytes()):
        if isinstance(frame, TranscriptionFrame):
            texts.append(frame.text)
        elif isinstance(frame, ErrorFrame):
            raise RuntimeError(frame.error)  # noqa: TRY004  the recognizer returned an error frame
    return " ".join(texts).strip()


def normalize(text: str) -> list[str]:
    text = text.lower().replace("'", "").replace("-", " ")
    text = re.sub(r"\d+", lambda m: " " + num2words(int(m.group())) + " ", text)
    text = re.sub(r"[^a-z ]", " ", text.replace("-", " "))
    return text.split()


def word_errors(reference: list[str], hypothesis: list[str]) -> int:
    """Word-level edit distance (substitutions + deletions + insertions)."""
    previous = list(range(len(hypothesis) + 1))
    for i, ref_word in enumerate(reference, start=1):
        current = [i]
        for j, hyp_word in enumerate(hypothesis, start=1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + (ref_word != hyp_word),
            ))
        previous = current
    return previous[-1]


def load_clips(folder: Path, gain: str | None) -> list[dict]:
    clips = []
    for item in load_manifest(folder):
        samples = load_wav(folder / item["file"])
        gain_db = 0.0
        if gain == "auto":
            gain_db = auto_gain_db(samples) if item["text"] else 0.0
        elif gain is not None:
            gain_db = float(gain)
        clips.append({**item, "samples": apply_gain(samples, gain_db), "gain_db": gain_db})
    return clips


def print_levels(clips: list[dict]):
    speech = [c for c in clips if c["text"]]
    print("Input level (after gain):")
    for clip in speech:
        level = audio_level(clip["samples"])
        print(f"  {clip['file']}  gain {clip['gain_db']:+5.1f} dB  {format_level(level)}  "
              f"-> {level_advice(level)}")
    avg = {key: statistics.mean(audio_level(c["samples"])[key] for c in speech)
           for key in ("speech", "noise", "snr", "peak")}
    print(f"  average   {format_level(avg)}  -> {level_advice(avg)}\n")


async def run_option(option: str, clips: list[dict], session, threads: int) -> dict:
    stt = make_stt(option, session, threads)
    await transcribe(stt, clips[0]["samples"])
    ref_words = errors = invented = 0
    times, transcripts = [], []
    for clip in clips:
        start = time.perf_counter()
        text = await transcribe(stt, clip["samples"])
        times.append((time.perf_counter() - start) * 1000)
        transcripts.append(text)
        reference, hypothesis = normalize(clip["text"]), normalize(text)
        if clip["text"]:
            ref_words += len(reference)
            errors += word_errors(reference, hypothesis)
        else:
            invented += len(hypothesis)
    return {
        "wer": errors / ref_words * 100 if ref_words else 0.0,
        "invented": invented,
        "avg_ms": statistics.mean(times),
        "max_ms": max(times),
        "transcripts": transcripts,
    }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", type=Path, default=VOICE_DIR)
    parser.add_argument("--gain", default=None, help='dB to add to every clip, or "auto"')
    parser.add_argument("--only", nargs="+", choices=OPTIONS)
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--threads", type=int, default=FAST_THREADS)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    voice_common.setup_logging(args.debug)

    clips = load_clips(args.dir, args.gain)
    print_levels(clips)

    options = args.only or OPTIONS
    if "deepgram" in options and not os.environ.get("DEEPGRAM_API_KEY"):
        print("Skipping deepgram: DEEPGRAM_API_KEY is not set.\n")
        options = [o for o in options if o != "deepgram"]

    results = {}
    async with aiohttp.ClientSession() as session:
        for option in options:
            print(f"Running {option}...", flush=True)
            try:
                results[option] = await run_option(option, clips, session, args.threads)
            except (RuntimeError, OSError, ValueError, ImportError, KeyError) as error:
                print(f"  {option} failed: {error}")

    if args.details:
        for i, clip in enumerate(clips):
            print(f"\n{clip['file']}  {clip['text'] or '(silence)'!r}")
            for option, result in results.items():
                print(f"  {option:<17} {result['transcripts'][i]!r}")

    has_silence = any(not c["text"] for c in clips)
    print(f"\n{len([c for c in clips if c['text']])} phrases, gain: {args.gain or 'none'}")
    print(f"  {'option':<17} {'WER':>6}  {'silence words':>13}  {'avg ms':>7}  {'max ms':>7}")
    for option, r in sorted(results.items(), key=lambda item: item[1]["wer"]):
        silence = str(r["invented"]) if has_silence else "-"
        print(f"  {option:<17} {r['wer']:5.1f}%  {silence:>13}  {r['avg_ms']:7.0f}  {r['max_ms']:7.0f}")
    print("\nms = transcription time per clip on this PC (no VAD wait). Deepgram includes the network.")


if __name__ == "__main__":
    asyncio.run(main())

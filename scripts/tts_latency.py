"""Speak one English and one Romanian sentence with each voice engine and print the time to
first audio.

    .venv\\Scripts\\python.exe scripts\\tts_latency.py            (3 runs each, plays the first)
    .venv\\Scripts\\python.exe scripts\\tts_latency.py --quiet    (measure only)

Kokoro has no Romanian voice, so the local Romanian line is Piper (as in the app).
"""
import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import sounddevice
from pipecat.frames.frames import TTSAudioRawFrame

from voice.edge import SAMPLE_RATE, EdgeVoice
from voice.speech import make_tts, warm_up

SENTENCES = {
    "en": "Good evening, sir. It's twelve degrees and dry outside.",
    "ro": "Bună seara. Afară sunt douăsprezece grade și nu plouă.",
}
EDGE_VOICES = {"en": "en-GB-RyanNeural", "ro": "ro-RO-EmilNeural"}


async def timed(pieces):
    """Seconds to the first piece of audio, and all of it as (pcm bytes, sample rate)."""
    start = time.perf_counter()
    first, audio, rate = None, [], SAMPLE_RATE
    async for piece in pieces:
        if isinstance(piece, TTSAudioRawFrame):
            piece, rate = piece.audio, piece.sample_rate
        if not isinstance(piece, bytes):
            continue
        first = first if first is not None else time.perf_counter() - start
        audio.append(piece)
    return first, b"".join(audio), rate


def play(pcm: bytes, rate: int):
    sounddevice.play(np.frombuffer(pcm, dtype=np.int16), rate, blocking=True)


async def main(runs: int, quiet: bool):
    local = {}
    for language in SENTENCES:
        start = time.perf_counter()
        local[language] = make_tts(language, "natural", "bm_george_fable")
        await warm_up(local[language])
        name = "Kokoro" if language == "en" else "Piper"
        print(f"{name} ({language}) loaded in {time.perf_counter() - start:.2f} s")

    print(f"\n{'engine':<22}{'lang':<6}{'first audio (each run)':<34}median")
    for language, text in SENTENCES.items():
        engines = {
            f"edge-tts {EDGE_VOICES[language].split('-')[2]}":
                lambda language=language, text=text: EdgeVoice(EDGE_VOICES[language]).stream(text),
            "Kokoro" if language == "en" else "Piper (no Kokoro ro)":
                lambda language=language, text=text: local[language].run_tts(text, f"test-{time.time()}"),
        }
        for name, speak in engines.items():
            times = []
            for run in range(runs):
                try:
                    first, pcm, rate = await timed(speak())
                except Exception as error:  # noqa: BLE001
                    print(f"{name:<22}{language:<6}failed: {error!r}")
                    break
                times.append(first)
                if run == 0 and not quiet:
                    play(pcm, rate)
            if times:
                shown = ", ".join(f"{t * 1000:.0f}" for t in times) + " ms"
                print(f"{name:<22}{language:<6}{shown:<34}{statistics.median(times) * 1000:.0f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--quiet", action="store_true", help="measure without playing")
    args = parser.parse_args()
    asyncio.run(main(args.runs, args.quiet))

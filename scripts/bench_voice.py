"""Compare local synthesis and replay. Run python -m scripts.bench_voice [piper|kokoro|natural].

Uses synthetic text and local voices only. First use may download the voice model.
Measures all PCM frames before playback, excluding microphone, routing and speaker time.
"""
import argparse
import asyncio
from statistics import median
from time import perf_counter

from pipecat.frames.frames import TTSAudioRawFrame

from voice.speech import make_tts, warm_up

PHRASES = ("Done.", "Next one.", "Paused.", "Muted.", "It's 12:45.")


async def measure(tts, phrase, context):
    start = perf_counter()
    frames = [frame async for frame in tts.run_tts(phrase, context)]
    ms = (perf_counter() - start) * 1000
    if not frames or not all(isinstance(f, TTSAudioRawFrame) for f in frames):
        raise RuntimeError(f"Synthesis failed for {phrase!r}")
    return ms, [(f.audio, f.sample_rate, f.num_channels) for f in frames]


async def benchmark(name):
    tts = make_tts("en", name)
    await warm_up(tts)
    print(f"{name} median of five pairs (ms)")
    print("Phrase             Fresh    Replay")
    for phrase in PHRASES:
        fresh, replay = [], []
        for _ in range(5):
            tts._replies.clear()
            original_ms, original = await measure(tts, phrase, "original")
            cached_ms, cached = await measure(tts, phrase, "cached")
            if original != cached or not tts._replies:
                raise RuntimeError(f"Cache check failed for {phrase!r}")
            fresh.append(original_ms)
            replay.append(cached_ms)
        print(f"{phrase:16} {median(fresh):7.2f} {median(replay):9.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("voice", choices=("kokoro", "natural", "piper"), default="kokoro", nargs="?")
    asyncio.run(benchmark(parser.parse_args().voice))

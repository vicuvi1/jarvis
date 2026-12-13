"""Find a Kokoro voice that sounds like a reference recording (runs for hours, CPU only).

    python -m scripts.voice_search [--steps 6000] [--reference DIR]

Needs `pip install sherpa-onnx` and the WeSpeaker model in ~/.cache/jarvis-voice (not used by the app).

A Kokoro voice is a table of numbers. We score a voice by speaking three test sentences with it
and asking a speaker-recognition model (WeSpeaker ResNet34, ONNX) how much it sounds like the
reference recordings (cosine similarity, 1.0 = the same person).
1. Start: the best of Kokoro's male voices and their 50/50 blends.
2. Walk: add a little random noise, keep the change only if the score goes up, and make the
   steps smaller over time. The best voice so far is always saved to custom.npy, so the search
   can be stopped at any moment (Ctrl+C) and continued later from where it was.
"""
import argparse
import itertools
import time
from pathlib import Path

import numpy as np
import sherpa_onnx
import soundfile as sf
from kokoro_onnx import Kokoro
from scipy.signal import resample_poly

HOME = Path.home() / ".cache/jarvis-voice"
KOKORO = Path.home() / ".cache/pipecat/kokoro-onnx"
SPEAKER_MODEL = HOME / "wespeaker_en_voxceleb_resnet34.onnx"
RESULT = HOME / "custom.npy"
TESTS = [
    "Good evening. Your timer is set for twenty minutes.",
    "Oh, that's brilliant news! Congratulations, you really earned it.",
    "I'm afraid the meeting moved to Tuesday. Shall I let everyone know?",
]
STARTS = ["bm_george", "bm_fable", "bm_lewis", "bm_daniel", "am_michael", "am_fenrir",
          "am_adam", "am_eric", "am_liam", "am_onyx", "am_echo"]


class Judge:
    """How much a sound is like the reference speaker."""

    def __init__(self, reference: Path):
        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(SPEAKER_MODEL), num_threads=2)
        self.model = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        clips = [self.embed(*sf.read(path, dtype="float32")) for path in sorted(reference.glob("*.wav"))]
        if not clips:
            raise SystemExit(f"No .wav files in {reference}")
        self.target = np.mean(clips, axis=0)
        self.target /= np.linalg.norm(self.target)
        print(f"Reference: {len(clips)} clips")

    def embed(self, samples, rate):
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        if rate != 16000:
            samples = resample_poly(samples, 16000, rate).astype(np.float32)
        stream = self.model.create_stream()
        stream.accept_waveform(16000, samples)
        stream.input_finished()
        vector = np.array(self.model.compute(stream))
        return vector / np.linalg.norm(vector)

    def score(self, samples, rate):
        return float(self.embed(samples, rate) @ self.target)


class Voices:
    """Kokoro speaking the test sentences with any voice table."""

    def __init__(self):
        self.kokoro = Kokoro(str(KOKORO / "kokoro-v1.0.int8.onnx"), str(KOKORO / "voices-v1.0.bin"))
        self.table = {name: self.kokoro.voices[name] for name in self.kokoro.voices}
        self.spread = np.std(np.stack(list(self.table.values())), axis=0)

    def speak(self, style):
        parts, rate = [], 24000
        for line in TESTS:
            samples, rate = self.kokoro.create(line, voice=style.astype(np.float32), speed=0.92, lang="en-gb")
            parts.append(samples)
        return np.concatenate(parts).astype(np.float32), rate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=6000)
    parser.add_argument("--reference", type=Path, default=HOME / "reference")
    args = parser.parse_args()
    judge, voices = Judge(args.reference), Voices()

    def score(style):
        return judge.score(*voices.speak(style))

    if RESULT.exists():
        best = np.load(RESULT)
        print("Continuing from", RESULT)
    else:
        options = {name: voices.table[name] for name in STARTS}
        options |= {f"{a}+{b}": (voices.table[a] + voices.table[b]) / 2
                    for a, b in itertools.combinations(STARTS, 2)}
        scored = sorted(((score(style), name) for name, style in options.items()), reverse=True)
        for value, name in scored[:5]:
            print(f"  {value:.3f}  {name}")
        best = options[scored[0][1]]
    best_score = score(best)
    print(f"Start: {best_score:.3f}")

    rng = np.random.default_rng()
    started = time.time()
    for step in range(1, args.steps + 1):
        size = 0.25 * (1 - step / args.steps) + 0.03
        candidate = best + rng.standard_normal(best.shape) * voices.spread * size
        value = score(candidate)
        if value > best_score:
            best, best_score = candidate, value
            np.save(RESULT, best)
            print(f"step {step}: {best_score:.3f}  ({(time.time() - started) / 60:.0f} min)", flush=True)
    sf.write(HOME / "custom-sample.wav", *voices.speak(best))
    print(f"Done: {best_score:.3f}. Voice in {RESULT}, listen to {HOME / 'custom-sample.wav'}")


if __name__ == "__main__":
    main()

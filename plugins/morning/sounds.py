"""Gentle wake-up sounds, made once as WAV files in data/sounds (plain Python, no samples to
ship): birdsong (short rising and falling chirps), a rising tone and soft chimes. Each file is
one loop of about 20 seconds; the alarm plays it on repeat."""
import math
import random
import struct
import wave
from pathlib import Path

RATE = 22050
LOOP_SECS = 20
SOUNDS = ("birdsong", "rising tone", "chimes")


def chirp(start: float, end: float, secs: float, loud: float) -> list[float]:
    count, phase, out = int(secs * RATE), 0.0, []
    for i in range(count):
        part = i / count
        phase += 2 * math.pi * (start + (end - start) * part) / RATE
        out.append(loud * math.sin(math.pi * part) * math.sin(phase))
    return out


def bell(pitch: float, secs: float, loud: float) -> list[float]:
    count = int(secs * RATE)
    return [loud * math.exp(-3 * i / count) * (math.sin(2 * math.pi * pitch * i / RATE)
                                              + 0.3 * math.sin(4 * math.pi * pitch * i / RATE))
            for i in range(count)]


def samples(name: str) -> list[float]:
    total = [0.0] * (LOOP_SECS * RATE)
    rng = random.Random(7)

    def put(at: float, sound: list[float]):
        first = int(at * RATE)
        for i, value in enumerate(sound[:len(total) - first]):
            total[first + i] += value

    if name == "birdsong":
        at = 0.3
        while at < LOOP_SECS - 1:
            low = rng.uniform(2200, 3200)
            for _ in range(rng.randint(2, 5)):
                put(at, chirp(low, low * rng.uniform(1.3, 1.7), rng.uniform(0.06, 0.12), 0.35))
                at += rng.uniform(0.12, 0.2)
            at += rng.uniform(0.6, 1.8)
    elif name == "rising tone":
        for step in range(LOOP_SECS):
            pitch = 440 * 2 ** ((step % 5) / 12)
            put(step, chirp(pitch, pitch, 0.6, 0.4))
    else:
        notes = (523.3, 659.3, 784.0, 1046.5)
        for step in range(LOOP_SECS // 2):
            put(step * 2, bell(notes[step % len(notes)], 1.8, 0.3))
    return total


def sound_file(name: str, folder: Path) -> Path:
    """The WAV for this sound, made the first time it is needed."""
    path = folder / f"{name.replace(' ', '_')}.wav"
    if path.exists():
        return path
    folder.mkdir(parents=True, exist_ok=True)
    frames = b"".join(struct.pack("<h", max(-32767, min(32767, int(value * 32767))))
                      for value in samples(name))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(frames)
    return path

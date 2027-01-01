"""Make Kokoro sound less like reading: pauses, a mood for each sentence, and optional polish.

- Pauses: each sentence is spoken in pieces cut at sentence ends, with a short pause (0.14 s)
  after a sentence (0.06 s for a clause without sentence-ending punctuation).
- Mood: a blended voice (KOKORO_BLENDS in voice/speech.py) shifts its mix per sentence. Good
  news leans to the brighter Fable, bad news to the deeper George. Speed already follows
  the mood in voice/delivery.py (rate_for); the blend's own speed is applied on top.
- Polish: optional warmth, gentle compression and a short room echo (use_polish, off by default).
  When off, Kokoro frames stream out immediately without whole-sentence buffering.
"""
import asyncio
import re

import numpy as np
from pipecat.frames.frames import TTSAudioRawFrame

from voice.delivery import BRIGHT, GENTLE

COMMA_PAUSE = 0.06
SENTENCE_PAUSE = 0.14
# Share of the first voice of the blend (George) for each mood.
MOOD_MIX = {"plain": 0.6, "happy": 0.35, "serious": 0.8, "warm": 0.5}
# Bad news a little slower than voice/delivery.py's rate_for makes it.
MOOD_PACE = {"serious": 0.95}
SERIOUS = re.compile(r"\b(?:afraid|unfortunately|sorry|failed|couldn't|can't|problem|error|"
                     r"cancelled|missed|bad news)\b", re.IGNORECASE)
WARM = re.compile(r"\b(?:don't worry|no worries|no problem|it's okay|easy fix|take your time|"
                  r"here for you|shall i|want me to)\b", re.IGNORECASE)
HAPPY = re.compile(r"\b(?:brilliant|awesome|amazing|wonderful|nice one|great news)\b", re.IGNORECASE)
PIECE_END = re.compile(r"(?<=[.!?])\s+")


def mood(text: str) -> str:
    """plain, happy, serious or warm, from the words of one sentence."""
    if SERIOUS.search(text) or GENTLE.search(text):
        return "serious" if SERIOUS.search(text) else "warm"
    if BRIGHT.search(text) or HAPPY.search(text) or text.rstrip().endswith("!"):
        return "happy"
    if WARM.search(text):
        return "warm"
    return "plain"


def pieces(text: str) -> list[tuple[str, float]]:
    """The text cut at sentence ends, each sentence with the pause after it."""
    parts = [part for part in PIECE_END.split(text.strip()) if part]
    return [(part, SENTENCE_PAUSE if part.endswith((".", "!", "?")) else COMMA_PAUSE)
            for part in parts]


def mood_voices(voices, name: str, mix: dict[str, float]) -> dict:
    """One voice per mood, named '<blend>:<mood>', from a two-voice blend: the mix moves as far as it does
    for George and Fable."""
    first, second = list(mix)
    shares = {feel: min(1.0, max(0.0, mix[first] + share - MOOD_MIX["plain"])) for feel, share in MOOD_MIX.items()}
    return {f"{name}:{feel}": share * voices[first] + (1 - share) * voices[second] for feel, share in shares.items()}


def convolve(x: np.ndarray, answer: np.ndarray) -> np.ndarray:
    """x through a filter, given what the filter makes of one single click (its impulse response)."""
    size = len(x) + len(answer) - 1
    fast = 2 ** int(np.ceil(np.log2(size)))
    return np.fft.irfft(np.fft.rfft(x, fast) * np.fft.rfft(answer, fast), fast)[:len(x)]


def low_pass(cutoff: float, rate: int, size: int) -> np.ndarray:
    """What a second-order Butterworth low-pass filter makes of one click."""
    k = np.tan(np.pi * cutoff / rate)
    norm = 1 + np.sqrt(2) * k + k * k
    a1, a2 = 2 * (k * k - 1) / norm, (1 - np.sqrt(2) * k + k * k) / norm
    click = np.zeros(size + 2)
    click[2] = k * k / norm
    out = np.zeros(size + 2)
    for n in range(2, size + 2):
        out[n] = click[n] + 2 * click[n - 1] + click[n - 2] - a1 * out[n - 1] - a2 * out[n - 2]
    return out[2:]


class Polish:
    """Warmth, gentle compression and a short small-room echo for 24 kHz speech."""

    def __init__(self, rate: int = 24000):
        self.rate = rate
        self.warm = low_pass(250, rate, 1200)
        self.follow = 0.01 * 0.99 ** np.arange(2500)
        size = int(rate * 0.12)
        noise = np.random.default_rng(1).standard_normal(size)
        room = noise * np.exp(-np.arange(size) / (rate * 0.03))
        self.room = room / np.sqrt(np.sum(room ** 2))

    def __call__(self, x: np.ndarray) -> np.ndarray:
        x = x + 0.25 * convolve(x, self.warm)
        level = convolve(np.abs(x), self.follow)
        x = x * np.minimum(1, (0.2 / np.maximum(level, 1e-6)) ** 0.3)
        x = np.concatenate([x, np.zeros(len(self.room) - 1)])
        x = x + 0.1 * convolve(x, self.room)
        return np.clip(x, -0.95, 0.95)


class Colour:
    """Mixin before KokoroTTSService: speaks each sentence in pieces with mood and optional polish."""

    blend_speed = 1.0
    moods = None  # mood -> voice name, set for blended voices
    polish = None
    use_polish = False
    pause_scale = 1.0

    async def run_tts(self, text: str, context_id: str):
        settings = self._settings
        voice, speed = settings.voice, settings.speed
        try:
            feel = mood(text)
            if self.moods:
                settings.voice = self.moods[feel]
            settings.speed = round(speed * self.blend_speed * MOOD_PACE.get(feel, 1), 3)
            for piece, pause in pieces(text):
                if not self.use_polish:
                    rate = None
                    async for frame in super().run_tts(piece, context_id):
                        if isinstance(frame, TTSAudioRawFrame):
                            rate = frame.sample_rate
                        yield frame
                    if rate:
                        silence = np.zeros(int(rate * pause * self.pause_scale), dtype=np.int16)
                        step = max(1, rate // 25)
                        for start in range(0, len(silence), step):
                            yield TTSAudioRawFrame(audio=silence[start:start + step].tobytes(),
                                                   sample_rate=rate, num_channels=1, context_id=context_id)
                    continue
                self.polish = self.polish or Polish()
                audio, rate = [], None
                async for frame in super().run_tts(piece, context_id):
                    if not isinstance(frame, TTSAudioRawFrame):
                        yield frame
                        continue
                    rate = frame.sample_rate
                    audio.append(np.frombuffer(frame.audio, dtype=np.int16))
                if not audio:
                    continue
                if rate != self.polish.rate:
                    self.polish = Polish(rate)
                raw = np.concatenate(audio) / 32767
                sound = await asyncio.to_thread(self.polish, raw)
                tail = len(self.polish.room) - 1
                sound = np.concatenate([sound, np.zeros(max(0, int(rate * pause * self.pause_scale) - tail))])
                pcm = (sound * 32767).astype(np.int16)
                step = max(1, rate // 25)
                for start in range(0, len(pcm), step):
                    yield TTSAudioRawFrame(audio=pcm[start:start + step].tobytes(),
                                           sample_rate=rate, num_channels=1, context_id=context_id)
        finally:
            settings.voice, settings.speed = voice, speed

"""Pauses, moods and polish for the Kokoro voice (voice/colour.py)."""
from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.frames.frames import TTSAudioRawFrame

from voice import colour
from voice.colour import Polish, convolve


def test_mood_follows_the_words():
    assert colour.mood("Oh, that's brilliant news!") == "happy"
    assert colour.mood("I'm afraid the meeting moved to Tuesday.") == "serious"
    assert colour.mood("Don't worry, it's an easy fix.") == "warm"
    assert colour.mood("Your timer is set for twenty minutes.") == "plain"


def test_pieces_splits_only_at_sentence_ends():
    assert colour.pieces("Good evening, Victor. Timer set.") == [
        ("Good evening, Victor.", colour.SENTENCE_PAUSE),
        ("Timer set.", colour.SENTENCE_PAUSE)]
    assert colour.pieces("It costs 1,000 euros") == [("It costs 1,000 euros", colour.COMMA_PAUSE)]


def test_mood_voices_lean_to_one_side_of_the_blend():
    voices = {"bm_george": np.ones(2), "bm_fable": np.zeros(2)}
    moods = colour.mood_voices(voices, "mix", {"bm_george": 0.6, "bm_fable": 0.4})
    assert moods["mix:serious"][0] > moods["mix:plain"][0] > moods["mix:happy"][0]


def test_polish_keeps_speech_in_range_and_adds_a_short_tail():
    polish = colour.Polish()
    loud = np.sin(np.arange(2400) / 3.0)
    out = polish(loud)
    assert len(out) == len(loud) + len(polish.room) - 1
    assert np.abs(out).max() <= 0.95


class FakeKokoro:
    def __init__(self):
        self._settings = SimpleNamespace(voice="mix", speed=1.0)
        self.heard = []

    async def run_tts(self, text, context_id):
        self.heard.append((text, self._settings.voice, self._settings.speed))
        yield TTSAudioRawFrame(audio=np.zeros(240, np.int16).tobytes(), sample_rate=24000,
                               num_channels=1, context_id=context_id)


class ColouredKokoro(colour.Colour, FakeKokoro):
    pass


async def test_each_piece_gets_the_mood_voice_and_the_voice_comes_back():
    tts = ColouredKokoro()
    tts.moods = {feel: f"mix:{feel}" for feel in colour.MOOD_MIX}
    tts.blend_speed = 0.92
    frames = [frame async for frame in tts.run_tts("I'm afraid not, sorry. Try later.", "c")]
    assert [text for text, _, _ in tts.heard] == ["I'm afraid not, sorry.", "Try later."]
    assert {voice for _, voice, _ in tts.heard} == {"mix:serious"}
    assert tts.heard[0][2] == round(0.92 * colour.MOOD_PACE["serious"], 3)
    assert (tts._settings.voice, tts._settings.speed) == ("mix", 1.0)
    assert len(frames) > 2
    total = sum(len(np.frombuffer(frame.audio, np.int16)) for frame in frames)
    assert total >= int(24000 * (2 * colour.SENTENCE_PAUSE))


def test_the_filters_sound_like_scipys():
    """The app has its own small filters, so the installer doesn't carry scipy (120 MB)."""
    signal = pytest.importorskip("scipy.signal")
    x = np.random.default_rng(3).standard_normal(24000) * 0.2
    polish = Polish()
    assert np.allclose(convolve(x, polish.warm), signal.lfilter(*signal.butter(2, 250 / 12000, "low"), x), atol=1e-6)
    assert np.allclose(convolve(np.abs(x), polish.follow), signal.lfilter([0.01], [1, -0.99], np.abs(x)), atol=1e-6)
    assert np.allclose(convolve(x, polish.room), signal.fftconvolve(x, polish.room)[:len(x)], atol=1e-9)

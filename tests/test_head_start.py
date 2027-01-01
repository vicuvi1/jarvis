"""The words of a turn are ready when it ends: the speech recognition begins in the pause that ends it
(voice/live_words.py head_start, ParakeetSTTService.begin)."""
import asyncio

import numpy as np
import pytest
from pipecat.frames.frames import InputAudioRawFrame, TranscriptionFrame

from voice import live_words, parakeet
from voice.parakeet import ParakeetSTTService, nothing_more_said
from voice.push_to_talk import PushToTalkGate

RATE = 16000
RNG = np.random.default_rng(3)


def sound(secs, loud):
    return (RNG.normal(0, loud, int(secs * RATE))).astype(np.int16)


def test_only_silence_after_the_pause_counts_as_nothing_said():
    early = np.concatenate([sound(1, 3000), sound(0.1, 20)])
    silence = np.zeros(RATE // 2, dtype=np.int16)
    after = sound(0.2, 20)
    assert nothing_more_said(early, np.concatenate([early, after, silence]))
    assert nothing_more_said(early, (np.concatenate([early, after, silence]) * 1.4).astype(np.int16)), "another gain"
    assert not nothing_more_said(early, np.concatenate([early, sound(0.05, 300), after, silence])), "the last s of a word"
    assert not nothing_more_said(early, np.concatenate([sound(1.1, 3000), after, silence])), "another recording"
    assert not nothing_more_said(early, early[:-10]) and not nothing_more_said(np.zeros(100, dtype=np.int16), silence)


class Model:
    """Hears one word per 0.1 s, and counts how often it was asked."""
    asked = 0


@pytest.fixture
def stt(monkeypatch):
    model = Model()

    def words(samples, _model):
        model.asked += 1
        return f"heard {len(samples) - RATE // 2}", []

    monkeypatch.setattr(parakeet, "load_parakeet", lambda: model)
    monkeypatch.setattr(parakeet, "with_doubts", words)
    service = ParakeetSTTService()
    service.nothing = []
    service.on_nothing_heard = lambda: service.nothing.append(1)
    return service


async def words_of(stt, samples):
    frames = [frame async for frame in stt.run_stt(np.concatenate([samples, np.zeros(RATE // 2, dtype=np.int16)]).tobytes())]
    return [frame.text for frame in frames if isinstance(frame, TranscriptionFrame)]


async def test_the_recording_is_heard_once_when_nothing_followed(stt):
    early = np.concatenate([sound(1, 3000), sound(0.1, 20)])
    await stt.begin(early)
    assert await words_of(stt, np.concatenate([early, sound(0.2, 20)])) == [f"heard {len(early)}"] and stt.model.asked == 1
    whole = np.concatenate([early, sound(0.3, 3000), sound(0.3, 20)])
    stt.begin(early)
    assert await words_of(stt, whole) == [f"heard {len(whole)}"], "they went on talking: everything is heard"
    assert await words_of(stt, whole) == [f"heard {len(whole)}"] and stt.early is None


async def test_it_begins_at_each_pause_and_shows_those_words(monkeypatch, stt):
    monkeypatch.setattr(live_words, "FIRST_LOOK_SECS", 30)
    gate, shown = PushToTalkGate(), []
    gate.held = True

    def say(samples):
        gate.chunks.append(InputAudioRawFrame(audio=samples.tobytes(), sample_rate=RATE, num_channels=1))

    showing = asyncio.create_task(live_words.show_words(gate.so_far, None, lambda: gate.held, shown.append,
                                                        live_words.head_start(gate, stt)))
    say(sound(1, 3000))
    await asyncio.sleep(0.15)
    assert stt.model.asked == 0, "still talking"
    say(sound(0.12, 10))
    await asyncio.sleep(0.15)
    say(sound(0.05, 10))
    await asyncio.sleep(0.15)
    assert stt.model.asked == 1 and len(shown) == 1, "once for each pause"
    say(sound(0.06, 2000))
    say(sound(0.12, 10))
    await asyncio.sleep(0.15)
    assert stt.model.asked == 2 and len(shown) == 2
    gate.held = False
    await asyncio.wait_for(showing, 1)
    assert await words_of(stt, gate.so_far()) == [shown[-1]] and stt.model.asked == 2


async def test_the_key_released_while_it_still_listens(monkeypatch, stt):
    """Cancelling the words in the window never cancels the recognition the turn waits for."""
    real = stt.words_of

    def slow(samples):
        async def later():
            await asyncio.sleep(0.2)
            return await real(samples)
        return asyncio.ensure_future(later())

    monkeypatch.setattr(stt, "words_of", slow)
    early = np.concatenate([sound(1, 3000), sound(0.1, 20)])
    showing = asyncio.create_task(live_words.show_words(lambda: early, None, lambda: True, print, lambda: stt.begin(early)))
    await asyncio.sleep(0.1)
    showing.cancel()
    assert await words_of(stt, early) == [f"heard {len(early)}"]


def test_another_recogniser_has_no_head_start():
    assert live_words.head_start(PushToTalkGate(), object()) is None

from types import SimpleNamespace

from pipecat.frames.frames import ErrorFrame, TTSAudioRawFrame

from voice.reply_cache import MAX_REPLIES, ReplyCache
from voice.speech import FirstClauseAggregator, warm_up


class LocalVoice:
    def __init__(self):
        self._settings = SimpleNamespace(voice="first", language="en", speed=1)
        self.calls = 0
        self.fail = False

    async def stop_ttfb_metrics(self):
        pass

    async def run_tts(self, text, context_id):
        self.calls += 1
        for audio in (b"ab", b"cd"):
            yield TTSAudioRawFrame(audio=audio, sample_rate=24000, num_channels=1,
                                   context_id=context_id)
        if self.fail:
            yield ErrorFrame(error="failed")


class Voice(ReplyCache, LocalVoice):
    async def speak(self, text, context="turn"):
        return [frame async for frame in self.run_tts(text, context)]


async def test_replay_preserves_pcm_with_new_frames_and_context():
    voice = Voice()
    original = await voice.speak("Next one.")
    replay = await voice.speak("Next one.", "another")
    assert voice.calls == 1
    assert [f.audio for f in replay] == [b"ab", b"cd"]
    assert all(f.context_id == "another" and f.sample_rate == 24000 for f in replay)
    assert not {f.id for f in original}.intersection(f.id for f in replay)
    voice._settings.voice = "second"
    await voice.speak("Next one.")
    assert voice.calls == 2


async def test_warmup_and_exact_numeric_matches_only():
    voice = Voice()
    await warm_up(voice)
    await voice.speak("Done.")
    await voice.speak("It's 12:45.")
    await voice.speak("It's 12:45.")
    await voice.speak("It's 12:46.")
    assert voice.calls == 3
    for _ in range(2):
        await voice.speak("It's 12:46. Call Alex.")
    assert voice.calls == 5
    for i in range(100):
        await voice.speak(f"Volume {i}.")
    assert len(voice._replies) == MAX_REPLIES


async def test_interruption_and_error_never_cache_audio():
    voice = Voice()
    stream = voice.run_tts("Paused.", "cut")
    await anext(stream)
    await stream.aclose()
    voice.fail = True
    await voice.speak("Paused.")
    voice.fail = False
    await voice.speak("Paused.")
    assert voice.calls == 3


async def test_first_question_starts_before_next_token():
    aggregator = FirstClauseAggregator()
    assert [item.text async for item in aggregator.aggregate("Which one?")] == ["Which one?"]
    assert not [item async for item in aggregator.aggregate(" The blue one.")]
    assert (await aggregator.flush()).text == "The blue one."

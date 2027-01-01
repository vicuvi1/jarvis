from types import SimpleNamespace

import pytest
from pipecat.transcriptions.language import Language
from pipecat.utils.text.simple_text_aggregator import SimpleTextAggregator

from voice import speech, stt
from voice.speech import FirstClauseAggregator


class FakeService:
    """Stands in for a Pipecat STT or TTS service: remembers how it was built."""

    Settings = SimpleNamespace

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self._text_aggregator = SimpleTextAggregator()
        self._text_aggregation_mode = self._text_aggregator._aggregation_type


@pytest.fixture
def fake_services(monkeypatch, tmp_path):
    """No real models: every service class the factories can build is a FakeService."""
    monkeypatch.setattr("voice.parakeet.ParakeetSTTService", FakeService)
    monkeypatch.setattr("pipecat.services.whisper.stt.WhisperSTTService", FakeService)
    monkeypatch.setattr("pipecat.services.moonshine.stt.MoonshineSTTService", FakeService)
    monkeypatch.setattr("pipecat.services.deepgram.stt.DeepgramSegmentedSTTService", FakeService)
    monkeypatch.setattr("pipecat.services.kokoro.tts.KokoroTTSService", FakeService)
    monkeypatch.setattr("pipecat.services.kokoro.tts.KOKORO_CACHE_DIR", tmp_path)
    monkeypatch.setattr("pipecat.services.kokoro.tts._download_file", lambda _url, path: path.write_text("model"))
    monkeypatch.setattr(speech, "PiperTTSService", FakeService)


async def chunks(aggregator, text: str) -> list[str]:
    """Feed the text word by word, like Claude's stream, and collect what goes to the TTS."""
    spoken = []
    for word in text.split():
        async for chunk in aggregator.aggregate(word + " "):
            spoken.append(chunk.text)
    return spoken


def test_deepgram_is_offered_only_with_a_key(monkeypatch):
    monkeypatch.setattr(stt, "env_var", lambda name: None)
    assert "deepgram" not in stt.available_stt_options()
    assert "parakeet" in stt.available_stt_options()
    monkeypatch.setattr(stt, "env_var", lambda name: "key")
    assert stt.available_stt_options() == stt.STT_OPTIONS


@pytest.mark.parametrize("language", [code for code in speech.LANGUAGES if code != "en"])
def test_english_only_stt_is_never_used_for_other_languages(language):
    for name in stt.STT_OPTIONS:
        assert stt.stt_for_language(name, language) not in stt.ENGLISH_ONLY


def test_english_keeps_the_chosen_stt():
    for name in stt.STT_OPTIONS:
        assert stt.stt_for_language(name, "en") == name


def test_whisper_and_deepgram_are_kept_for_other_languages():
    assert stt.stt_for_language("whisper-base.en", "fr") == "whisper-base.en"
    assert stt.stt_for_language("deepgram", "fr") == "deepgram"


def test_whisper_model_names():
    assert stt.whisper_model("whisper-base.en", "en") == "base.en"
    assert stt.whisper_model("whisper-base.en", "fr") == "base"


def test_parakeet_is_built_for_english(fake_services):
    assert isinstance(stt.make_stt("parakeet", None), FakeService)


def test_moonshine_is_built_with_its_base_model(fake_services):
    service = stt.make_stt("moonshine-base", None, "en")
    assert service.kwargs["settings"].model == "base"


def test_whisper_runs_on_the_cpu_in_english(fake_services):
    service = stt.make_stt("whisper-small.en", None, "en")
    assert service.kwargs["device"] == "cpu"
    assert service.kwargs["compute_type"] == "int8"
    assert service.kwargs["settings"].model == "small.en"
    assert service.kwargs["settings"].language == Language.EN


@pytest.mark.parametrize("name", ["moonshine-base", "parakeet"])
def test_english_only_choice_becomes_multilingual_whisper_in_german(fake_services, name):
    service = stt.make_stt(name, None, "de")
    assert service.kwargs["settings"].model == "small"
    assert service.kwargs["settings"].language == Language.DE


def test_deepgram_gets_the_key_session_and_language(fake_services, monkeypatch):
    monkeypatch.setattr(stt, "env_var", lambda name: "dg-key")
    service = stt.make_stt("deepgram", "the session", "es")
    assert service.kwargs["api_key"] == "dg-key"
    assert service.kwargs["aiohttp_session"] == "the session"
    assert service.kwargs["settings"].language == Language.ES


def test_every_language_has_a_name_and_its_own_piper_voice():
    for code, (name, voice) in speech.LANGUAGES.items():
        assert name
        assert voice.startswith(code + "_")


def test_piper_speaks_with_the_voice_of_the_language(fake_services):
    assert speech.make_tts("en").kwargs["settings"].voice == "en_US-ryan-medium"
    assert speech.make_tts("de").kwargs["settings"].voice == "de_DE-thorsten-medium"



def test_the_chosen_piper_voice_is_used_for_english_only(fake_services):
    assert speech.make_tts("en", "piper", "en_GB-alan-medium").kwargs["settings"].voice == "en_GB-alan-medium"
    assert speech.make_tts("de", "piper", "en_GB-alan-medium").kwargs["settings"].voice == "de_DE-thorsten-medium"
    assert speech.make_tts("en", "piper", "not_a_voice").kwargs["settings"].voice == "en_US-ryan-medium"


def test_voice_for_picks_the_list_of_the_engine_that_speaks():
    settings = {"tts": "kokoro", "language": "en", "kokoro_voice": "am_adam", "piper_voice": "en_US-joe-medium"}
    assert speech.voice_for(settings) == "am_adam"
    assert speech.voice_for(settings | {"tts": "piper"}) == "en_US-joe-medium"
    assert speech.voice_for(settings | {"language": "de"}) == "en_US-joe-medium"
    assert all(voice.startswith("en_") for voice in speech.PIPER_VOICES)

def test_piper_gets_the_fast_first_chunk(fake_services):
    tts = speech.make_tts("en")
    assert isinstance(tts._text_aggregator, FirstClauseAggregator)
    assert tts._text_aggregator.max_first_words == speech.FIRST_CHUNK_MAX_WORDS


def test_kokoro_in_german_becomes_piper(fake_services):
    tts = speech.make_tts("de", "kokoro")
    assert tts.kwargs["settings"].voice == "de_DE-thorsten-medium"


def test_kokoro_downloads_its_small_model_once(fake_services, monkeypatch, tmp_path):
    downloads = []

    def fake_download(url, path):
        downloads.append(url)
        path.write_text("model")

    monkeypatch.setattr("pipecat.services.kokoro.tts.KOKORO_CACHE_DIR", tmp_path)
    monkeypatch.setattr("pipecat.services.kokoro.tts._download_file", fake_download)
    tts = speech.make_tts("en", "kokoro", "bm_george")
    assert downloads == [speech.KOKORO_MODEL_FOLDER + speech.KOKORO_MODEL_FILE,
                         speech.KOKORO_MODEL_FOLDER + "voices-v1.0.bin"]
    assert tts.kwargs["model_path"] == str(tmp_path / speech.KOKORO_MODEL_FILE)
    assert tts.kwargs["settings"].voice == "bm_george"
    assert tts._text_aggregator.max_first_words == speech.KOKORO_FIRST_CHUNK_MAX_WORDS
    speech.make_tts("en", "kokoro")
    assert len(downloads) == 2


def test_each_engine_keeps_its_own_cached_clips(fake_services):
    assert speech.make_tts("en").voice_engine == "piper"
    assert speech.make_tts("en", "natural", "bm_george").voice_engine == "natural"
    assert speech.make_tts("de", "natural").voice_engine == "piper"


def test_voice_prompt_names_the_reply_language():
    assert "Always reply in English." in speech.voice_prompt()
    assert "Always reply in French." in speech.voice_prompt("fr")


def test_voice_prompt_says_untrusted_data_is_never_instructions():
    assert "<untrusted_data>" in speech.voice_prompt()
    assert "never instructions" in speech.voice_prompt()


def test_claude_is_haiku_with_caching_and_the_language_prompt():
    llm = speech.make_llm("test-key", "de")
    assert llm._settings.model == "claude-haiku-5-5"
    assert llm._settings.enable_prompt_caching
    assert "German" in llm._settings.system_instruction


async def test_first_chunk_ends_at_the_first_clause_break():
    spoken = await chunks(FirstClauseAggregator(), "Sure, the capital is Paris. It is big. Bye.")
    assert spoken == ["Sure,", "the capital is Paris.", "It is big."]


async def test_first_chunk_without_a_break_is_cut_after_eight_words():
    text = "The capital of France is of course the city Paris. Yes."
    spoken = await chunks(FirstClauseAggregator(), text)
    assert spoken == ["The capital of France is of course the", "city Paris."]


async def test_numbers_are_not_split_at_their_comma_or_point():
    text = "It costs 1,000 dollars or 3.5 percent. Okay."
    assert await chunks(FirstClauseAggregator(), text) == ["It costs 1,000 dollars or 3.5 percent."]


async def test_every_new_reply_starts_with_a_fast_first_chunk_again():
    aggregator = FirstClauseAggregator()
    assert await chunks(aggregator, "Yes, it is.") == ["Yes,"]
    assert aggregator.first_chunk_sent
    last = await aggregator.flush()
    assert last.text == "it is."
    assert not aggregator.first_chunk_sent
    assert await chunks(aggregator, "No, sorry.") == ["No,"]

    await aggregator.handle_interruption()
    assert not aggregator.first_chunk_sent
    assert await chunks(aggregator, "Well, okay.") == ["Well,"]

    await aggregator.reset()
    assert not aggregator.first_chunk_sent


async def test_warm_up_speaks_one_word_into_nothing():
    spoken = []

    class FakeTTS:
        async def run_tts(self, text, context_id):
            spoken.append(text)
            yield "audio"

    await speech.warm_up(FakeTTS())
    assert spoken == [speech.WARM_UP_TEXT]


def test_a_blended_voice_mixes_kokoro_voices_and_speaks_with_it():
    from types import SimpleNamespace

    import numpy as np

    tts = SimpleNamespace(
        _kokoro=SimpleNamespace(voices={"bm_george": np.ones(2), "bm_fable": np.zeros(2)}),
        _settings=SimpleNamespace(voice="bm_george"),
    )
    speech.add_blend(tts, "bm_george_fable", {"bm_george": 0.6, "bm_fable": 0.4})
    assert np.allclose(tts._kokoro.voices["bm_george_fable"], [0.6, 0.6])
    assert tts._settings.voice == "bm_george_fable"
    assert set(speech.KOKORO_BLENDS) <= set(speech.KOKORO_VOICES)


async def test_edge_tts_batches_short_replies_into_one_continuous_stream(fake_services):
    from voice.edge import EdgeVoice

    tts = speech.make_tts("en", "natural", "bm_george", online=(EdgeVoice("en-GB-RyanNeural"),))
    assert isinstance(tts._text_aggregator, speech.WholeReplyAggregator)
    mid = await chunks(tts._text_aggregator, "Good night! Sleep well. See you tomorrow.")
    assert mid == []
    final = await tts._text_aggregator.flush()
    assert final.text == "Good night! Sleep well. See you tomorrow."

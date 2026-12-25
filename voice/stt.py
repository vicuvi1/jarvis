"""Speech-to-text choice. Parakeet and Moonshine are English-only; Whisper and Deepgram can do
other languages.

We only use Moonshine's English model (some of its other models have a non-commercial
license), so for any other language the settings don't offer it.
"""
import aiohttp
from pipecat.transcriptions.language import Language

from core.settings import env_var

ENGLISH_ONLY = {"parakeet", "moonshine-base"}
NON_ENGLISH_FALLBACK = "whisper-small.en"
STT_OPTIONS = {
    "parakeet": "Parakeet (local, fast and accurate, English only)",
    "parakeet-multi": "Parakeet v3 (local, fast, English & Romanian)",
    "moonshine-base": "Moonshine base (fastest, English only)",
    "whisper-base.en": "Whisper base (local)",
    "whisper-small.en": "Whisper small (local, accurate, slower)",
    "deepgram": "Deepgram Nova-3 (cloud, needs DEEPGRAM_API_KEY)",
}
MAX_KEYTERMS = 50


def available_stt_options() -> dict:
    """STT options to show in settings: Deepgram only when its key is set."""
    if env_var("DEEPGRAM_API_KEY"):
        return dict(STT_OPTIONS)
    return {key: label for key, label in STT_OPTIONS.items() if key != "deepgram"}


def stt_for_language(name: str, language: str) -> str:
    """The STT to use: Romanian Parakeet upgrades to Parakeet v3; other non-English falls back to Whisper."""
    if language == "ro" and name == "parakeet":
        return "parakeet-multi"
    if language != "en" and name in ENGLISH_ONLY:
        return NON_ENGLISH_FALLBACK
    return name


def whisper_model(name: str, language: str) -> str:
    """"whisper-small.en" -> "small.en" for English, "small" (multilingual) otherwise."""
    model = name.removeprefix("whisper-")
    return model if language == "en" else model.removesuffix(".en")


def make_stt(name: str, session: aiohttp.ClientSession, language: str = "en",
             both: bool = False, custom_words: list[str] | tuple[str, ...] = ()):
    """both: English and Romanian, whichever the user speaks (setting both_languages)."""
    terms = [word.strip() for word in custom_words if word and word.strip()][:MAX_KEYTERMS]
    if name == "deepgram":
        from pipecat.services.deepgram.stt import DeepgramSegmentedSTTService

        dg_kwargs = {"model": "nova-3", "smart_format": True}
        if both:
            dg_kwargs["language"] = "multi"
            dg_kwargs["language_hint"] = ["en", "ro"]
        else:
            dg_kwargs["language"] = Language(language)
        if terms:
            dg_kwargs["keyterm"] = terms
        return DeepgramSegmentedSTTService(
            api_key=env_var("DEEPGRAM_API_KEY"),
            aiohttp_session=session,
            settings=DeepgramSegmentedSTTService.Settings(**dg_kwargs),
        )
    if both:
        from voice.parakeet import ParakeetSTTService

        return ParakeetSTTService(multilingual=True)
    name = stt_for_language(name, language)
    if name == "parakeet-multi":
        from voice.parakeet import ParakeetSTTService

        return ParakeetSTTService(multilingual=True)
    if name == "parakeet":
        from voice.parakeet import ParakeetSTTService

        return ParakeetSTTService()
    if name.startswith("whisper-"):
        from pipecat.services.whisper.stt import WhisperSTTService

        whisper_kwargs = {
            "model": whisper_model(name, language),
            "language": Language(language),
            "no_speech_prob": 0.6,
        }
        if terms:
            whisper_kwargs["hotwords"] = " ".join(terms)
            whisper_kwargs["initial_prompt"] = ", ".join(terms)
        return WhisperSTTService(
            device="cpu",
            compute_type="int8",
            settings=WhisperSTTService.Settings(**whisper_kwargs),
        )
    from pipecat.services.moonshine.stt import MoonshineSTTService

    return MoonshineSTTService(settings=MoonshineSTTService.Settings(model="base"))

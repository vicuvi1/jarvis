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
    "moonshine-base": "Moonshine base (fastest, English only)",
    "whisper-base.en": "Whisper base (local)",
    "whisper-small.en": "Whisper small (local, accurate, slower)",
    "deepgram": "Deepgram (cloud, needs DEEPGRAM_API_KEY)",
}


def available_stt_options() -> dict:
    """STT options to show in settings: Deepgram only when its key is set."""
    if env_var("DEEPGRAM_API_KEY"):
        return dict(STT_OPTIONS)
    return {key: label for key, label in STT_OPTIONS.items() if key != "deepgram"}


def stt_for_language(name: str, language: str) -> str:
    """The STT to use: an English-only choice falls back to Whisper for other languages."""
    if language != "en" and name in ENGLISH_ONLY:
        return NON_ENGLISH_FALLBACK
    return name


def whisper_model(name: str, language: str) -> str:
    """"whisper-small.en" -> "small.en" for English, "small" (multilingual) otherwise."""
    model = name.removeprefix("whisper-")
    return model if language == "en" else model.removesuffix(".en")


def make_stt(name: str, session: aiohttp.ClientSession, language: str = "en", both: bool = False):
    """both: English and Romanian, whichever the user speaks (setting both_languages)."""
    if both:
        from voice.parakeet import ParakeetSTTService

        return ParakeetSTTService(multilingual=True)
    name = stt_for_language(name, language)
    if name == "parakeet":
        from voice.parakeet import ParakeetSTTService

        return ParakeetSTTService()
    if name.startswith("whisper-"):
        from pipecat.services.whisper.stt import WhisperSTTService

        return WhisperSTTService(
            device="cpu",
            compute_type="int8",
            settings=WhisperSTTService.Settings(
                model=whisper_model(name, language), language=Language(language)
            ),
        )
    if name == "deepgram":
        from pipecat.services.deepgram.stt import DeepgramSegmentedSTTService

        return DeepgramSegmentedSTTService(
            api_key=env_var("DEEPGRAM_API_KEY"),
            aiohttp_session=session,
            settings=DeepgramSegmentedSTTService.Settings(language=Language(language)),
        )
    from pipecat.services.moonshine.stt import MoonshineSTTService

    return MoonshineSTTService(settings=MoonshineSTTService.Settings(model="base"))

"""Speech-to-text choice. Moonshine is English-only; Whisper and Deepgram can do other languages."""
import aiohttp

from core.settings import env_var

STT_OPTIONS = {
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


def make_stt(name: str, session: aiohttp.ClientSession):
    if name.startswith("whisper-"):
        from pipecat.services.whisper.stt import WhisperSTTService

        model = name.removeprefix("whisper-")
        return WhisperSTTService(
            device="cpu", compute_type="int8", settings=WhisperSTTService.Settings(model=model)
        )
    if name == "deepgram":
        from pipecat.services.deepgram.stt import DeepgramSegmentedSTTService

        return DeepgramSegmentedSTTService(
            api_key=env_var("DEEPGRAM_API_KEY"), aiohttp_session=session
        )
    from pipecat.services.moonshine.stt import MoonshineSTTService

    return MoonshineSTTService(settings=MoonshineSTTService.Settings(model="base"))

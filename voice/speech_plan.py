"""Which voice speaks and where the words Jarvis says may go: worked out once from the settings.

No Pipecat here, so the phone's voice (voice/phone_tts.py) and the settings page can ask too.
"""
import os
from dataclasses import dataclass

from core.settings import env_var

TTS_ENGINES = {
    "auto": "Online voice, Kokoro when offline",
    "edge": "Online voice only (edge-tts)",
    "openai": "Fast natural voice (OpenAI gpt-4o-mini-tts)",
    "cartesia": "Ultra-fast voice (Cartesia Sonic)",
    "kokoro": "Local voice only",
}
EDGE_VOICES = {
    "en-US-AndrewMultilingualNeural": "Andrew (male, US, natural multilingual)",
    "en-US-BrianMultilingualNeural": "Brian (male, US, natural multilingual)",
    "en-AU-WilliamMultilingualNeural": "William (male, AU, natural multilingual)",
    "en-US-AvaMultilingualNeural": "Ava (female, US, natural multilingual)",
    "en-US-EmmaMultilingualNeural": "Emma (female, US, natural multilingual)",
    "en-GB-RyanNeural": "Ryan (male, UK)",
    "en-GB-ThomasNeural": "Thomas (male, UK)",
    "en-GB-SoniaNeural": "Sonia (female, UK)",
    "en-GB-LibbyNeural": "Libby (female, UK)",
    "en-US-AndrewNeural": "Andrew (male, US)",
    "en-US-GuyNeural": "Guy (male, US)",
    "en-US-AvaNeural": "Ava (female, US)",
    "en-US-EmmaNeural": "Emma (female, US)",
}
EDGE_VOICES_RO = {
    "ro-RO-EmilNeural": "Emil (male)",
    "ro-RO-AlinaNeural": "Alina (female)",
}
# Where the words Jarvis says may go for each choice of setting tts_engine. "local" is this PC.
PLACES = {"auto": ("edge", "local"), "edge": ("edge",), "openai": ("openai", "local"),
          "cartesia": ("cartesia", "local"), "kokoro": ("local",)}
PLACE_NAMES = {"edge": "Microsoft's online voices", "openai": "OpenAI", "cartesia": "Cartesia",
               "local": "the voice on this PC"}
KEYS = {"openai": "OPENAI_API_KEY", "cartesia": "CARTESIA_API_KEY"}
LANGUAGE_NAMES = {"en": "English", "ro": "Romanian"}


@dataclass(frozen=True)
class SpeechPlan:
    """Which voice speaks and where the spoken words may go, worked out once from the settings
    (plan_speech). Only about the voice: recognition, the AI and tools have their own settings."""

    asked: str  # setting tts_engine
    mode: str  # what really speaks: a TTS_ENGINES key
    voice: str | None  # the edge-tts voice for the language, None when no online voice speaks
    second: str | None  # the edge-tts voice for the other language (both_languages)
    places: tuple[str, ...]  # PLACE_NAMES keys: nothing is ever sent anywhere else
    notes: tuple[str, ...]  # what differs from the setting and why, for the settings page

    def lines(self) -> list[str]:
        where = [PLACE_NAMES[place] for place in self.places if place != "local"]
        first = (f"What Jarvis says goes to {' and '.join(where)}." if where
                 else "What Jarvis says stays on this PC.")
        if where and "local" in self.places:
            first += " The voice on this PC takes over when that fails."
        return [first, *self.notes]


def engine_choice(setting: str) -> tuple[str, str]:
    """The engine that speaks and, when the environment variable TTS_ENGINE asked for another
    one, a sentence about it. The variable may only narrow the choice: "kokoro" always, another
    engine only when it sends the words nowhere the setting doesn't already allow."""
    asked = setting if setting in TTS_ENGINES else "auto"
    forced = (os.environ.get("TTS_ENGINE") or "").strip().lower()
    if forced not in TTS_ENGINES or forced == asked:
        return asked, ""
    if forced == "kokoro" or set(PLACES[forced]) <= set(PLACES[asked]):
        return forced, (f"TTS_ENGINE is set on this PC, so “{TTS_ENGINES[forced]}” is used "
                        "instead of the choice here.")
    return asked, ("TTS_ENGINE is set on this PC but is ignored: it would send what Jarvis says "
                   "somewhere you didn't choose.")


def plan_speech(settings: dict, both: bool = False) -> SpeechPlan:
    """both: English and Romanian together (setting both_languages)."""
    asked = settings["tts_engine"] if settings["tts_engine"] in TTS_ENGINES else "auto"
    mode, note = engine_choice(asked)
    notes = [note] if note else []
    if mode in KEYS and not env_var(KEYS[mode]):
        notes.append(f"{PLACE_NAMES[mode]} has no key on this PC, so the voice on this PC speaks. "
                     "No other online voice is used in its place.")
        mode = "kokoro"
    online = mode in ("auto", "edge")
    voice = edge_voice_for(settings) if online else None
    other = "en" if settings["language"] == "ro" else "ro"
    second = edge_voice_for({**settings, "language": other}) if both and online else None
    if both and not second:
        notes.append(f"{LANGUAGE_NAMES[other]} sentences are spoken by the same voice and may "
                     "sound wrong. They are still written in the window, and never sent to "
                     "another online voice.")
    places = tuple(place for place in PLACES[mode] if place != "edge" or voice or second)
    return SpeechPlan(asked, mode, voice, second, places or ("local",), tuple(notes))


def edge_voice_for(settings: dict) -> str | None:
    """The edge-tts voice for the language, or None for a language it isn't set up for."""
    if settings["language"] == "ro":
        return settings["edge_voice_ro"] if settings["edge_voice_ro"] in EDGE_VOICES_RO else "ro-RO-EmilNeural"
    if settings["language"] == "en":
        return (settings["edge_voice"] if settings["edge_voice"] in EDGE_VOICES
                else "en-US-AndrewMultilingualNeural")
    return None

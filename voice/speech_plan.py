"""Which voices speak, in which order, and where the words Jarvis says may go: worked out once from
the settings.

No Pipecat here, so the phone's voice (voice/phone_tts.py) and the settings page can ask too.
"""
import os
from dataclasses import dataclass

from core.settings import VOICE_KEYS, env_var

# What setting tts_engine could be before the user could put the voices in order (voice_order). It still
# counts while no order is saved, and the environment variable TTS_ENGINE takes the same names.
TTS_ENGINES = {
    "auto": "Online voice, Kokoro when offline",
    "edge": "Online voice only (edge-tts)",
    "openai": "Fast natural voice (OpenAI gpt-4o-mini-tts)",
    "cartesia": "Ultra-fast voice (Cartesia Sonic)",
    "kokoro": "Local voice only",
}
EDGE_VOICES = {
    "en-US-BrianMultilingualNeural": "Brian (male, US, natural multilingual)",
    "en-US-AndrewMultilingualNeural": "Andrew (male, US, natural multilingual)",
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
# The order of the voices for each choice of setting tts_engine. "local" is the voice on this PC.
PLACES = {"auto": ("edge", "local"), "edge": ("edge",), "openai": ("openai", "local"),
          "cartesia": ("cartesia", "local"), "kokoro": ("local",)}
PLACE_NAMES = {"edge": "Microsoft's online voices", "openai": "OpenAI", "cartesia": "Cartesia", "elevenlabs": "ElevenLabs",
               "speechify": "Speechify", "azure": "Microsoft Azure", "polly": "Amazon Polly", "local": "the voice on this PC"}
KEYS = VOICE_KEYS  # the voices that need a key of the user's
ONE_LANGUAGE = {"local", "openai", "edge"}  # these speak a sentence in the other language with the same voice
LANGUAGE_NAMES = {"en": "English", "ro": "Romanian"}


@dataclass(frozen=True)
class SpeechPlan:
    """Which voices speak and where the spoken words may go, worked out once from the settings
    (plan_speech). Only about the voice: recognition, the AI and tools have their own settings."""

    places: tuple[str, ...]  # PLACE_NAMES keys, the first one speaks first: nothing is ever sent anywhere else
    voice: str | None  # the edge-tts voice for the language, None when edge-tts doesn't speak
    second: str | None  # the edge-tts voice for the other language (both_languages)
    notes: tuple[str, ...]  # what differs from the setting and why, for the settings page

    @property
    def online(self) -> tuple[str, ...]:
        return tuple(place for place in self.places if place != "local")

    @property
    def online_only(self) -> bool:
        """The voice on this PC never takes over: a failure is told instead."""
        return "local" not in self.places

    def lines(self) -> list[str]:
        where = [PLACE_NAMES[place] for place in self.online]
        if not where:
            return ["What Jarvis says stays on this PC.", *self.notes]
        first = f"What Jarvis says goes to {where[0]}."
        for place in where[1:]:
            first += f" When that fails, it goes to {place}."
        if self.online_only:
            first += " Without them the answer is only written, because the voice on this PC isn't in your order."
        else:
            first += " The voice on this PC takes over when that fails."
        return [first, *self.notes]


def order_from(value) -> tuple[str, ...]:
    """A saved or sent order of the voices without what can't be in one; () when nothing is left. Nothing
    comes after the voice on this PC: it always works."""
    order = []
    for place in value if isinstance(value, (list, tuple)) else ():
        if isinstance(place, str) and place in PLACE_NAMES and place not in order:
            order.append(place)
        if place == "local":
            break
    return tuple(order)


def order_of(settings: dict) -> tuple[str, ...]:
    """The voices in the user's order: setting voice_order, or the older setting tts_engine."""
    engine = settings.get("tts_engine")
    return order_from(settings.get("voice_order")) or PLACES[engine if engine in PLACES else "auto"]


def voice_key(place: str) -> str:
    """The key for a voice, "" when there is none or it needs none."""
    key = env_var(KEYS[place]) if place in KEYS else ""
    return key or (env_var("OPENAI_API_KEY") if place == "openai" else "") or ""


def voice_places() -> dict[str, dict]:
    """The voices the settings page offers: {place: {"name", "ready" (it has the key it needs)}}."""
    names = PLACE_NAMES | {"edge": "Microsoft's online voice", "local": "The voice on this PC"}
    order = ("edge", "local", "elevenlabs", "speechify", "cartesia", "azure", "polly", "openai")
    return {place: {"name": names[place], "ready": place not in KEYS or bool(voice_key(place))} for place in order}


def allowed_order(order: tuple[str, ...]) -> tuple[tuple[str, ...], str]:
    """The order and, when the environment variable TTS_ENGINE asked for another one, a sentence
    about it. The variable may only narrow the choice: "kokoro" always, another engine only when it
    sends the words nowhere the order doesn't already allow."""
    forced = (os.environ.get("TTS_ENGINE") or "").strip().lower()
    if forced not in PLACES or PLACES[forced] == order:
        return order, ""
    if forced == "kokoro" or set(PLACES[forced]) <= set(order):
        return PLACES[forced], (f"TTS_ENGINE is set on this PC, so “{TTS_ENGINES[forced]}” is used "
                                "instead of the choice here.")
    return order, ("TTS_ENGINE is set on this PC but is ignored: it would send what Jarvis says "
                   "somewhere you didn't choose.")


def plan_speech(settings: dict, both: bool = False) -> SpeechPlan:
    """both: English and Romanian together (setting both_languages)."""
    order, note = allowed_order(order_of(settings))
    notes = [note] if note else []
    without = [place for place in order if place in KEYS and not voice_key(place)]
    places = [place for place in order if place not in without]
    other = "en" if settings["language"] == "ro" else "ro"
    voice = edge_voice_for(settings) if "edge" in places else None
    second = edge_voice_for({**settings, "language": other}) if both and "edge" in places else None
    if "edge" in places and not voice and not second:
        places.remove("edge")
    places = places or ["local"]
    for place in without:
        notes.append(f"{PLACE_NAMES[place]} has no key on this PC, so {PLACE_NAMES[places[0]]} "
                     f"{'speak' if places[0] == 'edge' else 'speaks'}. No online voice you didn't choose is used in its place.")
    if both and places[0] in ONE_LANGUAGE and not second and settings.get("tts") != "supertonic":
        notes.append(f"{LANGUAGE_NAMES[other]} sentences are spoken by the same voice and may "
                     "sound wrong. They are still written in the window, and never sent to "
                     "another online voice.")
    return SpeechPlan(tuple(places), voice, second, tuple(notes))


def edge_voice_for(settings: dict) -> str | None:
    """The edge-tts voice for the language, or None for a language it isn't set up for."""
    if settings["language"] == "ro":
        return settings["edge_voice_ro"] if settings["edge_voice_ro"] in EDGE_VOICES_RO else "ro-RO-EmilNeural"
    if settings["language"] == "en":
        return (settings["edge_voice"] if settings["edge_voice"] in EDGE_VOICES
                else "en-US-BrianMultilingualNeural")
    return None

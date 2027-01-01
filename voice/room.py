"""What the user set in the voice room (setting "voice_room"): for each voice its own knobs.

One place says which knobs there are and how far they turn, so the settings page, a preview and the voices
themselves agree, and nothing else from a saved, sent or imported value is ever used. Microsoft's free voice
has its own older settings (edge_voice, edge_rate, edge_pitch).
"""
import re

VOICE = re.compile(r"[A-Za-z0-9_.:-]{0,80}")  # it goes into web addresses: nothing else is allowed; "" is the usual one
REGION = re.compile(r"[a-z0-9-]{4,30}")  # part of the server's name
WORDS = 300
MOODS = ("", "calm", "content", "happy", "curious", "confident", "sympathetic")  # some of Cartesia's emotions
SUPERTONIC = ("M1", "M2", "M3", "M4", "M5", "F1", "F2", "F3", "F4", "F5")
OWN_MIX = "own_mix"  # a choice of setting kokoro_voice: the two voices mixed in the voice room
# What the running voice takes without starting again (voice/speech.py change_voice)
LIVE_VOICE = ("voice_room", "voice_order", "edge_voice", "edge_voice_ro", "edge_rate", "edge_pitch", "cartesia_voice", "cartesia_voice_ro")
# place -> knob -> what it can be: (smallest, biggest, usual), a tuple of words, a form, or a switch
KNOBS = {
    "cartesia": {"speed": (60, 150, 100), "mood": MOODS},
    "elevenlabs": {"voice": VOICE, "voice_ro": VOICE, "speed": (70, 120, 100), "steady": (0, 100, 50), "style": (0, 100, 0)},
    "speechify": {"voice": VOICE, "voice_ro": VOICE, "speed": (50, 150, 100)},
    "azure": {"region": REGION, "voice": VOICE, "voice_ro": VOICE, "speed": (50, 150, 100), "pitch": (-20, 20, 0)},
    "polly": {"region": REGION, "voice": VOICE, "voice_ro": VOICE, "speed": (50, 150, 100)},
    "openai": {"voice": VOICE, "how": str},
    "local": {"speed": (70, 140, 100), "pauses": (0, 300, 100), "warm": bool, "first": VOICE, "second": VOICE,
              "share": (0, 100, 50), "voice": SUPERTONIC, "careful": bool},
}
USUAL = {
    "azure": {"region": "westeurope"}, "polly": {"region": "eu-central-1"}, "openai": {"voice": "ash"},
    "local": {"first": "bm_george", "second": "af_heart"},
}


def _fits(value, knob) -> bool:
    if knob is bool:
        return type(value) is bool
    if knob is str:
        return isinstance(value, str) and len(value) <= WORDS
    if isinstance(knob, re.Pattern):
        return isinstance(value, str) and bool(knob.fullmatch(value))
    if isinstance(knob[0], str):
        return value in knob
    return type(value) in (int, float) and knob[0] <= value <= knob[1]


def clean(room) -> dict:
    """Only the knobs there are, each within what it can be."""
    room = room if isinstance(room, dict) else {}
    kept = {place: {name: room[place][name] for name, knob in knobs.items()
                    if name in room[place] and _fits(room[place][name], knob)}
            for place, knobs in KNOBS.items() if isinstance(room.get(place), dict)}
    return {place: knobs for place, knobs in kept.items() if knobs}


def merged(room, change) -> dict:
    """The saved room with a change of the page: {place: {knob: value}}."""
    now, change = clean(room), clean(change)
    return now | {place: now.get(place, {}) | knobs for place, knobs in change.items()}


def knobs(settings: dict, place: str) -> dict:
    """Every knob of one voice: what the user set, else the usual."""
    usual = {name: False if knob is bool else "" if knob is str or isinstance(knob, re.Pattern) else knob[0] if isinstance(knob[0], str)
             else knob[2] for name, knob in KNOBS[place].items()}
    return usual | USUAL.get(place, {}) | clean(settings.get("voice_room")).get(place, {})

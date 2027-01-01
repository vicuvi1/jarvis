"""What the voice room shows of every voice: whether it can speak, where its key is, its knobs and what is left
of its free amount. Never a key."""
from core.secrets import Secrets
from core.settings import VOICE_KEYS, env_var
from voice import letters, room, services
from voice.speech_plan import order_of, voice_key, voice_places


def voice_key_place(place: str) -> str:
    """Where the key of a voice is kept, in words. The key itself never goes to the page."""
    if Secrets("app").get(VOICE_KEYS[place]):
        return "Windows Credential Manager"
    if not voice_key(place):
        return "No key yet"
    variable = VOICE_KEYS[place] if env_var(VOICE_KEYS[place]) else "OPENAI_API_KEY"
    return f"Environment variable {variable} on this PC"


def room_card(settings: dict) -> dict:
    """What the voice room shows of each voice; no key is in it."""
    places = {}
    for place, shown in voice_places().items():
        service = services.SERVICES.get(place)
        needs_key = place in VOICE_KEYS
        places[place] = shown | {
            "needs_key": needs_key, "saved_here": needs_key and bool(Secrets("app").get(VOICE_KEYS[place])),
            "source": voice_key_place(place) if needs_key else "", "page": service.page if service else "",
            "about": service.about if service else "", "key_form": service.key_form if service else "",
            "knobs": room.knobs(settings, place) if place in room.KNOBS else {},
            "letters": letters.card(place) if place in letters.FREE else None}
    return {"places": places, "order": list(order_of(settings))}

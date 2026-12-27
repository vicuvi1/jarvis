"""Round 3 / 04: how long a sentence call's answer takes, and one experiment to shorten it.

Timing: the phone measures a sentence call on its own clock (web/timing.js) and sends a few
numbers; they are checked and kept in memory (core/latency.py `note_phone_timing`), never in
private chat.

The experiment (setting `voice_in_pieces`, off): the first sentence of an answer is made into
sound and sent before the rest, so the phone can start to play sooner. Only for a page that
said it can play pieces one after the other; every other page gets the whole answer as one
sound, as before. Switching the setting off is the way back.
"""
import re

from core import latency
from core.replies import spoken_part
from voice.phone_tts import silent_mp3, spoken_language

# A sentence ends here: . ! or ? and a space, then a capital letter or a digit.
SENTENCE_END = re.compile(r"(\S+)([.!?…]+[\"”')\]]*)\s+(?=[A-ZĂÂÎȘȚ0-9])")
# Words whose dot ends no sentence. A single letter ("J.") and a number ("3.") never do either.
ABBREVIATIONS = ("dr", "mr", "mrs", "ms", "st", "prof", "vs", "etc", "e.g", "i.e", "no", "nr", "str", "dl", "dna")
FEWEST_WORDS = 3  # a shorter first sentence waits for the rest


def take_timing(companion, report) -> int:
    """The HTTP status for one timing report from the phone."""
    if companion.ctx.is_private():
        return 204
    return 204 if latency.note_phone_timing(report) else 400


def first_piece(text: str) -> tuple[str, str]:
    """The first whole sentence and the rest of what will be spoken; ("", all of it) when there
    is no safe place to cut: one sentence, a very short first one, or a dot that belongs to a
    name, an abbreviation or a number."""
    spoken = spoken_part(text or "").strip()
    for found in SENTENCE_END.finditer(spoken):
        word = found[1].lower().rstrip(".")
        if found[2].startswith(".") and (len(word) == 1 or word.isdigit() or word in ABBREVIATIONS):
            continue
        first, rest = spoken[:found.end()].strip(), spoken[found.end():].strip()
        if len(first.split()) >= FEWEST_WORDS and rest:
            return first, rest
        break
    return "", spoken


async def send_voice(companion, ws, reply: str, request_id: str, device: dict, plays_pieces: bool,
                     knows_voice_rules: bool) -> tuple[bool, dict]:
    """Sends the answer's sound over the call's socket. Gives whether there was sound, and what
    companion.say decided (language, and what the phone may do without sound).
    In pieces only with the setting on and a page that asked for it: every piece is spoken in the
    answer's one language, and a first piece without sound falls back to the whole answer.
    A page from before the voice rules gets a moment of silence in place of "no sound", which
    it would read out with its browser's own voice."""
    first, rest = first_piece(reply) if plays_pieces and companion.ctx.settings.get("voice_in_pieces") else ("", "")
    sound = b""
    if first:
        language = spoken_language(spoken_part(reply), companion.ctx.settings.app_settings.all(),
                                   companion.spoke.get(device["id"], ""))
        sound = await companion.speak(first, language)
        said = {"audio": sound, "language": language, "voice": "pc"}
        companion.spoke[device["id"]] = language
    if not sound:
        first, said = "", await companion.say(reply, device)
        sound = said["audio"]
    if not sound and not knows_voice_rules:
        sound = silent_mp3()
    if not sound:
        return False, said
    await ws.send_json({"type": "status", "state": "speaking", "request_id": request_id})
    await ws.send_bytes(sound)
    if first:
        more = await companion.speak(rest, said["language"])
        if more:
            await ws.send_bytes(more)
    return True, said

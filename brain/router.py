"""Zero-LLM intent router: answers what a plugin intent matches, without calling Claude."""
import re
import time
from dataclasses import dataclass

from brain.confirm import ConfirmGate, PendingAction
from core.plugin_manager import PluginManager

CONFIRM_INTENT_PROMPT = "Should I do that? Say yes or no."

# Words speech recognition heard instead of the real one, taken from the user's recordings.
# Only tried when the sentence as heard matches no intent, and the fixed sentence must then
# match an intent completely, so a real "send" or "still" elsewhere is never changed.
SOUND_ALIKES = {
    "chime": "time",
    "send": "set",
    "stove": "stop",
    "still": "stop",
    "opens": "open",
    "opened": "open",
}
SOUND_ALIKE_WORDS = re.compile(r"\b(" + "|".join(SOUND_ALIKES) + r")\b", re.IGNORECASE)


def fix_sound_alikes(text: str) -> str:
    """ "What chime is it?" -> "What time is it?"."""
    return SOUND_ALIKE_WORDS.sub(lambda word: SOUND_ALIKES[word[0].lower()], text)


# Small words around a command: "Uh, can you open Notepad please".
SMALL_WORDS_FIRST = re.compile(
    r"^(?:(?:uh|um|yeah|yes|okay|ok|so|now|and|hey|jarvis|please|just|i mean|can you|could you|"
    r"would you|i want you to)\b[,.]? *)+", re.IGNORECASE)
SMALL_WORDS_LAST = re.compile(r"(?:,? (?:please|for me|now|jarvis))+[.!?]*$", re.IGNORECASE)
SEVERAL = re.compile(r",? and then |,? and |,? then |, ", re.IGNORECASE)


def without_small_words(text: str) -> str:
    return SMALL_WORDS_LAST.sub("", SMALL_WORDS_FIRST.sub("", text.strip()))


@dataclass
class RouterReply:
    """What to say. needs_confirmation: the action waits in the confirm gate for a yes."""

    text: str
    needs_confirmation: bool = False
    plugin: str = ""


class Router:
    """Matches a sentence against every loaded plugin intent."""

    def __init__(self, manager: PluginManager, confirm: ConfirmGate):
        self.manager = manager
        self.confirm = confirm
        self.forecast = None

    def weather_follow_up(self, text: str) -> str:
        previous, self.forecast = self.forecast, None
        if not previous or time.monotonic() - previous[0] > 120:
            return text
        _, city, day = previous
        phrase = text.lower().strip().rstrip(".?!")
        match = re.fullmatch(r"(?:(?:and|what about|how about|actually,?) )?"
                             r"(today|tomorrow|here|at home)(?: instead)?", phrase)
        if not match:
            return text
        if match[1] in ("here", "at home"):
            city = ""
        else:
            day = match[1]
        return "weather" + (f" in {city}" if city else "") + f" {day}"

    def match(self, text: str, own_words: bool):
        """The intent for this sentence. One that needs the user's own words (Intent.own_words)
        doesn't match a sentence from anywhere else: Claude gets it, and its tool asks."""
        found = self.manager.match(text)
        return found if found and (own_words or not found[1].own_words) else None

    def safe_match(self, text: str, own_words: bool):
        """Only actions that need no yes: with words left out, "Okay, close it" could mean
        something other than the window in front, so Claude decides."""
        found = self.match(text, own_words)
        return found if found and found[1].risk == "safe" else None

    async def answer_several(self, text: str, own_words: bool) -> RouterReply | None:
        """ "Next one and volume down": runs both, if every part is a quick command."""
        parts = [without_small_words(part) for part in SEVERAL.split(text)]
        found = [self.safe_match(part, own_words) for part in parts]
        if len(parts) < 2 or not all(match and match[1].quick for match in found):
            return None
        replies = []
        for match in found:
            reply = await self.manager.run_intent(*match)
            if reply is None and not replies:
                return None
            replies.append(reply or "")
        return RouterReply(" ".join(filter(None, replies)), plugin=found[0][0].name)

    async def answer(self, text: str, own_words: bool = False) -> RouterReply | None:
        """The reply for a matching intent, or None when Claude should answer (no intent
        matched, or the intent's handler returned None: "that's not for me after all").
        own_words: the user said or typed it at this PC."""
        text = self.weather_follow_up(text)
        found = (self.match(text, own_words)
                 or self.safe_match(without_small_words(text), own_words)
                 or self.match(fix_sound_alikes(text), own_words))
        if not found:
            return await self.answer_several(without_small_words(text), own_words)
        info, intent, match = found
        if intent.risk == "confirm":
            if intent.prepare:
                clarification = intent.prepare(match)
                if clarification:
                    return RouterReply(clarification, plugin=info.name)
            prompt = CONFIRM_INTENT_PROMPT
            if intent.confirm_prompt:
                groups = {key: value or "" for key, value in match.groups.items()}
                prompt = f"{intent.confirm_prompt.format(**groups)} Say yes or no."
            if self.confirm.voice_waiting:
                return RouterReply("Another action is waiting for your answer.", plugin=info.name)
            self.confirm.ask(PendingAction(
                prompt=prompt,
                run=lambda: self.manager.run_intent(info, intent, match),
                from_tool=False,
                preview=intent.preview(match) if intent.preview else "",
            ))
            return RouterReply(prompt, needs_confirmation=True, plugin=info.name)
        reply = await self.manager.run_intent(info, intent, match)
        if (reply and info.name == "weather" and "city" not in match.groups
                and reply.startswith(("Tomorrow:", "It's "))):
            self.forecast = (time.monotonic(), match.groups.get("place", ""),
                             match.groups.get("day", "today"))
        return None if reply is None else RouterReply(reply, plugin=info.name)

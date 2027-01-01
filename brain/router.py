"""Zero-LLM intent router: answers what a plugin intent matches, without calling Claude."""
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass

from brain.confirm import ConfirmGate, PendingAction, from_away, is_small
from core import instant
from core.plugin import LET_CLAUDE
from core.plugin_manager import PluginManager
from voice.name import without_name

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
SWAPPED_FROM = 5  # letters: shorter words have too many others made of the same letters
STOVE_TIMER = re.compile(r"\bstove (?:timer|alarm)\b", re.IGNORECASE)  # the name of a timer
SOUND_ALIKE_WORDS = re.compile(r"\b(" + "|".join(SOUND_ALIKES) + r")\b", re.IGNORECASE)


def fix_sound_alikes(text: str) -> str:
    """ "What chime is it?" -> "What time is it?"."""
    if STOVE_TIMER.search(text):
        return text
    return SOUND_ALIKE_WORDS.sub(lambda word: SOUND_ALIKES[word[0].lower()], text)


def fix_swapped_letters(text: str, known: Iterable[str]) -> str:
    """ "udpate yourslef" -> "update yourself": a word with the same first letter and the same letters as one
    of the words commands are made of. Never a guess about a word that is only similar."""
    right = {(word[0], *sorted(word)): word for word in known if len(word) >= SWAPPED_FROM}

    def fix(word: re.Match) -> str:
        said = word[0].lower()
        return right.get((said[0], *sorted(said)), word[0])

    return re.sub(rf"[^\W\d_]{{{SWAPPED_FROM},}}", fix, text)


# Small words around a command: "Uh, can you open Notepad please".
SMALL_WORDS_FIRST = re.compile(
    r"^(?:(?:uh|um|yeah|yes|okay|ok|great|cool|nice|perfect|alright|thanks|thank you|so|now|and|hey|jarvis|please|"
    r"just|i mean|can you|could you|"
    r"would you|i want you to)\b[,.]? *)+", re.IGNORECASE)
SMALL_WORDS_LAST = re.compile(r"(?:,? (?:please|for me|right now|now|jarvis))+[.!?]*$", re.IGNORECASE)
SEVERAL = re.compile(r",? and then |,? and |,? then |, ", re.IGNORECASE)


def without_small_words(text: str) -> str:
    return SMALL_WORDS_LAST.sub("", SMALL_WORDS_FIRST.sub("", text.strip()))


# Only politeness and the name: "Can you turn the volume up, please?" -> "turn the volume up".
# Unlike the small words above, never "okay", "yes", "no", "and" or "now", which can change what is
# meant, so a "confirm" intent may match it too (it still asks before anything happens).
COURTESY_FIRST = re.compile(r"^(?:(?:hey|jarvis|uh|um|please|can you|could you|would you|will you)"
                            r"\b[,.]? *)+", re.IGNORECASE)
COURTESY_LAST = re.compile(r"(?:,? (?:please|for me|jarvis))+[.!?]*$", re.IGNORECASE)


def without_courtesy(text: str) -> str:
    return COURTESY_LAST.sub("", COURTESY_FIRST.sub("", without_name(text.strip())))


FOLLOW_UP_SECS = 120
DAY_WORD = (r"(?:today|tomorrow|tonight|yesterday|(?:on |next |this )?(?:monday|tuesday|wednesday|thursday|"
            r"friday|saturday|sunday)|(?:this|next) (?:week|weekend|month))")
ASKS_ON = re.compile(r"^(?:and|what about|how about|and what about|or)[, ]+(?P<rest>.+?)[.?!]*$", re.IGNORECASE)
ANOTHER = re.compile(r"^(?:(?:another|one more|one)(?: one)? )?for (?P<what>.+)$", re.IGNORECASE)


def follow_ups(before: str, text: str) -> list[str]:
    """What a short follow-up could mean after the sentence before it:
    "What's on my calendar today?" + "and tomorrow?" -> "What's on my calendar tomorrow"."""
    found = ASKS_ON.match(text.strip())
    if not found:
        return []
    before, rest = before.strip().rstrip(".?!"), found["rest"]
    if re.fullmatch(DAY_WORD, rest, re.IGNORECASE):
        if re.search(rf"\b{DAY_WORD}\b", before, re.IGNORECASE):
            return [re.sub(rf"\b{DAY_WORD}\b", lambda _: rest, before, count=1, flags=re.IGNORECASE)]
        return [f"{before} {rest}"]
    if another := ANOTHER.match(rest):
        return [re.sub(r"\bfor .+$", lambda _: f"for {another['what']}", before, flags=re.IGNORECASE)]
    place = re.sub(r"^in ", "", rest, flags=re.IGNORECASE)
    if re.search(r"\bin [A-Z]", before) and place[:1].isupper():
        return [re.sub(r"\bin [A-Z].*$", lambda _: f"in {place}", before)]
    return []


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
        self.last: tuple[float, str, str] | None = None  # the last instant answer: when, sentence, plugin

    def own_command(self, text: str) -> dict | None:
        """What the user's own instant command runs (core/instant.py), if the sentence is one."""
        settings = getattr(self.manager, "app_settings", None)
        return settings.get(instant.SETTING).get(instant.plain(without_courtesy(text))) if settings else None

    async def run_own_command(self, text: str) -> RouterReply | None:
        command = self.own_command(text)
        tool = command and self.manager.tools().get(command["tool"])
        if not tool or tool[1].risk != "safe":
            return None
        result = await self.go_on(self.manager.run_tool(command["tool"], dict(command["args"])), command["tool"], text)
        if not instant.speakable(result):
            return None
        return RouterReply(result.content, plugin=tool[0].name)

    async def go_on(self, work, name: str, text: str):
        """Runs an instant command. It goes on when the user talks meanwhile (brain/unfinished.py)."""
        unfinished = getattr(self.confirm, "unfinished", None)
        if not unfinished:
            return await work
        return await unfinished.run(work, name, said=text, request=getattr(self.manager, "current_request", None))

    def follow_up(self, text: str) -> str:
        """ "And tomorrow?" after an instant answer: the sentence before with the new day, place or
        length in it, when the same plugin understands that. Otherwise the text as it is."""
        previous, self.last = self.last, None
        if not previous or time.monotonic() - previous[0] > FOLLOW_UP_SECS:
            return text
        for sentence in follow_ups(previous[1], text):
            found = self.manager.match(sentence)
            if found and found[0].name == previous[2] and found[1].risk == "safe":
                return sentence
        return text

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

    def safe_match(self, text: str):
        """Only actions that need no yes: with words left out, "Okay, close it" could mean
        something other than the window in front, so Claude decides."""
        found = self.manager.match(text)
        return found if found and found[1].risk == "safe" else None

    async def answer_several(self, text: str) -> RouterReply | None:
        """ "Next one and volume down": runs both, if every part is a quick command."""
        parts = [without_small_words(part) for part in SEVERAL.split(text)]
        found = [self.safe_match(part) for part in parts]
        if len(parts) < 2 or not all(match and match[1].quick for match in found):
            return None

        async def run_all() -> str | None:
            replies = []
            for match in found:
                reply = await self.manager.run_intent(*match)
                if reply is None and not replies:
                    return None
                replies.append(reply or "")
            return " ".join(filter(None, replies))

        said = await self.go_on(run_all(), self.name_of(*found[0][:2]), text)
        return None if said is None else RouterReply(said, plugin=found[0][0].name)

    def find(self, text: str):
        """The intent a sentence means: as it is, or with small words or sound-alikes put right."""
        nameless = without_name(text)  # "Jervis, can you hear me?": the name, also a little misheard
        return (self.manager.match(text) or (nameless != text and self.manager.match(nameless))
                or self.safe_match(without_small_words(text))
                or self.manager.match(without_courtesy(text))
                or self.manager.match(fix_sound_alikes(text))
                or self.manager.match(fix_swapped_letters(text, self.manager.command_words())))

    def route(self, text: str) -> str:
        """Where the sentence would go, without doing anything: "instant", "asks" (instant after
        a yes) or "ai". A handler can still hand it to Claude when it runs."""
        found = self.find(text)
        if not found and self.own_command(text):
            return "instant"
        if found:
            return "asks" if self.asks(found) else "instant"
        parts = [self.safe_match(without_small_words(part)) for part in SEVERAL.split(text)]
        return "instant" if len(parts) > 1 and all(part and part[1].quick for part in parts) else "ai"

    @staticmethod
    def name_of(info, intent) -> str:
        return f"{info.name}__{getattr(intent.handler, '__name__', 'intent')}"

    def asks(self, found) -> bool:
        """Whether this command asks for a yes (small things don't, brain/confirm.py)."""
        info, intent, match = found
        return intent.risk == "confirm" and not is_small(self.name_of(info, intent), match.groups, self.manager)

    async def answer(self, text: str) -> RouterReply | None:
        """The reply for a matching intent, or None when Claude should answer (no intent
        matched, or the intent's handler returned None: "that's not for me after all")."""
        if (getattr(self.manager, "current_request", None) or {}).get("late"):
            return None  # Claude may only look things up for it (core/late.py)
        text = self.follow_up(self.weather_follow_up(text))
        found = self.find(text)
        if not found:
            return await self.run_own_command(text) or await self.answer_several(without_small_words(text))
        info, intent, match = found
        tool_key, asks = self.name_of(info, intent), self.asks(found)
        if intent.risk == "confirm" and (problem := info.plugin.not_ready()):
            return RouterReply(problem, plugin=info.name)
        if intent.risk == "confirm" and intent.prepare:
            clarification = intent.prepare(match)
            if clarification == LET_CLAUDE:
                return None
            if clarification:
                return RouterReply(clarification, plugin=info.name)
        if asks:
            prompt = CONFIRM_INTENT_PROMPT
            if intent.confirm_prompt:
                groups = {key: value or "" for key, value in match.groups.items()}
                prompt = f"{intent.confirm_prompt.format(**groups)} Say yes or no."
            prompt = self.confirm.with_doubt(prompt, intent.preview(match) if intent.preview else "")
            left_undone = "" if from_away(self.manager) else self.confirm.make_room(tool_key)
            if self.confirm.voice_waiting:
                return RouterReply("Another action is waiting for your answer.", plugin=info.name)
            self.confirm.ask(PendingAction(
                prompt=prompt,
                run=lambda: self.manager.run_intent(info, intent, match),
                from_tool=False,
                preview=intent.preview(match) if intent.preview else "",
                tool=tool_key,
                target=match.groups.get("device", "") or "",
                request_id=getattr(self.confirm, "request_id", "") or "",
            ))
            return RouterReply(left_undone + prompt, needs_confirmation=True, plugin=info.name)
        reply = await self.go_on(self.manager.run_intent(info, intent, match), tool_key, text)
        if (reply and info.name == "weather" and "city" not in match.groups
                and reply.startswith(("Tomorrow:", "It's "))):
            self.forecast = (time.monotonic(), match.groups.get("place", ""),
                             match.groups.get("day", "today"))
        if reply is None:
            return None
        self.last = (time.monotonic(), text, info.name)
        return RouterReply(reply, plugin=info.name)

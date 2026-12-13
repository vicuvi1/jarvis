"""Confirm gate: risky actions run only after the user says yes. Enforced here, not by the LLM."""
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

YES_WORD = (r"(yes|yeah|yep|yup|sure|ok|okay|of course|absolutely|definitely|do it|do that|go ahead|"
            r"confirm|confirmed|please do|correct)")
YES = re.compile(
    rf"{YES_WORD}(,? (please|thanks|thank you|do it|go ahead|that's right|{YES_WORD}))*",
    re.IGNORECASE,
)
# "Yeah, I said yes": the user repeating their answer.
SAID = re.compile(r"^(?:(?:yeah|yes|ok|okay|no),? )?(?:i )?said,? (?=yes|yeah|ok)", re.IGNORECASE)
# "Yes, save it": a yes that repeats the action. The verb must mean what the question asked,
# so "okay, close it" never confirms sending an email.
YES_AND_VERB = re.compile(
    rf"{YES_WORD},?( please,?)? (?P<verb>\w+) (it|that|this|them|those|these|all|both|all of (it|them))"
    r"( now)?(,? please)?", re.IGNORECASE)
QUESTION_START = {"should", "shall", "do", "want", "you", "me", "i", "to", "okay", "really"}
SAME_ACTION = [
    {"save", "remember", "update", "note", "add"},
    {"close", "quit"},
    {"delete", "remove", "forget", "clear"},
    {"open", "start", "run", "launch"},
]
NO = re.compile(
    r"^(no|nope|nah|don't|do not|cancel|stop|never ?mind|not now)\b", re.IGNORECASE
)
# Words around a stop command that don't change it: "Okay, just stop talking and listen."
FILLER = re.compile(
    r"\b(oh|uh|um|ah|okay|ok|yeah|no|hey|jarvis|just|please|now|already|can you|could you|"
    r"would you|will you|i said|i mean|yourself|my god|the fuck|fucking|and listen( to me)?|"
    r"for a (second|minute|moment|bit))\b"
)
STOP_PHRASE = (r"(stop(ped|s| it| that)?( talking| speaking)?|still|stove|"
               r"(wait|hold on|hang on)( a (second|sec|minute|moment))?|((be|go|keep|stay) )?quiet|silence|shush|"
               r"shut( up)?|never ?mind|cancel|(that's )?enough)")
PROTOCOL_STOP = re.compile(r"(?:abort|halt|stop|cancel)(?: (?:the )?protocol)?")
STOP = re.compile(rf"{STOP_PHRASE}( {STOP_PHRASE})*")
NO_NO_NO = re.compile(r"no( no){2,}")
# Said to show you heard the answer: a person says nothing back.
ACKNOWLEDGED = re.compile(
    r"(okay|ok|alright|all right|very|good|great|nice|cool|perfect|fine|thanks|thank you|so much|"
    r"got it|i see|sounds good|jarvis| )+")
# The start of a sentence that never came: wait for the rest.
UNFINISHED = re.compile(r"(okay|ok|and|but|so|well|um|uh|then|i mean|because|would you|can you|"
                        r"could you| )+")
# "Now search for lofi beats and": these words never end a sentence.
CUT_SHORT = re.compile(r".+ (and|or|but|the|a|an|my|your|because|if|put it|set it to)")
EXPIRES_AFTER_SECS = 60


@dataclass
class PendingAction:
    """An action waiting for a yes. run() does it and returns the result text.
    from_tool: True when Claude asked for it (the result goes back to Claude).
    preview: what exactly will happen, for the window only (the whole email).
    declined: called when the user says no or talks about something else instead (a background
    job waiting for this answer goes on without it)."""

    prompt: str
    run: Callable[[], Awaitable[str]]
    from_tool: bool
    preview: str = ""
    created: float = field(default_factory=time.monotonic)
    declined: Callable[[], None] | None = None


class ConfirmGate:
    """Holds at most one action waiting for the user's yes or no.
    on_change(prompt, preview) is called with the question when one is asked, and with None when it
    is answered or dropped (the window shows Yes / No buttons meanwhile)."""

    def __init__(self, on_change: Callable[[str | None, str], None] | None = None):
        self._pending: PendingAction | None = None
        self.on_change = on_change

    def ask(self, action: PendingAction) -> bool:
        if self.pending:
            return False
        self._pending = action
        if self.on_change:
            self.on_change(action.prompt, action.preview)
        return True

    @property
    def pending(self) -> PendingAction | None:
        if self._pending and time.monotonic() - self._pending.created > EXPIRES_AFTER_SECS:
            self._pending = None
        return self._pending

    def take(self) -> PendingAction | None:
        """Return the pending action and forget it."""
        had_one = self._pending is not None
        action, self._pending = self.pending, None
        if had_one and self.on_change:
            self.on_change(None, "")
        return action


def is_yes(text: str, question: str = "") -> bool:
    """Only a plain yes ("yes", "okay, do it"): "okay, never mind, don't" is not a yes.
    question: what was asked; then "yes, save it" counts too when it asked about saving."""
    text = SAID.sub("", text.strip().rstrip(".!"))
    if YES.fullmatch(text):
        return True
    match = YES_AND_VERB.fullmatch(text)
    if not match:
        return False
    verb = match["verb"].lower()
    same = next((group for group in SAME_ACTION if verb in group), {verb})
    asked_verb = next((word for word in re.findall(r"\w+", question.lower())
                       if word not in QUESTION_START), "")
    return asked_verb in same


def words_only(text: str) -> str:
    return " ".join(re.sub(r"[^\w']+", " ", text.lower().replace("’", "'")).split())


def is_no(text: str) -> bool:
    return bool(NO.match(text.strip()))


def is_stop(text: str) -> bool:
    """A whole sentence that only asks Jarvis to be quiet: "stop the timer" is not. "Still" and
    "stove" alone count: that is how a short "stop" is often heard."""
    words = words_only(text)
    command = " ".join(FILLER.sub(" ", words).split())
    return bool(STOP.fullmatch(command) or PROTOCOL_STOP.fullmatch(command)
                or NO_NO_NO.fullmatch(words))


def interruption_stop(text: str) -> bool:
    """A known Parakeet mistake, only for an interruption of actual speech."""
    return words_only(text) in {"okay it's not", "ok it's not", "let me finish",
                                "wait a sec", "hold that thought", "one moment", "hang on a sec"}


def needs_no_answer(text: str, jarvis_asked: bool) -> bool:
    """ "Okay, very good, thank you" a lone "Okay, so" or "Open the": better to stay quiet and listen.
    jarvis_asked: Jarvis's last words were a question, so "okay" is an answer to it."""
    words = words_only(text)
    if not words or text.strip().endswith("?"):
        return False
    if ACKNOWLEDGED.fullmatch(words):
        return not jarvis_asked
    return bool(UNFINISHED.fullmatch(words) or CUT_SHORT.fullmatch(words))

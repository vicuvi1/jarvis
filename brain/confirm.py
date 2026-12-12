"""Confirm gate: risky actions run only after the user says yes. Enforced here, not by the LLM."""
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

YES_WORD = r"(yes|yeah|yep|yup|sure|ok|okay|do it|go ahead|confirm|confirmed|please do|correct)"
YES = re.compile(
    rf"{YES_WORD}(,? (please|thanks|thank you|do it|go ahead|that's right|{YES_WORD}))*",
    re.IGNORECASE,
)
NO = re.compile(
    r"^(no|nope|nah|don't|do not|cancel|stop|never ?mind|not now)\b", re.IGNORECASE
)
# Words around a stop command that don't change it: "Okay, just stop talking and listen."
FILLER = re.compile(
    r"\b(oh|uh|um|ah|okay|ok|yeah|no|hey|jarvis|just|please|now|already|can you|could you|"
    r"would you|will you|i said|i mean|yourself|my god|the fuck|fucking|and listen( to me)?|"
    r"for a (second|minute|moment|bit))\b"
)
STOP_PHRASE = (r"(stop(ped|s| it| that)?( talking| speaking)?|((be|go|keep|stay) )?quiet|silence|shush|"
               r"shut( up)?|never ?mind|cancel|(that's )?enough)")
STOP = re.compile(rf"{STOP_PHRASE}( {STOP_PHRASE})*")
EXPIRES_AFTER_SECS = 60


@dataclass
class PendingAction:
    """An action waiting for a yes. run() does it and returns the result text.
    from_tool: True when Claude asked for it (the result goes back to Claude)."""

    prompt: str
    run: Callable[[], Awaitable[str]]
    from_tool: bool
    created: float = field(default_factory=time.monotonic)


class ConfirmGate:
    """Holds at most one action waiting for the user's yes or no.
    on_change(prompt) is called with the question when one is asked, and with None when it
    is answered or dropped (the window shows Yes / No buttons meanwhile)."""

    def __init__(self, on_change: Callable[[str | None], None] | None = None):
        self._pending: PendingAction | None = None
        self.on_change = on_change

    def ask(self, action: PendingAction):
        self._pending = action
        if self.on_change:
            self.on_change(action.prompt)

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
            self.on_change(None)
        return action


def is_yes(text: str) -> bool:
    """Only a plain yes ("yes", "okay, do it"): "okay, never mind, don't" is not a yes."""
    return bool(YES.fullmatch(text.strip().rstrip(".!")))


def is_no(text: str) -> bool:
    return bool(NO.match(text.strip()))


def is_stop(text: str) -> bool:
    """A whole sentence that only asks Jarvis to be quiet: "stop the timer" is not."""
    words = re.sub(r"[^\w']+", " ", text.lower().replace("’", "'"))
    return bool(STOP.fullmatch(" ".join(FILLER.sub(" ", words).split())))

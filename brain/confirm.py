"""Confirm gate: risky actions run only after the user says yes. Enforced here, not by the LLM."""
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

YES = re.compile(
    r"^(yes|yeah|yep|yup|sure|ok|okay|do it|go ahead|confirm|confirmed|please do|correct)\b",
    re.IGNORECASE,
)
NO = re.compile(
    r"^(no|nope|nah|don't|do not|cancel|stop|never ?mind|not now)\b", re.IGNORECASE
)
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
    """Holds at most one action waiting for the user's yes or no."""

    def __init__(self):
        self._pending: PendingAction | None = None

    def ask(self, action: PendingAction):
        self._pending = action

    @property
    def pending(self) -> PendingAction | None:
        if self._pending and time.monotonic() - self._pending.created > EXPIRES_AFTER_SECS:
            self._pending = None
        return self._pending

    def take(self) -> PendingAction | None:
        """Return the pending action and forget it."""
        action, self._pending = self.pending, None
        return action


def is_yes(text: str) -> bool:
    return bool(YES.match(text.strip()))


def is_no(text: str) -> bool:
    return bool(NO.match(text.strip()))

"""The approval inbox: every action waiting for the user's yes, from any source at once.

A voice turn, a background job, a protocol or a schedule opens an approval. Many can be open.
Each one ends exactly once: yes (run), no, expired or cancelled. Whatever the ending, a caller
that waits is told (declined), so nothing waits forever. The open list goes to the window on
bus topic "approvals" after every change; table `approvals` keeps the history.
"""
import asyncio
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field

from core.db import log_tool_call

VOICE_SECS = 60
BACKGROUND_SECS = 30 * 60
SMALL_WORDS = {"the", "a", "an", "one", "to", "for", "my", "that", "this", "it", "please", "yes",
               "no", "approve", "decline", "reject", "of", "about", "and", "or", "i", "you", "me",
               "we", "us", "should", "shall", "may", "do", "with", "in", "on", "at", "is"}


# While an approved action runs: the turn that asked for it ({"request_id", "channel"}).
approved_request: ContextVar[dict | None] = ContextVar("approved_request", default=None)

# Remote approvals (phone companion and Telegram): only for background jobs, protocols and
# schedules, never for payments, deleting or calls.
PHONE_SOURCES = ("job", "protocol", "schedule")
NEVER_FROM_PHONE = {"hidden_browser__press_final"}
RISKY = re.compile(
    r"\b(pay|payment|paid|purchase|buy|order|checkout|check out|transfer|money|"
    r"donate|subscribe|subscription|delete|deleting|remove|trash|erase|wipe|"
    r"call|calls|dial|phone call|"
    r"pl[aă]t\w*|cump[aă]r\w*|comand\w*|doneaz\w*|abon\w*|"
    r"[sșş]terg\w*|elimin\w*|sun[aă])\b|__delete|__call",
    re.IGNORECASE,
)


def phone_may_answer(approval: dict) -> bool:
    """True when an approval is safe to confirm remotely (with PIN) from Companion or Telegram."""
    words = " ".join(str(approval.get(key) or "") for key in ("tool", "summary", "target"))
    return (
        approval.get("source") in PHONE_SOURCES
        and approval.get("tool") not in NEVER_FROM_PHONE
        and not RISKY.search(words)
    )


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class PendingAction:
    """An action waiting for a yes. run() does it and returns the result text.
    from_tool: True when Claude asked for it in this conversation (the result goes back to Claude).
    preview: what exactly will happen, for the window only (the whole email).
    declined: called once when it ends without a yes (no, expired, cancelled), so a background
    job waiting for this answer goes on without it.
    source: voice, job, protocol, schedule. job_id: the background job that asked, if any."""

    prompt: str
    run: Callable[[], Awaitable[str]]
    from_tool: bool
    preview: str = ""
    created: float = field(default_factory=time.monotonic)
    declined: Callable[[], None] | None = None
    source: str = "voice"
    job_id: str | None = None
    tool: str = ""
    target: str = ""
    request_id: str = ""
    expires_in: float | None = None
    id: str = field(default_factory=new_id)

    @property
    def summary(self) -> str:
        return self.prompt.removesuffix(" Say yes or no.")

    def view(self) -> dict:
        """What the window shows of it."""
        return {"id": self.id, "summary": self.summary, "preview": self.preview,
                "source": self.source, "job_id": self.job_id, "tool": self.tool,
                "target": self.target, "expires": time.time() + self.left()}

    def left(self) -> float:
        return max(0.0, self.created + self.expires_in - time.monotonic())


class Approvals:
    """The open approvals, newest last. db: the main database (table approvals), bus: the
    event bus, or None in tests."""

    def __init__(self, db=None, bus=None):
        self.db = db
        self.bus = bus
        self.open: list[PendingAction] = []
        self.timers: dict[str, asyncio.TimerHandle] = {}
        self.listeners: list[Callable[[], None]] = []
        self.voice_unanswered_at = float("-inf")
        if db is not None:
            db.execute("CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, request_id TEXT, "
                       "job_id TEXT, source TEXT, tool TEXT, summary TEXT, preview TEXT, "
                       "target TEXT, created REAL, expires REAL, state TEXT, answered_via TEXT, "
                       "answered_at REAL)")
            db.execute("UPDATE approvals SET state='expired', answered_at=? WHERE state='open'",
                       (time.time(),))

    def add(self, action: PendingAction) -> str:
        """Open an approval. Its timer ends it as expired."""
        if action.expires_in is None:
            action.expires_in = VOICE_SECS if action.source == "voice" else BACKGROUND_SECS
        self.open.append(action)
        try:
            loop = asyncio.get_running_loop()
            self.timers[action.id] = loop.call_later(action.left(), self.expire, action.id)
        except RuntimeError:
            pass
        if self.db is not None:
            self.db.execute(
                "INSERT INTO approvals (id, request_id, job_id, source, tool, summary, preview, "
                "target, created, expires, state) VALUES (?,?,?,?,?,?,?,?,?,?, 'open')",
                (action.id, action.request_id, action.job_id, action.source, action.tool,
                 action.summary, action.preview, action.target, time.time(),
                 time.time() + action.expires_in))
        self.changed()
        return action.id

    def get(self, approval_id: str) -> PendingAction | None:
        self.expire_due()
        return next((a for a in self.open if a.id == approval_id), None)

    def take(self, approval_id: str, state: str = "yes", via: str = "voice") -> PendingAction | None:
        """Close one approval and return it: the caller runs it on a yes. Any other state
        (no, expired, cancelled) calls declined."""
        action = self.get(approval_id)
        if action and via in ("phone", "telegram") and not phone_may_answer(action.view()):
            return None
        if action:
            self.close(action, state, via)
        return action

    def close(self, action: PendingAction, state: str, via: str):
        self.open.remove(action)
        if action.source == "voice" and state in ("expired", "cancelled"):
            self.voice_unanswered_at = time.monotonic()
        if timer := self.timers.pop(action.id, None):
            timer.cancel()
        if self.db is not None:
            self.db.execute("UPDATE approvals SET state=?, answered_via=?, answered_at=? WHERE id=?",
                            (state, via, time.time(), action.id))
            if action.tool:
                plugin, _, tool = action.tool.partition("__")
                log_tool_call(self.db, plugin, tool, {},
                              {"yes": "approved", "no": "declined"}.get(state, state))
        if state != "yes" and action.declined:
            action.declined()
        self.changed()

    def expire(self, approval_id: str):
        self.take(approval_id, "expired", "")

    def expire_due(self):
        for action in [a for a in self.open if a.left() <= 0]:
            if action in self.open:  # closing one tells listeners, who may end the next one here
                self.close(action, "expired", "")

    def cancel(self, predicate) -> int:
        """Cancel every open approval for which predicate(action) is true."""
        found = [a.id for a in self.open if predicate(a)]
        for approval_id in found:
            self.take(approval_id, "cancelled", "")
        return len(found)

    def cancel_for_job(self, job_id: str) -> int:
        return self.cancel(lambda a: a.job_id == job_id)

    def open_list(self) -> list[dict]:
        self.expire_due()
        return [a.view() for a in self.open]

    def newest(self, source: str | None = None) -> PendingAction | None:
        self.expire_due()
        return next((a for a in reversed(self.open) if source in (None, a.source)), None)

    def find(self, words: str) -> list[PendingAction]:
        """The open approvals whose summary shares the most words with what the user said
        ("the email", "the dentist one"). Several when it is a tie, none when nothing matches."""
        wanted = {w for w in re.findall(r"\w+", words.lower()) if w not in SMALL_WORDS}
        wanted |= {w.rstrip("s") for w in wanted}
        scored = []
        for action in self.open:
            have = set(re.findall(r"\w+", action.summary.lower()))
            have |= {w.rstrip("s") for w in have}
            scored.append((len(wanted & have), action))
        best = max((score for score, _ in scored), default=0)
        return [action for score, action in scored if score and score == best]

    def changed(self):
        for listener in list(self.listeners):
            listener()
        if self.bus is None:
            return
        try:
            asyncio.get_running_loop().create_task(self.bus.publish("approvals", self.open_list()))
        except RuntimeError:
            pass

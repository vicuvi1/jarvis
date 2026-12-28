"""What goes on when the user talks over Jarvis while it does something.

Talking ends the answer: Pipecat cancels the tool call. Looking something up ends with it, but an
action (a song, a document, an app) goes on. When it is over the engine hears of it (on_over): the
window shows how it ended, Claude finds the result where the cancelled call was, and the user is
told when it matters. "Stop" ends the actions the user talked over, as far as that still helps.
"""
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from core.approvals import approved_request
from core.loops import spawn
from core.plugin import ToolResult
from core.receipts import detail
from core.work import only_reads, step_title

# These change nothing either, though their names don't say so (core/work.py only_reads).
LOOKUPS = frozenset({
    "briefing__evening", "briefing__week", "calls__recent", "clipboard__history", "companion__phone_notifications",
    "files__look", "hidden_browser__look", "housekeeping__health", "inbox__piles", "inbox__triage",
    "money__safe_to_spend", "morning__sleep_log", "pc_health__look", "people__lookup", "protocols__templates",
    "quick__calculate", "quick__convert", "screen__look", "second_opinion__ask", "selfcheck__run", "study__decks",
})
STILL_RUNNING = ("Still running: the app goes on with this although the user spoke. Don't call it again; its "
                 "result will stand here.")
STOPPED = "The user said stop while this ran. It may be done, or partly."


def is_lookup(name: str) -> bool:
    return only_reads(name) or name in LOOKUPS


@dataclass(eq=False)
class Action:
    """Something that runs now. call_id: Claude's tool call; said: the sentence of an instant command.
    left: the user talked over it, and how it ended is still to be told. together: nobody said anything
    after all (a noise), so the answer goes on once all of these are over. tell_phone: the phone that
    asked waits for how it ended."""
    name: str
    running: asyncio.Future
    call_id: str = ""
    said: str = ""
    request: dict = field(default_factory=dict)
    left: bool = False
    stopped: bool = False
    together: list = field(default_factory=list)
    tell_phone: bool = False

    @property
    def result(self) -> ToolResult:
        if self.running.cancelled():
            return ToolResult(STOPPED, is_error=True, reason="unknown_outcome")
        if error := self.running.exception():
            return ToolResult(f"The tool failed: {error}", is_error=True)
        result = self.running.result()
        return result if isinstance(result, ToolResult) else ToolResult(result or "")

    def told(self) -> str:
        """What the user hears about it later: that it failed, or that something was made or written
        down (it has a receipt). A song or an app they notice themselves."""
        title, result = step_title(self.name).lower(), self.result
        if result.is_error:
            return f"I couldn't finish this: {title}. {result.content[:200]}"
        if result.receipt:
            return f"That's done: {(detail(result.receipt) or title).rstrip('.')}."
        return ""


class Unfinished:
    """The actions that run right now, for one conversation."""

    def __init__(self):
        self.actions: list[Action] = []
        self.on_over: Callable[[Action], Awaitable[None]] | None = None

    async def run(self, work: Awaitable, name: str, *, call_id: str = "", said: str = "",
                  request: dict | None = None, hand_over: Callable[[object], Awaitable[None]] | None = None):
        """The result of work. hand_over(result) gives it to Claude; one that didn't get that far
        because the user talked is told later, like the others."""
        request = dict(approved_request.get() or request or {})

        async def as_part_of_its_request():
            if request:
                approved_request.set(request)  # a newer question must not take its place
            return await work

        action = Action(name, asyncio.ensure_future(as_part_of_its_request()), call_id, said, request)
        self.actions.append(action)
        try:
            result = await asyncio.shield(action.running)
            if hand_over:
                await hand_over(result)
        except asyncio.CancelledError:
            if not said and is_lookup(name):
                action.running.cancel()
                self.actions.remove(action)
            else:
                action.left = True
                spawn(self.follow(action), f"{name}, which the user talked over")
            raise
        except BaseException:
            self.actions.remove(action)
            raise
        self.actions.remove(action)
        return result

    async def follow(self, action: Action):
        await asyncio.wait({action.running})
        self.actions.remove(action)
        if self.on_over:
            await self.on_over(action)

    def goes_on(self, call_id: str) -> bool:
        """Whether this tool call is an action that doesn't end when the user talks."""
        return any(action.call_id == call_id and not is_lookup(action.name) for action in self.actions)

    def of_request(self, request_id: str) -> list[Action]:
        return [action for action in self.actions
                if request_id and action.request.get("request_id") == request_id and not is_lookup(action.name)]

    @property
    def left(self) -> list[Action]:
        return [action for action in self.actions if action.left]

    def stop(self):
        for action in self.left:
            action.stopped = True
            action.running.cancel()


def with_results(messages: list, results: dict[str, str]) -> list:
    """The conversation with the real results of these tool calls (by id)."""
    return [{**message, "content": results[message["tool_call_id"]]}
            if isinstance(message, dict) and message.get("role") == "tool" and message.get("tool_call_id") in results
            else message for message in messages]

"""Undo: "undo that" reverses the last action that can be reversed.

A plugin that just did something reversible publishes an undo step on the bus:

    await self.ctx.bus.publish("undoable", {"what": "the note is deleted",
                                            "tool": "notes__delete_note",
                                            "args": {"id": 4}})

A step is always one tool call, and "what" says how things are after it ran. An optional
"refuse" is a function that says why it can't be undone any more, or "". There is one
slot: a newer step replaces the older one, and it is forgotten after five minutes.

If the tool is "safe" it runs at once. If it is "confirm" (undoing a new note means deleting
it) it is never run from here: Claude is told which tool to call, and the app asks the user
for a yes as it does for every such call.
"""
import json
import time

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

UNDO_WITHIN_SECS = 300
NOTHING_TO_UNDO = "There is nothing to undo."
FAILED = "I couldn't undo that."


class UndoPlugin(BasePlugin):
    """Keeps the newest undo step and runs it on "undo that"."""

    async def setup(self):
        self.step: dict | None = None
        self.step_at = 0.0
        self.undoing = False
        self.unsubscribe = self.ctx.bus.subscribe("undoable", self.remember)

    async def teardown(self):
        self.unsubscribe()

    async def remember(self, step: dict):
        """Steps published while an undo runs are its own echo ("set the volume back" is
        itself a volume change): they are not kept."""
        if not self.undoing:
            self.step, self.step_at = step, time.monotonic()
            await self.show(step["what"])

    async def show(self, what: str | None):
        """The window has an Undo button while there is something to undo."""
        await self.ctx.bus.publish("can_undo", {"what": what, "secs": UNDO_WITHIN_SECS})

    def fresh_step(self) -> dict | None:
        if self.step and time.monotonic() - self.step_at > UNDO_WITHIN_SECS:
            self.step = None
        return self.step

    async def refusal(self, step: dict) -> str:
        """Why this step must not run any more, or "". A refused step is forgotten."""
        reason = step["refuse"]() if "refuse" in step else ""
        if reason:
            self.step = None
            await self.show(None)
        return reason

    def is_safe(self, step: dict) -> bool:
        return step["tool"] in self.ctx.safe_tools()

    async def run(self, step: dict) -> bool:
        """Run a "safe" step. The slot is emptied first: an action is undone only once."""
        self.step, self.undoing = None, True
        await self.show(None)
        try:
            result = await self.ctx.run_tool(step["tool"], step["args"])
        finally:
            self.undoing = False
        return not result.is_error

    def intents(self) -> list[Intent]:
        return [Intent(
            patterns=[r"undo(?: (?:that|this|it))?(?: please)?",
                      r"(?:take|change) (?:that|it) back",
                      r"revert (?:that|it)"],
            handler=self.undo_intent,
            examples=["Undo that", "Undo", "Take that back"],
        )]

    def tools(self) -> list[Tool]:
        return [Tool(
            name="last",
            description="Undo the last thing Jarvis did that can be reversed: a volume or "
                        "mute change, do not disturb, a note or timer just added, a routine "
                        "just saved or deleted, text just replaced. Call it when the user "
                        "wants to undo or take back what just happened. It either undoes "
                        "it at once, or names the one tool call that undoes it: make that "
                        "call right away, the app asks the user for a yes.",
            input_schema={"type": "object", "properties": {}},
            handler=self.undo_tool,
        )]

    async def undo_intent(self, match: IntentMatch) -> str | None:
        """None hands a step that needs a yes to Claude, which gets it from undo__last."""
        step = self.fresh_step()
        if not step:
            return NOTHING_TO_UNDO
        if reason := await self.refusal(step):
            return reason
        if not self.is_safe(step):
            return None
        return f"Undone: {step['what']}." if await self.run(step) else FAILED

    async def undo_tool(self, args: dict) -> ToolResult:
        step = self.fresh_step()
        if not step:
            return ToolResult("Nothing can be undone: no reversible action in the last "
                              "five minutes.")
        if reason := await self.refusal(step):
            return ToolResult(f"Not undone: {reason}", is_error=True)
        if self.is_safe(step):
            if await self.run(step):
                return ToolResult(f"Undone: {step['what']}.")
            return ToolResult("The undo failed.", is_error=True)
        self.step = None
        await self.show(None)
        return ToolResult(f"Not undone yet. To undo it, call {step['tool']} with "
                          f"{json.dumps(step['args'])} now. The app asks the user for a yes.")

"""The brain part of the Pipecat pipeline, shared by the voice engine and the text REPL:

    transcript -> RouterProcessor -> user aggregator -> Claude Haiku (plugin tools) -> ...
                                                                   ... -> assistant aggregator
"""
from collections.abc import Callable
from dataclasses import dataclass

from pipecat.frames.frames import LLMMessagesAppendFrame, TranscriptionFrame, TTSSpeakFrame
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.turns.user_start.external_user_turn_start_strategy import (
    ExternalUserTurnStartStrategy,
)
from pipecat.turns.user_stop.external_user_turn_stop_strategy import ExternalUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from brain.confirm import ConfirmGate, PendingAction, is_no, is_stop, is_yes
from brain.router import Router
from brain.tool_bridge import register_tools, tools_schema
from core.plugin_manager import PluginManager
from voice.speech import make_llm

DECLINED_REPLY = "Okay, I won't."
DECLINED_NOTE = "[The user said no. The action did not run.]"
CANCELLED_NOTE = "[The user didn't answer the confirmation, so that action was cancelled and did not run.]"


class RouterProcessor(FrameProcessor):
    """Sits between the STT and the user aggregator and looks at each transcript:

    - an action waits for confirmation: a yes runs it, a no cancels it (neither reaches
      Claude); anything else cancels it and is handled as a new request
    - "stop", "never mind"...: nothing is said (pressing the talk key already silenced Jarvis)
    - a plugin intent matches: Jarvis speaks the plugin's reply and Claude is skipped
      (the exchange is still written to Claude's context, so follow-ups make sense)
    - otherwise the transcript goes on to Claude
    """

    def __init__(self, router: Router, confirm: ConfirmGate, on_say: Callable[[str], None]):
        super().__init__()
        self.router = router
        self.confirm = confirm
        self.on_say = on_say

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        is_transcript = isinstance(frame, TranscriptionFrame) and frame.text.strip()
        downstream = direction == FrameDirection.DOWNSTREAM
        if downstream and is_transcript and await self.handle(frame.text.strip()):
            return
        await self.push_frame(frame, direction)

    async def handle(self, text: str) -> bool:
        """True if the transcript was handled here and must not go to Claude."""
        action = self.confirm.take()
        if action and (is_yes(text) or is_no(text)):
            await self.answer_confirmation(text, action)
            return True
        if action and action.from_tool:
            await self.add_to_context(CANCELLED_NOTE)
        if is_stop(text):
            return True
        reply = await self.router.answer(text)
        if reply is None:
            return False
        await self.say(text, reply.text)
        return True

    async def answer_confirmation(self, text: str, action: PendingAction):
        if not is_yes(text):
            note = f"{text}\n{DECLINED_NOTE}" if action.from_tool else text
            await self.say(note, DECLINED_REPLY)
            return
        result = await action.run()
        if action.from_tool:
            message = f"{text}\n[The user confirmed. The action ran. Result: {result}]"
            await self.push_frame(
                LLMMessagesAppendFrame(messages=[{"role": "user", "content": message}], run_llm=True)
            )
        else:
            await self.say(text, result)

    async def say(self, user_text: str, reply: str):
        """Speak a reply Claude didn't write, and write both sides to Claude's context."""
        self.on_say(reply)
        await self.add_to_context(user_text, reply)
        await self.push_frame(TTSSpeakFrame(reply, append_to_context=False))

    async def add_to_context(self, user_text: str, reply: str | None = None):
        messages = [{"role": "user", "content": user_text}]
        if reply:
            messages.append({"role": "assistant", "content": reply})
        await self.push_frame(LLMMessagesAppendFrame(messages=messages, run_llm=False))


@dataclass
class Brain:
    router: RouterProcessor
    user_aggregator: FrameProcessor
    llm: FrameProcessor
    assistant_aggregator: FrameProcessor


def build_brain(
    manager: PluginManager,
    api_key: str,
    on_say: Callable[[str], None],
    language: str = "en",
    mcp=None,
) -> Brain:
    """on_say(text) is called for everything Jarvis says without Claude writing it.
    mcp: the McpManager, whose running servers' tools Claude can use too."""
    confirm = ConfirmGate()
    tools = tools_schema(manager, mcp)
    context = LLMContext(tools=tools) if tools else LLMContext()
    llm = make_llm(api_key, language)
    register_tools(llm, manager, confirm, on_say, mcp)
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            user_turn_strategies=UserTurnStrategies(
                start=[ExternalUserTurnStartStrategy()],
                stop=[ExternalUserTurnStopStrategy()],
            ),
            empty_user_turn=None,
        ),
    )
    return Brain(
        router=RouterProcessor(Router(manager, confirm), confirm, on_say),
        user_aggregator=aggregators.user(),
        llm=llm,
        assistant_aggregator=aggregators.assistant(),
    )

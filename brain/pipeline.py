"""The brain part of the Pipecat pipeline, shared by the voice engine and the text REPL:

    transcript -> RouterProcessor -> user aggregator -> Claude Haiku (plugin tools) -> ...
                                                                   ... -> assistant aggregator
"""
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

from pipecat.frames.frames import (
    LLMMessagesAppendFrame,
    LLMMessagesUpdateFrame,
    LLMUpdateSettingsFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.metrics.metrics import LLMTokenUsage
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import LLMSettings
from pipecat.turns.user_start.external_user_turn_start_strategy import (
    ExternalUserTurnStartStrategy,
)
from pipecat.turns.user_stop.external_user_turn_stop_strategy import ExternalUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from brain.confirm import (
    CANCEL_JOB,
    NAMED_NO,
    NAMED_YES,
    WHATS_WAITING,
    ConfirmGate,
    PendingAction,
    is_no,
    is_stop,
    is_yes,
    needs_no_answer,
    waiting_list,
)
from brain.conversation import Conversation
from brain.intelligence import FAST, available, choose, classify
from brain.navigation import Navigation
from brain.router import Router
from brain.tool_bridge import register_tools, tools_schema
from core import providers
from core.approvals import new_id
from core.plugin_manager import PluginManager
from core.replies import spoken_part
from core.usage import log_usage
from voice.speech import LLM_MODEL, CountingLLM, make_llm, make_other_llm, voice_prompt

DECLINED_REPLY = "Okay, I won't."
DECLINED_NOTE = "[The user said no. The action did not run.]"

IDLE_RESET_SECS = 30 * 60


def with_time_note(text: str, now: datetime | None = None) -> str:
    """The transcript as Claude gets it: with the local date and time at the end, so Claude
    answers time and date questions without a slow round trip to the clock tool."""
    now = now or datetime.now()
    return f"{text}\n[Now: {now:%A %d %B %Y, %H:%M}]"


def system_prompt(base: str, contexts: dict[str, str]) -> str:
    """The voice system prompt, then each plugin's saved data (like remembered facts) wrapped
    in <plugin_data> tags. The data goes last so the cached prefix (tools + base prompt) only
    changes when the data does."""
    parts = [base]
    for name, text in contexts.items():
        text = text.replace("</plugin_data>", "</ plugin_data>")
        parts.append(f'<plugin_data plugin="{name}">\n{text}\n</plugin_data>')
    return "\n\n".join(parts)


OPEN_MICROPHONE_NOTE = "[Open microphone]"


class RouterProcessor(FrameProcessor):
    """Sits between the STT and the user aggregator and looks at each transcript:

    - actions wait for a yes (core/approvals.py): a yes runs one, a no cancels it ("yes to the
      email" picks one by its words); neither reaches Claude. Anything else leaves them open
    - "stop", "never mind"...: nothing is said (pressing the talk key already silenced Jarvis)
    - "okay, thanks" or an unfinished "okay, so": nothing is said either, but Claude's context
      gets it, so the next sentence makes sense
    - a plugin intent matches: Jarvis speaks the plugin's reply and Claude is skipped
      (the exchange is still written to Claude's context, so follow-ups make sense)
    - otherwise the transcript goes on to Claude, with the current date and time added

    recalled: an old conversation the user opened; Claude gets it before the next transcript.
    written: what Claude only showed in the window. The voice never had it, so Claude gets it
    back the same way, also when it was interrupted.

    Before Claude answers, the system prompt is refreshed when plugin data (memories) changed.
    """

    def __init__(
        self,
        router: Router,
        confirm: ConfirmGate,
        on_say: Callable[[str], None],
        base_prompt: str = "",
        on_heard: Callable[[str], Awaitable[None]] | None = None,
        on_handled: Callable[[str, str], None] = lambda kind, detail: None,
        jarvis_asked: Callable[[], bool] = lambda: False,
        open_microphone: Callable[[], bool] = lambda: False,
    ):
        """on_heard(text) runs first for everything the user says or types (a ringing
        alarm stops on it). on_handled(kind, detail) is told what was handled here without
        Claude, for the talk log: "stop", "quiet", "instant" (detail: the plugin), "confirmed" or
        "declined" (detail: the question that was asked), then "ran" (detail: the result).
        open_microphone(): an open conversation is on, so Claude is told it may be overhearing.
        jarvis_asked(): the last thing Jarvis said was a question."""
        super().__init__()
        self.on_heard = on_heard
        self.on_handled = on_handled
        self.jarvis_asked = jarvis_asked
        self.open_microphone = open_microphone
        self.router = router
        self.confirm = confirm
        self.on_say = on_say
        self.base_prompt = base_prompt
        self.sent_prompt = base_prompt
        self.last_turn = time.monotonic()
        self.recalled = ""
        self.written = ""
        self.reset_requested = False
        self.private = False
        self.change_privacy = None
        self.navigation = None
        self.conversation = Conversation()
        self.claude = False
        self.selection = FAST
        self.request = ""

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        is_transcript = isinstance(frame, TranscriptionFrame) and frame.text.strip()
        downstream = direction == FrameDirection.DOWNSTREAM
        if downstream and is_transcript:
            origin = frame.metadata.get("origin")
            local = origin == "button" or (
                origin == "mic" and frame.metadata.get("raw") == frame.text.strip())
            request = frame.text.lower().strip().rstrip(".!?")
            if self.change_privacy and (local or origin == "typed") and request in (
                    "enter private mode", "turn on private mode", "go private"):
                self.change_privacy(True)
                return
            if await self.handle(frame.text.strip(), local=local, typed=origin == "typed"):
                return
            frame.text = with_time_note(self.request or frame.text.strip())
            if self.open_microphone():
                frame.text += f"\n{OPEN_MICROPHONE_NOTE}"
        await self.push_frame(frame, direction)

    async def handle(self, text: str, *, local: bool = False, typed: bool = False) -> bool:
        """True if the transcript was handled here and must not go to Claude."""
        self.request = ""
        self.confirm.request_id = new_id()
        await self.start_fresh_after_a_break()
        if self.written:
            await self.push_frame(LLMMessagesAppendFrame(run_llm=False, messages=[
                {"role": "assistant", "content": f"---\n{self.written}"}]))
            self.written = ""
        if self.recalled:
            self.conversation.reset()
            if self.navigation:
                self.navigation.reset()
            self.confirm.drop_conversation()
            await self.push_frame(LLMMessagesUpdateFrame(messages=[], run_llm=False))
            self.router.forecast = None
            await self.add_to_context(self.recalled)
            self.recalled = ""
        if self.private:
            if is_stop(text):
                self.on_handled("stop", "")
                return True
            return False
        if self.on_heard:
            await self.on_heard(text)
        waiting = self.confirm.waiting()
        if waiting or not (local or typed):
            self.conversation.reset()
        if waiting and await self.answer_waiting(text, waiting, local):
            return True
        if is_stop(text):
            self.conversation.reset()
            if self.navigation:
                self.navigation.reset()
            self.on_handled("stop", "")
            return True
        if (local or typed) and not waiting:
            text = self.conversation.repair(text)
            if not text:
                self.on_handled("quiet", "")
                return True
        if needs_no_answer(text, self.jarvis_asked()):
            self.on_handled("quiet", "")
            await self.add_to_context(text)
            return True
        if self.navigation and (local or typed):
            answer = await self.navigation.handle(text)
            if answer:
                self.on_handled("instant", "navigation")
                await self.say(text, answer)
                return True
        reply = await self.router.answer(text)
        if reply is None:
            self.request = text
            kind = classify(text) if local or typed else "fast"
            choice = choose(self.router.manager, kind) if self.claude else FAST
            await self.select_model(choice)
            if kind == "maximum" and choice == FAST:
                await self.say(text, "Maximum intelligence needs Adaptive Claude and an "
                               "unspent daily limit. Check Intelligence and Spending.")
                return True
            if (kind == "research" and self.claude
                    and self.router.manager.app_settings.get("intelligence") == "adaptive"):
                manager = self.router.manager
                if not available(manager):
                    await self.say(text, "Set an available daily limit before starting research.")
                    return True
                worker = manager.tools().get("tasks__start")
                if worker and worker[1].risk == "safe":
                    goal = text + "\nCheck independent sources and flag disagreements or missing evidence."
                    result = await manager.run_tool("tasks__start", {"goal": goal})
                    self.on_handled("instant", "tasks")
                    await self.say(text, result.content)
                    return True
            if kind == "coding":
                self.request += ("\n[Use coding__start for implementation if available. Ask for "
                                 "the project when unclear. Wait for its confirmation.]")
            await self.refresh_system_prompt()
            return False
        self.on_handled("instant", reply.plugin)
        await self.say(text, reply.text)
        return True

    async def select_model(self, choice):
        if self.selection != choice:
            model, effort = choice
            delta = CountingLLM.Settings(model=model, effort=effort)
            await self.push_frame(LLMUpdateSettingsFrame(delta=delta))
            self.selection = choice

    async def start_fresh_after_a_break(self):
        """After IDLE_RESET_SECS without talking, Claude starts with an empty conversation:
        old turns would be re-sent (and re-cached) with every question for the rest of the day."""
        now = time.monotonic()
        if self.reset_requested or now - self.last_turn > IDLE_RESET_SECS:
            self.reset_requested = False
            self.conversation.reset()
            if self.navigation:
                self.navigation.reset()
            self.router.forecast = None
            self.confirm.drop_conversation()
            await self.push_frame(LLMMessagesUpdateFrame(messages=[], run_llm=False))
            self.written = ""
        self.last_turn = now

    async def answer_waiting(self, text: str, waiting: list[PendingAction], local: bool) -> bool:
        """True when the words answered an open approval, or asked what is waiting. "Cancel the
        job" is not a no: it goes on to Claude, which cancels the job and with it its questions."""
        said = text.strip()
        if WHATS_WAITING.match(said):
            await self.say(text, waiting_list(waiting))
            return True
        if CANCEL_JOB.search(said):
            return False
        named = NAMED_YES.match(said) or NAMED_NO.match(said)
        found = self.confirm.approvals.find(named["words"]) if named else []
        pending = self.confirm.pending
        if found:
            if len(found) > 1:
                await self.say(text, waiting_list(found))
                return True
            action, yes = found[0], bool(NAMED_YES.match(said))
        elif pending and (is_yes(said, pending.prompt) or is_no(said)):
            action, yes = pending, is_yes(said, pending.prompt)
        elif is_yes(said) or is_no(said):
            await self.say(text, waiting_list(waiting))
            return True
        else:
            return False
        if yes and not local:
            await self.say(text, "Please confirm at the PC using your voice or the Yes button.")
            return True
        if self.confirm.take(action, "yes" if yes else "no", "voice"):
            await self.answer_confirmation(text, action, yes)
        return True

    async def answer_by_id(self, approval_id: str, yes: bool, via: str = "window"):
        """A Yes or No button in the window, for one approval of the list."""
        action = self.confirm.approvals.take(approval_id, "yes" if yes else "no", via)
        if action:
            await self.answer_confirmation("yes" if yes else "no", action, yes)

    async def answer_confirmation(self, text: str, action: PendingAction, said_yes: bool):
        """The approval is already closed; on a yes run it and tell Claude or the user."""
        self.on_handled("confirmed" if said_yes else "declined", action.prompt)
        if not said_yes:
            note = f"{text}\n{DECLINED_NOTE}" if action.from_tool else text
            await self.say(note, DECLINED_REPLY)
            return
        result = await action.run()
        self.on_handled("ran", result)
        if action.from_tool:
            await self.select_model(FAST)
            message = with_time_note(f"{text}\n[The user confirmed. The action ran. Result: {result}]")
            await self.refresh_system_prompt()
            await self.push_frame(
                LLMMessagesAppendFrame(messages=[{"role": "user", "content": message}], run_llm=True)
            )
        else:
            await self.say(text, result)

    async def refresh_system_prompt(self):
        if not self.base_prompt:
            return
        prompt = system_prompt(self.base_prompt, await self.router.manager.prompt_context())
        if prompt != self.sent_prompt:
            self.sent_prompt = prompt
            delta = LLMSettings(system_instruction=prompt)
            await self.push_frame(LLMUpdateSettingsFrame(delta=delta))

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


def ends_with_question(messages: list) -> bool:
    """True when the last thing Jarvis said ends with a question."""
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "assistant":
            text = message.get("content")
            if isinstance(text, str) and spoken_part(text).strip():
                return spoken_part(text).strip().endswith("?")
    return False


@dataclass
class Brain:
    router: RouterProcessor
    user_aggregator: FrameProcessor
    llm: FrameProcessor
    assistant_aggregator: FrameProcessor


def usage_logger(db, provider: dict | None, current_model=lambda: LLM_MODEL) -> Callable[[LLMTokenUsage], None]:
    """Logs the tokens of each spoken or typed question. OpenAI-style APIs count cached tokens
    inside the prompt tokens; Claude counts them apart."""
    def log(tokens: LLMTokenUsage):
        cached, written = tokens.cache_read_input_tokens or 0, tokens.cache_creation_input_tokens or 0
        prompt, reply = tokens.prompt_tokens or 0, tokens.completion_tokens or 0
        if provider:
            log_usage(db, "voice", provider["model"], prompt - cached, reply, cached,
                      provider=provider["name"], dollars=providers.dollars(provider, prompt, reply))
        else:
            log_usage(db, "voice", current_model(), prompt, reply, cached, written)
    return log


def build_brain(
    manager: PluginManager,
    api_key: str,
    on_say: Callable[[str], None],
    language: str = "en",
    mcp=None,
    on_confirm: Callable[[str | None, str], None] | None = None,
    provider: dict | None = None,
    on_handled: Callable[[str, str], None] = lambda kind, detail: None,
    open_microphone: Callable[[], bool] = lambda: False,
) -> Brain:
    """Whoever opens a user turn (the mic gate, a typed question) interrupts Jarvis itself:
    Pipecat's turn strategy only does so when it thinks the last turn is over, which takes
    up to 5 s after an instant reply.
    on_say(text) is called for everything Jarvis says without Claude writing it.
    mcp: the McpManager, whose running servers' tools Claude can use too.
    on_confirm(prompt or None, preview): an action starts or stops waiting for a yes.
    provider: the AI that answers instead of Claude (core/providers.py).
    on_handled, open_microphone: see RouterProcessor."""
    confirm = ConfirmGate(on_confirm, getattr(manager, "approvals", None))
    private = getattr(manager, "private", False)
    tools = None if private else tools_schema(manager, mcp)
    context = LLMContext(tools=tools) if tools else LLMContext()
    llm = make_other_llm(provider, language) if provider else make_llm(api_key, language)
    llm.on_usage = usage_logger(manager.db, provider, lambda: llm._settings.model)
    if private:
        llm._settings.system_instruction = (
            f"You are Jarvis in private chat. Reply in {language}. You have no access to "
            "tools, saved memories, apps, or current online facts. Never claim to perform "
            "actions. Answer briefly in natural spoken language. The user can leave private "
            "mode with the Private button. Cloud processing is still active.")
    else:
        register_tools(llm, manager, confirm, on_say, mcp)
    aggregators = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            user_turn_strategies=UserTurnStrategies(
                start=[ExternalUserTurnStartStrategy(enable_interruptions=False)],
                stop=[ExternalUserTurnStopStrategy()],
            ),
            empty_user_turn=None,
        ),
    )
    brain = Brain(
        router=RouterProcessor(Router(manager, confirm), confirm, on_say, voice_prompt(language),
                               on_heard=lambda text: manager.bus.publish("heard", text),
                               on_handled=on_handled,
                               jarvis_asked=lambda: ends_with_question(context.messages),
                               open_microphone=open_microphone),
        user_aggregator=aggregators.user(),
        llm=llm,
        assistant_aggregator=aggregators.assistant(),
    )
    brain.router.private = private
    brain.router.claude = not private and not provider
    if mcp and not private:
        brain.router.navigation = Navigation(mcp, confirm)
    return brain

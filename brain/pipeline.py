"""The brain part of the Pipecat pipeline, shared by the voice engine and the text REPL:

    transcript -> RouterProcessor -> user aggregator -> Claude Haiku (plugin tools) -> ...
                                                                   ... -> assistant aggregator
"""
import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pipecat.frames.frames import (
    LLMMessagesAppendFrame,
    LLMMessagesTransformFrame,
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

from brain import romanian
from brain.confirm import (
    CANCEL_JOB,
    NAMED_NO,
    WHATS_WAITING,
    ConfirmGate,
    PendingAction,
    is_no,
    is_stop,
    is_yes,
    named_yes,
    needs_no_answer,
    stops_listening,
    waiting_list,
    wants_the_rest,
)
from brain.conversation import Conversation, without_repair
from brain.intelligence import (
    CHEAPEST,
    EVERYDAY,
    NAMES,
    NEVER_FOR_THIS,
    SPEND,
    THINK_HARDER,
    WHY,
    choose,
    cost_line,
    never_again,
    spent_today,
)
from brain.navigation import Navigation
from brain.prompts import (
    PLUGIN_DATA_CLOSE,  # noqa: F401
    VOLATILE_CONTEXT_PLUGINS,
    plugin_data_blocks,
    system_prompt,
    with_time_note,
)
from brain.recall import context_for_turn
from brain.router import Router
from brain.tool_bridge import register_tools, tools_schema
from brain.unfinished import STILL_RUNNING, with_results
from core import instant, providers
from core.actions import STILL_GOING
from core.approvals import SMALL_WORDS, approved_request, new_id
from core.db import cross_channel_context
from core.loops import spawn
from core.plugin_manager import PluginManager
from core.replies import spoken_part
from core.usage import cost, log_usage
from voice.speech import (
    LLM_MODEL,
    CountingLLM,
    make_llm,
    make_other_llm,
    thinking_extra,
    voice_prompt,
)

DECLINED_REPLY = "Okay, I won't."
DECLINED_REPLY_RO = "Bine, nu fac asta."
DECLINED_NOTE = "[The user said no. The action did not run.]"
RESEARCH_CONTEXT_REF = re.compile(
    r"\b(that|this|it|those|these|above|earlier|what you (?:just )?said|"
    r"asta|acesta|aceasta|despre asta|ce ai zis)\b",
    re.IGNORECASE,
)
RESEARCH_STARTED = "On it — I'm researching that in the background and I'll let you know when it's ready."
CONFIRM_AT_PC = "Please confirm at the PC using your voice or the Yes button."
# A yes heard while Jarvis was speaking may be its own voice from the speakers (phase 10).
YES_OVER_SPEECH = "I didn't take that as a yes because I was still talking. Say yes again, or press Yes."
# "Stop the timer" while a yes waits: a command, not a no, unless its words name what waits.
STOP_SOMETHING = re.compile(r"^(?:stop|cancel)\b[\s,]*(?P<words>.+)$", re.IGNORECASE)
# ...but "cancel, I changed my mind", "cancel everything", "stop, forget it" stay a no (review).
DECLINING = re.compile(r"\b(?:mind|never|not|don'?t|forget|everything|whole|nothing)\b"
                       r"|^(?:it )?all\W*$", re.IGNORECASE)

IDLE_RESET_SECS = 30 * 60


OPEN_MICROPHONE_NOTE = "[Open microphone]"
NOT_HEARD_NOTE = "[The user cut off your last answer: they read it in the window, but didn't hear it from “{words}…” on.]"
RECALL_SECS = 0.25  # how long an answer waits for background from the user's own notes


def words_left(words: str) -> bool:
    """ "the timer" has a word of its own; "it", "that, please" and words that decline
    ("I changed my mind", "the whole thing") have none."""
    if DECLINING.search(words):
        return False
    return any(word not in SMALL_WORDS for word in re.findall(r"\w+", words.lower()))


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
    last_talk: gives the end of the conversation before, for when Claude starts with an empty one.
    written: what Claude only showed in the window. The voice never had it, so Claude gets it
    back the same way, also when it was interrupted.
    left_unsaid: the end of an answer that was shown and not said. The user can read it in the window, so
    Claude gets it back too. was_cut: because they talked on, which Claude is told.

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
        steer: Callable[[str, str | None], Awaitable[str | None]] | None = None,
    ):
        """on_heard(text) runs first for everything the user says or types (a ringing
        alarm stops on it). on_handled(kind, detail) is told what was handled here without
        Claude, for the talk log: "stop", "quiet", "instant" (detail: the plugin), "confirmed" or
        "declined" (detail: the question that was asked), then "ran" (detail: the result).
        open_microphone(): an open conversation is on, so Claude is told it may be overhearing.
        jarvis_asked(): the last thing Jarvis said was a question.
        steer(text, question_of): a job working on the screen, or a quiz, takes the words; it gives what
        Jarvis says ("" for nothing), or None when they aren't for it."""
        super().__init__()
        self.on_heard = on_heard
        self.on_handled = on_handled
        self.jarvis_asked = jarvis_asked
        self.open_microphone = open_microphone
        self.steer = steer
        self.steered_by = "tasks"
        self.router = router
        self.confirm = confirm
        self.on_say = on_say
        self.base_prompt = base_prompt
        self.sent_prompt = base_prompt
        self.turn_context = ""
        self.last_turn = time.monotonic()
        self.recalled = ""
        self.last_talk: Callable[[], str] | None = None
        self.written = ""
        self.left_unsaid = self.not_heard = ""
        self.was_cut = False
        self.reset_requested = False
        self.private = False
        self.change_privacy = None
        self.navigation = None
        self.conversation = Conversation()
        self.claude = False
        self.provider_name = ""
        self.selection = EVERYDAY
        self.cheapest = False
        self.last_question = ""
        self.offered = ""  # the sentence Jarvis just offered to make instant
        self.spent: float | None = 0.0
        self.request = ""
        self.incoming_request_id = ""
        self.take_rest: Callable[[], str] = lambda: ""
        self.change_language: Callable[[str], None] | None = None
        # In the running voice pipeline: a Stop also cuts whatever started to play after its
        # turn opened (a slow instant reply that was already on its way).
        self.interrupt_on_stop = False
        self.over_speech = False
        self._last_cross_id = 0

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        is_transcript = isinstance(frame, TranscriptionFrame) and frame.text.strip()
        downstream = direction == FrameDirection.DOWNSTREAM
        if downstream and is_transcript:
            origin = frame.metadata.get("origin")
            raw = frame.metadata.get("raw")
            local = origin in ("mic", "button")
            self.over_speech = bool(frame.metadata.get("over_speech"))
            can_approve = origin == "button" or (
                origin == "mic" and not frame.metadata.get("corrected") and not self.over_speech
                and (raw == frame.text.strip() or bool(frame.metadata.get("custom_fixed"))))
            request = frame.text.lower().strip().rstrip(".!?")
            if self.change_privacy and (local or origin == "typed") and request in (
                    "enter private mode", "turn on private mode", "go private"):
                self.change_privacy(True)
                return
            self.incoming_request_id = frame.metadata.get("request_id", "")
            if earlier := frame.metadata.get("instead_of"):
                await self.push_frame(LLMMessagesTransformFrame(
                    transform=lambda messages: without_last_question(messages, earlier), run_llm=False))
            if await self.handle(frame.text.strip(), local=local, typed=origin == "typed",
                                 can_approve=can_approve):
                return
            await self.put_results({action.call_id: STILL_RUNNING for action in self.confirm.unfinished.left
                                    if action.call_id})
            frame.text = with_time_note(self.request or frame.text.strip())
            if self.not_heard and self.was_cut:
                frame.text += "\n" + NOT_HEARD_NOTE.format(words=" ".join(self.not_heard.split()[:8]))
            if unsure := frame.metadata.get("unsure"):
                frame.text += f"\n[Low-confidence words: {', '.join(unsure[:6])}]"
            if self.open_microphone() or frame.metadata.get("overheard"):
                frame.text += f"\n{OPEN_MICROPHONE_NOTE}"
            manager = getattr(self.router, "manager", None)
            if (not self.private and manager is not None and getattr(manager, "db", None) is not None
                    and getattr(manager, "app_settings", None)
                    and manager.app_settings.get("keep_history")):
                channel = frame.metadata.get("channel") or origin or "pc"
                note, newest_id = cross_channel_context(
                    manager.db, channel, since_id=self._last_cross_id
                )
                if note:
                    frame.text += f"\n\n{note}"
                    self._last_cross_id = newest_id
            if not self.private and manager is not None:
                kp_info = getattr(manager, "plugins", {}).get("knowledge")
                kp = getattr(kp_info, "plugin", None) if kp_info and getattr(kp_info, "status", "") == "loaded" else None
                if kp and hasattr(kp, "recall"):
                    recalled_bg = await context_for_turn(kp.recall, self.request or frame.text.strip(),
                                                         origin, RECALL_SECS)
                    if recalled_bg and not self.private:
                        frame.text += f"\n\n{recalled_bg}"
            if self.turn_context:
                frame.text += f"\n\n{self.turn_context}"
                self.turn_context = ""
        await self.push_frame(frame, direction)

    async def handle(self, text: str, *, local: bool = False, typed: bool = False,
                     can_approve: bool | None = None) -> bool:
        """True if the transcript was handled here and must not go to Claude."""
        if can_approve is None:
            can_approve = local
        self.request = ""
        self.spent = 0.0
        self.confirm.ran = []
        self.confirm.request_id = self.incoming_request_id or new_id()
        self.incoming_request_id = ""
        await self.start_fresh_after_a_break()
        self.not_heard, self.left_unsaid = self.left_unsaid, ""
        if shown := self.not_heard + (f"\n---\n{self.written}" if self.written else ""):
            await self.push_frame(LLMMessagesAppendFrame(run_llm=False, messages=[
                {"role": "assistant", "content": shown.strip()}]))
            self.written = ""
        if self.recalled:
            self.conversation.reset()
            if self.navigation:
                self.navigation.reset()
            self.confirm.drop_conversation()
            await self.push_frame(LLMMessagesUpdateFrame(messages=[], run_llm=False))
            self.router.forecast = None
            self.forget_model_choice()
            await self.add_to_context(self.recalled)
            self.recalled = ""
        if self.private:
            if is_stop(text):
                self.on_handled("stop", "listening" if stops_listening(text) else "")
                await self.stop_playback()
                return True
            return False
        if self.on_heard:
            await self.on_heard(text)
        waiting = self.confirm.waiting()
        if waiting or not (local or typed):
            self.conversation.reset()
        # "No, the other one" to live mode's question says more than no.
        more_than_no = waiting and is_no(text) and not is_stop(text) and len(text.split()) > 2
        if more_than_no and (local or typed) and await self.steered(text):
            return True
        if waiting and await self.answer_waiting(text, waiting, can_approve):
            return True
        if is_stop(text):
            self.conversation.reset()
            if self.navigation:
                self.navigation.reset()
            self.confirm.unfinished.stop()
            self.on_handled("stop", "listening" if stops_listening(text) else "")
            await self.stop_playback()
            return True
        if (local or typed) and await self.steered(text):
            return True
        if wants_the_rest(text) and (rest := self.take_rest()):
            self.on_handled("instant", "resume")
            self.on_say(rest)  # Claude's memory has it already
            await self.push_frame(TTSSpeakFrame(rest, append_to_context=False))
            return True
        if (local or typed) and not waiting and await self.romanian(text):
            return True
        if (local or typed) and not waiting:
            text = self.conversation.repair(text)
            if not text:
                self.on_handled("quiet", "")
                return True
        if needs_no_answer(text, self.jarvis_asked(), typed=typed or not local):
            self.on_handled("quiet", "")
            await self.add_to_context(text)
            return True
        if self.navigation and (local or typed):
            answer = await self.navigation.handle(text)
            if answer:
                self.on_handled("instant", "navigation")
                await self.say(text, answer)
                return True
        budget = None
        if local or typed:
            if await self.model_command(text):
                return True
            if found := SPEND.search(text):
                budget = float(found["dollars"])
                text = (text[:found.start()] + text[found.end():]).strip(" ,") or text
            think = THINK_HARDER.match(text)
            if think and not think["question"]:
                if not self.last_question:
                    await self.say(text, "Which question should I think harder about?")
                    return True
                text = f"Think harder about this: {self.last_question}"
        reply = await self.router.answer(text)
        if reply is None and (local or typed) and (fresh := without_repair(text)) != text and fresh:
            reply = await self.router.answer(fresh)
        if reply is None:
            self.request = text
            if not THINK_HARDER.match(text):
                self.last_question = text
            choice = EVERYDAY
            if self.claude and (local or typed):
                manager = self.router.manager
                choice = choose(text, manager.app_settings, spent_today(manager.db), self.cheapest)
            if choice.mode == "research":
                manager = self.router.manager
                worker = manager.tools().get("tasks__start")
                if worker and worker[1].risk == "safe" and not RESEARCH_CONTEXT_REF.search(text):
                    goal = text + "\nCheck independent sources and flag disagreements or missing evidence."
                    args = {"goal": goal} | ({"budget": budget} if budget else {})
                    result = await manager.run_tool("tasks__start", args)
                    self._pending_instant_check = False
                    self.on_handled("instant", "tasks")
                    await self.say(text, result.content if result.is_error else RESEARCH_STARTED)
                    return True
            await self.select_model(choice)
            self._pending_instant_check = True
            if budget:
                self.request += (f"\n[The user allows ${budget:g} for this. If you start a background "
                                 f"job for it, pass budget {budget:g} to tasks__start.]")
            if choice.mode == "coding":
                self.request += ("\n[Use coding__start for implementation if available. Ask for "
                                 "the project when unclear. Wait for its confirmation.]")
            await self.refresh_system_prompt()
            return False
        self._pending_instant_check = False
        self.on_handled("instant", reply.plugin)
        await self.say(text, reply.text)
        return True

    async def steered(self, text: str) -> bool:
        """Whether live mode (plugins/tasks) or a quiz (plugins/study) took the words: no other
        answer, no Claude call."""
        if not self.steer:
            return False
        pending = self.confirm.pending
        reply = await self.steer(text, (pending.job_id or pending.source) if pending else None)
        if reply is None:
            return False
        if reply:
            self.on_handled("instant", self.steered_by)
            await self.say(text, reply)
        else:
            self.on_handled("stop", "")
            await self.add_to_context(text)
        return True

    async def stop_playback(self):
        """Stop: anything that began to play since the turn opened is cut too. Only playback:
        a background job or an action already running is not cancelled here."""
        if self.interrupt_on_stop:
            await self.broadcast_interruption()

    async def romanian(self, text: str) -> bool:
        """ "Speak Romanian" / "vorbește în engleză", and the Romanian instant commands."""
        language = romanian.language_wanted(text)
        if language and self.change_language:
            self.on_handled("instant", "language")
            await self.add_to_context(text)
            self.change_language(language)
            return True
        if answer := romanian.time_or_date(text):
            self.on_handled("instant", "clock")
            await self.say(text, answer)
            return True
        command = romanian.translate(text)
        if not command:
            return False
        reply = await self.router.answer(command[0])
        if reply is None:
            return False
        self.on_handled("instant", reply.plugin)
        await self.say(text, romanian.confirm_for(reply.text) if reply.needs_confirmation
                       else romanian.reply_for(command[1], reply.text))
        return True

    async def model_command(self, text: str) -> bool:
        """"Use the cheapest model" (for the rest of the conversation) and "why did you use
        Opus?". True when it was one of them."""
        if CHEAPEST.match(text):
            self.cheapest = True
            self.on_handled("instant", "intelligence")
            await self.say(text, "Okay, the cheapest model for the rest of this conversation.")
            return True
        if instant.MAKE_IT.match(text):
            return await self.make_instant(text)
        if self.claude and NEVER_FOR_THIS.match(text) and self.selection.kind:
            never_again(self.router.manager.app_settings, self.selection.kind)
            self.on_handled("instant", "intelligence")
            await self.say(text, "Okay, Haiku answers questions like that from now on.")
            return True
        if WHY.match(text):
            name = NAMES.get(self.selection.model, self.selection.model)
            reason = self.selection.reason or "It's the everyday model, and nothing needed more."
            self.on_handled("instant", "intelligence")
            await self.say(text, f"I used {name}. {reason}")
            return True
        return False

    async def make_instant(self, text: str) -> bool:
        """ "Make it instant", right after Jarvis offered it (offer_instant)."""
        manager = self.router.manager
        if not self.offered or not instant.make(manager.db, manager.app_settings, self.offered):
            return False
        said, self.offered = self.offered, ""
        self.on_handled("instant", "intelligence")
        await self.say(text, f"Done. “{said.capitalize()}” now answers at once, without Claude. "
                             "You can undo it under Insights in the talk log.")
        return True

    async def answered(self):
        """Claude's answer is complete: note which tool gave it, and offer once to skip Claude for a
        sentence that always gets the same one (core/instant.py)."""
        if not getattr(self, "_pending_instant_check", False):
            return
        self._pending_instant_check = False
        manager = self.router.manager
        if self.private or not self.last_question or not manager.app_settings.get("keep_history"):
            return
        instant.notice(manager.db, self.last_question, self.confirm.ran)
        self.confirm.ran = []
        for idea in instant.ideas(manager.db, manager.app_settings, new_only=True):
            if idea["said"] == instant.plain(self.last_question):
                instant.mark_offered(manager.db, idea["said"])
                self.offered = idea["said"]
                await manager.bus.publish("announce", f"You asked that {idea['times']} times now. Say “make it "
                                                      "instant” and I'll answer it at once from now on.")

    def forget_model_choice(self):
        self.cheapest = False
        self.last_question = ""

    def add_cost(self, dollars: float | None):
        self.spent = None if dollars is None or self.spent is None else self.spent + dollars

    def cost_line(self) -> str:
        """What the last answer cost, for the window, like "Opus · $0.04 · You asked me to think harder"."""
        if self.provider_name:
            return cost_line(self.provider_name, self.spent)
        return cost_line(self.selection.model, self.spent, self.selection.reason)

    def why(self) -> dict | None:
        """Why this AI answered, for the window: {"name", "reason", "kind"}. kind: what the user can
        keep with Haiku ("" when nothing was upgraded)."""
        if self.provider_name:
            return None
        return {"name": NAMES.get(self.selection.model, self.selection.model), "kind": self.selection.kind,
                "reason": self.selection.reason or "It's the everyday model, and nothing needed more."}

    async def select_model(self, choice):
        if self.selection.settings != choice.settings:
            use_thinking = choice.model != LLM_MODEL
            delta = CountingLLM.Settings(
                model=choice.model,
                effort=choice.effort if use_thinking else None,
                extra=thinking_extra(use_thinking))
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
            self.forget_model_choice()
            self.confirm.drop_conversation()
            await self.push_frame(LLMMessagesUpdateFrame(messages=[], run_llm=False))
            self.written = self.left_unsaid = ""
            if not self.recalled and self.last_talk and not self.private:
                self.recalled = self.last_talk()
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
        something = STOP_SOMETHING.match(said)
        if (something and not is_stop(said) and words_left(something["words"])
                and not self.confirm.approvals.find(something["words"])):
            return False
        approved = named_yes(said)
        named = approved or NAMED_NO.match(said)
        found = self.confirm.approvals.find(named["words"]) if named else []
        pending = self.confirm.pending
        if found:
            if len(found) > 1:
                await self.say(text, waiting_list(found))
                return True
            action, yes = found[0], bool(approved)
        elif pending and (is_yes(said, pending.prompt) or is_no(said)):
            action, yes = pending, is_yes(said, pending.prompt)
        elif is_yes(said) or is_no(said):
            await self.say(text, waiting_list(waiting))
            return True
        else:
            return False
        if yes and not local:
            await self.say(text, YES_OVER_SPEECH if self.over_speech else CONFIRM_AT_PC)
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
            ro_decline = romanian.is_romanian(text) or bool(re.match(
                r"^(?:nu|las-?o|las[aă]|anuleaz[aă]|renun[tț][aă]|refuz[aă])\b",
                text.strip(),
                re.IGNORECASE,
            ))
            await self.say(note, DECLINED_REPLY_RO if ro_decline else DECLINED_REPLY)
            return
        running = asyncio.ensure_future(self.run_approved(action))
        try:
            result = await asyncio.shield(running)
        except asyncio.CancelledError:
            # A new turn interrupts what Jarvis says, not an action the user approved.
            spawn(self.tell_outcome(text, running), "outcome of an approved action")
            raise
        self.on_handled("ran", result)
        if action.from_tool and result == STILL_GOING:
            await self.say(
                f"{text}\n[The user confirmed. The action is still running in the background; "
                "Jarvis will announce the outcome automatically when it finishes.]",
                STILL_GOING,
            )
            return
        if action.from_tool:
            await self.select_model(self.selection or EVERYDAY)
            raw_note = f"{text}\n[The user confirmed. The action ran. Result: {result}]"
            message = with_time_note(raw_note)
            await self.refresh_system_prompt()
            if self.turn_context:
                message += f"\n\n{self.turn_context}"
                self.turn_context = ""
            await self.push_frame(
                LLMMessagesAppendFrame(messages=[{"role": "user", "content": message}], run_llm=True)
            )
        else:
            await self.say(text, result)

    async def run_approved(self, action: PendingAction) -> str:
        """Run it as part of the turn that asked for it, not of the "yes": a picture asked
        from Telegram still goes to Telegram."""
        if action.request_id:
            approved_request.set({**self.router.manager.current_request,
                                  "request_id": action.request_id})
        return await action.run()

    async def tell_outcome(self, text: str, running: asyncio.Future):
        """The user spoke again while the action they approved was running."""
        result = await running
        self.on_handled("ran later", result)
        await self.add_to_context(f"{text}\n[The user confirmed. The action ran. Result: {result}]")
        said = result if result == STILL_GOING else (
            "Something went wrong with what you approved. Ask me for the details."
            if result.startswith("Error: ") else "What you approved is done.")
        await self.router.manager.bus.publish("announce", said)

    async def refresh_system_prompt(self):
        if not self.base_prompt:
            return
        contexts = await self.router.manager.prompt_context()
        stable = {name: text for name, text in contexts.items() if name not in VOLATILE_CONTEXT_PLUGINS}
        volatile = {name: text for name, text in contexts.items() if name in VOLATILE_CONTEXT_PLUGINS}
        self.turn_context = plugin_data_blocks(volatile)
        prompt = system_prompt(self.base_prompt, stable)
        if prompt != self.sent_prompt:
            self.sent_prompt = prompt
            delta = LLMSettings(system_instruction=prompt)
            await self.push_frame(LLMUpdateSettingsFrame(delta=delta))

    async def say(self, user_text: str, reply: str):
        """Speak a reply Claude didn't write, and write both sides to Claude's context."""
        self.on_say(reply)
        await self.add_to_context(user_text, reply)
        await self.push_frame(TTSSpeakFrame(reply, append_to_context=False))

    async def put_results(self, results: dict[str, str]):
        """Claude finds these results where the talking cut their tool calls off (by call id)."""
        if results:
            await self.push_frame(LLMMessagesTransformFrame(
                transform=lambda messages: with_results(messages, results), run_llm=False))

    async def add_to_context(self, user_text: str, reply: str | None = None):
        messages = [{"role": "user", "content": user_text}]
        if reply:
            messages.append({"role": "assistant", "content": reply})
        await self.push_frame(LLMMessagesAppendFrame(messages=messages, run_llm=False))


def without_last_question(messages: list, said: str) -> list:
    """The user went on with their sentence before Claude answered its first half: that message
    goes, the whole sentence comes instead."""
    last = messages[-1] if messages else None
    if (isinstance(last, dict) and last.get("role") == "user" and isinstance(last.get("content"), str)
            and last["content"].startswith(said)):
        return messages[:-1]
    return messages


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


def usage_logger(db, provider: dict | None, current_model=lambda: LLM_MODEL,
                 on_cost: Callable[[float | None], None] = lambda dollars: None,
                 ) -> Callable[[LLMTokenUsage], None]:
    """Logs the tokens of each spoken or typed question and tells on_cost its dollars (None
    when the provider's price isn't known). OpenAI-style APIs count cached tokens inside the
    prompt tokens; Claude counts them apart."""
    def log(tokens: LLMTokenUsage):
        cached, written = tokens.cache_read_input_tokens or 0, tokens.cache_creation_input_tokens or 0
        prompt, reply = tokens.prompt_tokens or 0, tokens.completion_tokens or 0
        if provider:
            dollars = providers.dollars(provider, prompt, reply)
            log_usage(db, "voice", provider["model"], prompt - cached, reply, cached,
                      provider=provider["name"], dollars=dollars)
        else:
            model = current_model()
            log_usage(db, "voice", model, prompt, reply, cached, written)
            dollars = cost(model, prompt, reply, cached, written)
        on_cost(dollars)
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
    both: bool = False,
) -> Brain:
    """Whoever opens a user turn (the mic gate, a typed question) interrupts Jarvis itself:
    Pipecat's turn strategy only does so when it thinks the last turn is over, which takes
    up to 5 s after an instant reply.
    on_say(text) is called for everything Jarvis says without Claude writing it.
    mcp: the McpManager, whose running servers' tools Claude can use too.
    on_confirm(prompt or None, preview): an action starts or stops waiting for a yes.
    provider: the AI that answers instead of Claude (core/providers.py).
    on_handled, open_microphone: see RouterProcessor.
    both: answer in English or Romanian, whichever the user spoke."""
    confirm = ConfirmGate(on_confirm, getattr(manager, "approvals", None))
    private = getattr(manager, "private", False)
    tools = None if private else tools_schema(manager, mcp)
    context = LLMContext(tools=tools) if tools else LLMContext()
    llm = make_other_llm(provider, language, both) if provider else make_llm(api_key, language, both)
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
    async def steer(text: str, question_of: str | None) -> str | None:
        said = {"text": text, "question_of": question_of, "reply": None}
        await manager.bus.publish("steer", said)
        brain.router.steered_by = said.get("plugin", "tasks")
        return said["reply"]

    brain = Brain(
        router=RouterProcessor(Router(manager, confirm), confirm, on_say, voice_prompt(language, both),
                               on_heard=lambda text: manager.bus.publish("heard", text),
                               on_handled=on_handled,
                               jarvis_asked=lambda: ends_with_question(context.messages),
                               open_microphone=open_microphone, steer=steer),
        user_aggregator=aggregators.user(),
        llm=llm,
        assistant_aggregator=aggregators.assistant(),
    )
    brain.router.private = private
    brain.router.provider_name = provider["name"] if provider else ""
    llm.on_usage = usage_logger(manager.db, provider, lambda: llm._settings.model,
                                brain.router.add_cost)
    brain.router.claude = not private and not provider
    if mcp and not private:
        brain.router.navigation = Navigation(mcp, confirm)
    return brain


def add_mcp_tools(brain: Brain, manager: PluginManager, mcp, on_say: Callable[[str], None]):
    """MCP servers start after the microphone is ready; their tools join the running conversation."""
    register_tools(brain.llm, manager, brain.router.confirm, on_say, mcp)
    brain.user_aggregator.context.set_tools(tools_schema(manager, mcp))

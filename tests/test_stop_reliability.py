"""Phase 10: Stop, echo and listening, with faked time, audio frames and transcripts.

Each test drives the voice engine (voice/engine.py) and the real router (brain/pipeline.py)
the way the pipeline does: a turn opens (talk key, voice over Jarvis, follow-up), the speech
recognition gives words or nothing, the router answers. Nothing here uses a microphone,
speakers, a network voice or Claude. "Model call" means a frame that would reach Claude.
"""
import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMRunFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    TTSTextFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from brain.confirm import ConfirmGate, PendingAction, is_stop, is_yes
from brain.pipeline import RouterProcessor
from brain.router import Router, RouterReply
from tests.test_brain import manager  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from tests.test_follow_up import FakeGate, make_gate
from tests.test_interrupt import Seen, Talk
from tests.test_wake_word import FakeTurnModel, FakeVad, frame
from voice.engine import FALSE_CUTS_ALLOWED, NOISE_CUT_ANSWER, WRITE_AGAIN_NOTE
from voice.push_to_talk import PushToTalkGate
from voice.speech import WARM_CONTEXT
from voice.wake_word import WakeWordGate

DOWN = FrameDirection.DOWNSTREAM
EMAIL_QUESTION = "Send the email to Dana with the contract? Say yes or no."
REPLY = "It will rain today. Take an umbrella. Maybe boots too."


class Room:
    """The engine and the router together, with Jarvis's state set by hand.

    sent: frames the router or the engine sent on (to Claude or the voice).
    runs: how often the high-impact action ran."""

    def __init__(self, voice, plugins):
        self.engine = voice
        self.sent = []
        self.said = []
        self.runs = 0
        self.declined = 0
        self.interruptions = 0
        gate = ConfirmGate(approvals=voice.approvals)
        router = RouterProcessor(Router(plugins, gate), gate, self.said.append)
        router.on_handled = voice._on_handled

        async def push_frame(pushed, direction=None):
            self.sent.append(pushed)

        async def broadcast_interruption():
            self.interruptions += 1

        router.push_frame = push_frame
        router.broadcast_interruption = broadcast_interruption
        router.interrupt_on_stop = True
        self.router = router
        voice.gate = FakeGate()
        voice.dictation = SimpleNamespace()
        voice.brain = SimpleNamespace(router=router, llm=None)
        voice.barge_in = True
        voice.follow_up = True

    def ask_email(self):
        """A high-impact action waits for a yes, and Jarvis has asked out loud."""
        async def run():
            self.runs += 1
            return "Sent."

        def declined():
            self.declined += 1

        self.engine.approvals.add(PendingAction(prompt=EMAIL_QUESTION, run=run, from_tool=False,
                                                declined=declined, tool="google__gmail_send"))
        self.engine.asked = EMAIL_QUESTION

    def answering(self, text=REPLY, spoken=1):
        """Claude wrote a reply and Jarvis is playing it; `spoken` sentences were heard."""
        self.engine._on_llm(LLMFullResponseStartFrame())
        self.engine._on_llm(LLMTextFrame(text))
        self.engine._on_llm(LLMFullResponseEndFrame())
        self.engine._on_audio(BotStartedSpeakingFrame())
        for sentence in text.split(". ")[:spoken]:
            self.engine._on_spoken(TTSTextFrame(sentence, "sentence"))

    def thinking(self):
        """Claude has the question and hasn't written a word yet."""
        self.engine._on_llm(LLMFullResponseStartFrame())

    def open_by_voice(self):
        """The gate heard someone (over Jarvis while it speaks, or in the follow-up window)."""
        self.engine._on_wake()
        if self.engine.speaking:
            self.engine._on_audio(BotStoppedSpeakingFrame())

    def open_by_key(self):
        """The talk key, as VoiceEngine._press does it, without the real gate."""
        voice = self.engine
        voice._begin_input(False)
        voice.reply_given = False
        voice._new_reply()
        voice.turn_opened_by = "key"
        voice._stop_work()
        if voice.speaking:
            voice._on_audio(BotStoppedSpeakingFrame())

    async def words(self, text):
        """The recogniser heard these words; the engine and then the router get them."""
        heard = TranscriptionFrame(text=text, user_id="", timestamp="")
        heard.metadata.update(origin="mic", raw=text)
        self.engine._on_heard(heard)
        if self.engine._on_transcript(heard) is False:
            await settle()
            return
        await self.router.process_frame(heard, DOWN)
        await settle()

    async def nothing(self):
        """A cough, a door, music: the turn ends and the recogniser hears no words."""
        self.engine.gate.released_at = 0.0
        self.engine._after_turn(True)
        self.engine._on_nothing_heard()
        await settle()

    @property
    def model_calls(self) -> int:
        return sum(isinstance(item, TranscriptionFrame | LLMRunFrame)
                   or (isinstance(item, LLMMessagesAppendFrame) and item.run_llm)
                   for item in self.sent)

    @property
    def spoken(self) -> list[str]:
        return [item.text for item in self.sent if isinstance(item, TTSSpeakFrame)]


async def settle():
    for _ in range(3):
        await asyncio.sleep(0)


@pytest.fixture
def room(engine, manager):  # noqa: F811
    return Room(engine, manager)


# 1. Every phrase in every state. Expected: "stop" = silent, nothing sent on, nothing run;
#    "model" = goes on to Claude; "resume" = only the unspoken rest of the reply is spoken.

STOPS = ["Stop.", "Okay, stop.", "Still.", "Stove."]


@pytest.mark.parametrize("text", STOPS + ["Okay, it's not."])
async def test_a_stop_over_jarvis_silences_it_and_sends_nothing_on(room, text):
    room.answering()
    room.open_by_voice()
    await room.words(text)
    assert room.model_calls == 0 and room.spoken == [] and room.said == []
    assert room.engine.cut_off == "" and not room.engine.ask_again
    assert room.engine.events[-1] == {"type": "status", "value": "idle"}


@pytest.mark.parametrize("text", STOPS)
async def test_a_stop_by_key_or_while_idle_or_thinking_is_silent_too(room, text):
    room.answering()
    room.open_by_key()
    await room.words(text)
    room.thinking()
    room.open_by_voice()
    await room.words(text)
    assert room.model_calls == 0 and room.spoken == [] and room.said == []


async def test_okay_its_not_is_a_stop_only_while_it_interrupts_speech(room):
    """The known mishearing of a short "stop" counts only when it cuts Jarvis off (key or
    voice); said while Jarvis is quiet or thinking it is a sentence like any other."""
    room.open_by_voice()
    await room.words("Okay, it's not.")
    assert room.model_calls == 1
    room.thinking()
    room.open_by_voice()
    await room.words("Okay, it's not.")
    assert room.model_calls == 2
    room.answering()
    room.open_by_key()
    await room.words("Okay, it's not.")
    assert room.model_calls == 2 and room.spoken == []


@pytest.mark.parametrize("open_turn", ["voice", "key", "idle"])
async def test_stop_the_timer_is_a_command_not_a_stop(room, open_turn):
    if open_turn != "idle":
        room.answering()
    room.open_by_key() if open_turn == "key" else room.open_by_voice()
    await room.words("Stop the timer.")
    assert not is_stop("Stop the timer.")
    assert room.model_calls == 1


async def test_a_cough_over_jarvis_resumes_only_what_was_not_spoken(room):
    room.answering()
    room.open_by_voice()
    await room.nothing()
    assert room.spoken == ["Take an umbrella. Maybe boots too."]
    assert room.model_calls == 0 and room.engine.false_cuts == 1


async def test_a_cough_by_key_or_while_idle_says_nothing(room):
    room.answering()
    room.open_by_key()
    await room.nothing()
    room.open_by_voice()
    await room.nothing()
    assert room.spoken == [] and room.model_calls == 0


async def test_a_noise_while_claude_thinks_lets_claude_go_on(room):
    """Phase 10 only said that the answer was cut off, because a second model call could start a tool
    twice. It can't any more: a tool that began goes on (0.16.0, tests/test_finish_the_job.py)."""
    for call in range(1, FALSE_CUTS_ALLOWED + 1):
        room.thinking()
        room.open_by_voice()
        await room.nothing()
        assert room.model_calls == call and room.spoken == []
        assert NOISE_CUT_ANSWER not in str(room.engine.events)
    room.thinking()
    room.open_by_voice()
    await room.nothing()
    assert room.model_calls == FALSE_CUTS_ALLOWED, "a noisy room doesn't ask for ever"
    assert {"type": "error", "message": NOISE_CUT_ANSWER, "outcome": "incomplete"} in room.engine.events


async def test_a_noise_while_the_written_part_comes_lets_claude_write_it_again(room):
    room.engine._on_llm(LLMFullResponseStartFrame())
    room.engine._on_llm(LLMTextFrame("Here it is.\n---\n| a | b |"))
    room.engine.writing = True
    room.engine._on_spoken(TTSTextFrame("Here it is.", "sentence"))
    room.engine._on_audio(BotStartedSpeakingFrame())
    room.open_by_voice()
    await room.nothing()
    assert room.model_calls == 1 and WRITE_AGAIN_NOTE in str(room.sent[-1].messages)


async def test_a_noise_before_a_tool_began_lets_claude_go_on(room):
    room.engine._on_llm(LLMFullResponseStartFrame())
    room.engine._on_llm(LLMTextFrame("Let me check."))
    room.engine._on_llm(FunctionCallsStartedFrame(function_calls=[]))
    room.engine._on_audio(BotStartedSpeakingFrame())
    room.open_by_voice()
    await room.nothing()
    assert room.model_calls == 1 and room.spoken == []


# 2. A high-impact approval is waiting. Nothing but a clear yes from the user runs it.

@pytest.mark.parametrize("text", STOPS + ["Okay, it's not.", "Stop the timer.", "Yes.", "Yeah.",
                                          "Okay."])
async def test_talking_over_the_question_never_approves(room, text):
    room.ask_email()
    room.answering(EMAIL_QUESTION, spoken=0)
    room.open_by_voice()
    await room.words(text)
    assert room.runs == 0


async def test_a_yes_over_the_question_is_asked_again_and_a_yes_after_it_counts(room):
    room.ask_email()
    room.answering(EMAIL_QUESTION, spoken=0)
    room.open_by_voice()
    await room.words("Yes.")
    assert room.runs == 0 and room.engine.approvals.open
    assert "still talking" in room.said[-1]
    room.engine._on_audio(BotStoppedSpeakingFrame())
    room.open_by_voice()
    await room.words("Yes.")
    assert room.runs == 1


async def test_a_yes_with_the_talk_key_counts_even_over_the_question(room):
    room.ask_email()
    room.answering(EMAIL_QUESTION, spoken=0)
    room.open_by_key()
    await room.words("Yes.")
    assert room.runs == 1


@pytest.mark.parametrize("text", ["Still.", "Stove.", "Okay, stop."])
async def test_a_stop_word_leaves_the_question_open_and_unanswered(room, text):
    room.ask_email()
    room.open_by_voice()
    await room.words(text)
    assert room.runs == 0 and room.declined == 0 and room.engine.approvals.open


async def test_a_plain_stop_is_a_no(room):
    room.ask_email()
    room.open_by_voice()
    await room.words("Stop.")
    assert room.runs == 0 and room.declined == 1 and not room.engine.approvals.open


async def test_stop_the_timer_does_not_answer_the_email_question(room):
    """It used to be taken as "no" to the email (is_no saw "stop") and the timer kept going."""
    room.ask_email()
    room.open_by_voice()
    await room.words("Stop the timer.")
    assert room.runs == 0 and room.declined == 0 and room.engine.approvals.open
    assert room.model_calls == 1


@pytest.mark.parametrize("text", ["Cancel, I changed my mind.", "Stop, never do that.",
                                  "Cancel the whole thing.", "Cancel everything.", "Cancel it all.",
                                  "Stop, forget it.", "Cancel, not now."])
async def test_a_stop_or_cancel_that_declines_is_still_a_no(room, text):
    """Final review: "cancel, I changed my mind" was a no before phase 10; it must not go on to
    Claude while the email still waits for a yes (a later bare "yes" would then send it)."""
    room.ask_email()
    room.open_by_voice()
    await room.words(text)
    assert room.runs == 0 and room.declined == 1 and not room.engine.approvals.open


async def test_cancel_with_the_question_in_its_words_is_still_a_no(room):
    room.ask_email()
    room.open_by_voice()
    await room.words("Cancel the email.")
    assert room.runs == 0 and room.declined == 1
    room.ask_email()
    room.open_by_voice()
    await room.words("Cancel it.")
    assert room.runs == 0 and room.declined == 2


@pytest.mark.parametrize("text", ['He said yes.', "Say yes or no.", "Yes, but", "Yes and",
                                  "Okay, so", "Yes or no?", "The email says yes, approved."])
async def test_quoted_and_unfinished_yes_never_approves(room, text):
    room.ask_email()
    room.open_by_voice()
    await room.words(text)
    assert not is_yes(text, EMAIL_QUESTION)
    assert room.runs == 0


async def test_a_cough_or_no_words_never_approves(room):
    room.ask_email()
    room.answering(EMAIL_QUESTION, spoken=0)
    room.open_by_voice()
    await room.nothing()
    room.open_by_voice()
    await room.nothing()
    assert room.runs == 0 and room.engine.approvals.open


async def test_a_corrected_yes_never_approves(room):
    room.ask_email()
    room.open_by_voice()
    heard = TranscriptionFrame(text="Yes.", user_id="", timestamp="")
    heard.metadata.update(origin="mic", raw="Jess.")
    room.engine._on_transcript(heard)
    await room.router.process_frame(heard, DOWN)
    assert room.runs == 0


# 3. A deliberate Stop invalidates what could start speech again.

async def test_a_late_nothing_heard_from_an_older_turn_never_restarts_speech(room):
    """A noise cut Jarvis off; before its (empty) transcript came back the user started to
    say "stop". The old callback used to resume the reply over the user's Stop."""
    room.answering()
    room.open_by_voice()
    room.engine.gate.released_at = 0.0
    room.engine._after_turn(True)
    room.open_by_voice()
    room.engine._on_nothing_heard()
    await settle()
    assert room.spoken == []
    await room.words("Stop.")
    assert room.spoken == [] and room.model_calls == 0


async def test_audio_of_a_stopped_reply_is_dropped_however_late_it_comes(room):
    """Late network chunks, a cached clip or queued audio of the stopped reply carry their
    context id; none of it reaches the speakers after Stop. New speech still plays."""
    voice = room.engine
    room.answering()
    voice.turn = voice._new_turn(released=time.perf_counter(), stt=1)
    voice._on_synthesis("ctx-reply")
    voice._on_synthesis("ctx-cached")
    room.open_by_voice()
    await room.words("Stop.")
    late = TTSAudioRawFrame(b"\0\0" * 160, 24000, 1, context_id="ctx-reply")
    cached = TTSAudioRawFrame(b"\0\0" * 160, 24000, 1, context_id="ctx-cached")
    assert voice._on_audio(late) is False and voice._on_audio(cached) is False
    voice.turn = voice._new_turn(released=time.perf_counter(), stt=1)
    voice._on_synthesis("ctx-timer")
    assert voice._on_audio(TTSAudioRawFrame(b"\0\0" * 160, 24000, 1, context_id="ctx-timer")) is not False


async def test_stop_interrupts_again_when_speech_started_after_the_turn_opened(room):
    room.open_by_voice()
    await room.words("Stop.")
    assert room.interruptions == 1
    room.router.interrupt_on_stop = False
    await room.words("Stop.")
    assert room.interruptions == 1


async def test_a_slow_instant_reply_is_cut_by_the_stop_after_it(manager):  # noqa: F811
    """The router was still busy with "open obsidian" when the user said stop. Its reply
    must never play after the Stop: either the Stop turn's interruption cancels it (what
    Pipecat does today) or it is cut again by the Stop."""

    class Order(Seen):
        async def process_frame(self, seen, direction):
            if isinstance(seen, TTSSpeakFrame):
                self.names.append("TTSSpeakFrame")
            await super().process_frame(seen, direction)

    gate = WakeWordGate("off", None, FakeTurnModel(), lambda: None, lambda had: None)
    talk = Talk(manager, gate, [])
    talk.seen = order = Order()
    talk.brain.router.interrupt_on_stop = True

    async def slow(text):
        if text.startswith("open"):
            await asyncio.sleep(0.3)
            return RouterReply("Opening Obsidian.")
        return None

    talk.brain.router.router.answer = slow
    async with talk:
        await talk.ask("open obsidian")
        await asyncio.sleep(0.05)
        await talk.ask("Stop.")
        await asyncio.sleep(0.6)
        names = order.names
        assert "TTSSpeakFrame" not in names or (
            "InterruptionFrame" in names[names.index("TTSSpeakFrame"):])


async def test_stop_forgets_the_replay_and_keeps_go_on_for_an_explicit_ask(room):
    room.answering()
    room.engine.replay = "Take an umbrella."
    room.open_by_voice()
    await room.words("Stop.")
    assert room.engine.replay == "" and room.spoken == []
    assert room.engine.take_rest() == "Take an umbrella. Maybe boots too."
    assert room.engine.take_rest() == ""


async def test_a_warm_up_phrase_that_fails_offers_no_replay(room):
    room.engine.turn = room.engine._new_turn(released=0.0)
    room.engine._on_speech_failed(f"{WARM_CONTEXT}0", "Okay.", "timeout", True)
    assert room.engine.replay == ""
    assert not [event for event in room.engine.events if event["type"] == "speech_failed"]


# 4. False cuts: at most FALSE_CUTS_ALLOWED per reply, then the next turn starts over.

async def test_two_false_cuts_close_the_mic_for_that_reply_and_the_next_turn_resets(room):
    voice = room.engine
    room.answering(spoken=0)
    for heard in range(FALSE_CUTS_ALLOWED):
        room.open_by_voice()
        await room.nothing()
        voice._on_audio(BotStartedSpeakingFrame())
        assert voice.false_cuts == heard + 1
    assert voice.gate.open != "speaking"
    assert len(room.spoken) == FALSE_CUTS_ALLOWED
    voice._on_audio(BotStoppedSpeakingFrame())
    room.open_by_voice()
    await room.words("What about tomorrow?")
    assert voice.false_cuts == 0
    voice._on_audio(BotStartedSpeakingFrame())
    assert voice.gate.open == "speaking"


async def test_a_key_press_resets_the_false_cuts_too(room):
    room.answering(spoken=0)
    room.open_by_voice()
    await room.nothing()
    assert room.engine.false_cuts == 1
    room.open_by_key()
    assert room.engine.false_cuts == 0


# 5. Interrupting playback is not cancelling work; nothing claims an action stopped.

def tools_start(voice, *names):
    calls = FunctionCallsStartedFrame(function_calls=[
        FunctionCallFromLLM(name, f"call-{number}", {}, None) for number, name in enumerate(names)])
    voice._on_llm(LLMFullResponseStartFrame())
    voice._on_llm(calls)
    voice._on_tool(calls)


async def test_stop_while_a_tool_runs_says_it_may_have_run(room):
    voice = room.engine
    voice._begin_work("send the contract to Dana")
    tools_start(voice, "google__gmail_send")
    room.open_by_voice()
    await room.words("Stop.")
    work = [event for event in voice.events if event["type"] == "work"][-1]["work"]
    assert work["status"] == "uncertain"
    assert work["steps"][0]["status"] == "unknown"
    assert room.said == [] and room.spoken == []


async def test_stop_while_only_talking_cancels_the_reply(room):
    voice = room.engine
    voice._begin_work("tell me a story")
    tools_start(voice, "weather__forecast")
    voice._on_tool(FunctionCallResultFrame(function_name="weather__forecast",
                                            tool_call_id="call-0", arguments={}, result="Sunny."))
    room.open_by_voice()
    work = [event for event in voice.events if event["type"] == "work"][-1]["work"]
    assert work["status"] == "cancelled" and work["steps"][0]["status"] == "ok"


async def test_stop_runs_no_tool_and_leaves_background_jobs_alone(room, monkeypatch):
    called = []

    async def run_tool(name, args):
        called.append(name)

    monkeypatch.setattr(room.router.router.manager, "run_tool", run_tool)
    room.answering()
    room.open_by_voice()
    await room.words("Stop.")
    assert called == [] and room.model_calls == 0


async def test_a_cut_says_what_was_playing(room):
    voice = room.engine
    await voice._announce("Your timer is done.")
    voice._on_audio(BotStartedSpeakingFrame())
    room.open_by_voice()
    room.answering()
    room.open_by_voice()
    cuts = [event for event in voice.events if event.get("kind") == "cut"]
    assert [cut["by"] for cut in cuts] == ["announcement", "model"]


# 6. Muted and echo at the gate.

async def test_muted_the_gate_opens_no_turn_for_any_sound():
    events = []
    gate = make_gate(events)
    gate.vad = FakeVad([VADState.SPEAKING] * 4)
    gate.muted = True
    gate.open_while_speaking()
    await gate.process_frame(frame(5000), None)
    gate.always_open = True
    await gate.process_frame(frame(5000), None)
    assert events == [] and not gate.held


async def test_jarvis_echo_never_opens_a_turn_but_the_user_over_it_does():
    """Faked audio frames with a faked echo canceller reading: 30 dB lost = Jarvis's own voice."""
    events, lost = [], [30.0]
    gate = make_gate(events)
    gate.echo_lost_db = lambda: lost[0]
    gate.vad = FakeVad([VADState.SPEAKING] * 6)
    gate.open_while_speaking()
    for _ in range(5):
        await gate.process_frame(frame(3000), None)
    assert events == []
    lost[0] = 4.0
    await gate.process_frame(frame(3000), None)
    assert events == ["open"]


async def test_mm_hmm_during_the_written_part_still_asks_claude_to_go_on(room):
    """Real words, not a noise: the one recovery that may ask the model again."""
    room.engine._on_llm(LLMFullResponseStartFrame())
    room.engine._on_llm(LLMTextFrame("Here it is.\n---\n| a | b |"))
    room.engine.writing = True
    room.engine._on_audio(BotStartedSpeakingFrame())
    room.open_by_voice()
    await room.words("Mm-hmm.")
    assert room.model_calls == 1 and NOISE_CUT_ANSWER not in str(room.engine.events)


async def test_okay_thanks_over_jarvis_does_not_drop_new_speech(room):
    voice = room.engine
    voice.turn = voice._new_turn(released=time.perf_counter(), stt=1)
    voice._on_synthesis("ctx-old")
    room.answering()
    room.open_by_voice()
    await room.words("Okay, thanks.")
    assert voice.stopped_contexts == set()


async def test_stop_all_the_timers_is_still_a_command_while_a_yes_waits(room):
    room.ask_email()
    room.open_by_voice()
    await room.words("Cancel all the timers.")
    assert room.runs == 0 and room.declined == 0 and room.engine.approvals.open


# Bug hunt of 2026-12-17.

@pytest.mark.parametrize("text", [
    "Okay, don't send the email.", "Yes, but don't send it to Dana.", "Okay, never mind the email.",
    "Do I have any new email?", "Okay, what does the contract say?", "Do you know who Dana is?",
    "Yes to the email, but change the date.", "Okay, the email is wrong."])
async def test_a_sentence_about_the_question_is_not_a_yes_to_it(room, text):
    room.ask_email()
    room.open_by_key()
    await room.words(text)
    assert room.runs == 0
    assert room.declined == ("don't send" in text or "never mind" in text)


@pytest.mark.parametrize("text", ["Yes to the email.", "Approve the email one.", "Yes, the email.",
                                  "Okay, go ahead with the email.", "Yes, the contract one."])
async def test_a_yes_can_name_what_it_is_for(room, text):
    room.ask_email()
    room.open_by_key()
    await room.words(text)
    assert room.runs == 1


async def test_dont_forget_is_a_request_and_not_a_no(room):
    room.ask_email()
    room.open_by_key()
    await room.words("Don't forget to add milk to my shopping list.")
    assert room.declined == 0 and room.model_calls == 1


async def test_a_new_turn_does_not_lose_the_outcome_of_an_approved_action(manager):  # noqa: F811
    started, done, announced = [], [], []

    async def run():
        started.append(True)
        await asyncio.sleep(0.2)
        done.append(True)
        return "Email sent."

    async def announce(text):
        announced.append(text)

    manager.bus.subscribe("announce", announce)
    async with Talk(manager, PushToTalkGate(gain="off"), [["Okay."]]) as talk:
        talk.brain.router.last_turn = time.monotonic()
        talk.brain.router.confirm.ask(PendingAction(EMAIL_QUESTION, run, True))
        yes = TranscriptionFrame(text="yes", user_id="", timestamp="", finalized=True)
        yes.metadata.update(origin="mic", raw="yes")
        await talk.gate.push_frame(yes)
        await talk.until(lambda: started)
        await talk.gate.press()
        await talk.until(lambda: announced)
        await talk.until(lambda: "Result: Email sent." in str(
            talk.brain.user_aggregator._context.get_messages()))
    assert done == [True] and announced == ["What you approved is done."]


async def test_the_key_takes_over_a_turn_that_opened_by_itself():
    events = []
    gate = make_gate(events, FakeTurnModel())
    await gate.start_wake_turn()
    await gate.process_frame(frame(1000), DOWN)
    limit = gate.turn_task
    await gate.press()
    gate.vad = FakeVad([VADState.SPEAKING, VADState.QUIET, VADState.QUIET])
    for _ in range(3):
        await gate.process_frame(frame(1000), DOWN)
    assert gate.held and not gate.by_wake, "a pause doesn't end it while the key is down"
    await settle()
    assert limit.cancelled()
    await gate.release()
    assert not gate.held and "end:False" not in events


async def test_after_a_stop_jarvis_is_free_and_an_open_conversation_listens_again(room):
    voice = room.engine
    gate = voice.gate = WakeWordGate("off", None, FakeTurnModel(), lambda: None, lambda had: None)
    voice.barge_in, voice.conversation, gate.always_open = False, True, True
    room.answering()
    voice.claude_busy = voice.tools_running = True
    assert not gate.always_open
    gate.held = True
    room.open_by_key()
    gate.held = False
    await room.words("Stop.")
    assert gate.always_open and not voice.claude_busy and not voice.tools_running


async def test_the_end_of_a_cut_off_answer_does_not_finish_the_next_request(room):
    voice = room.engine
    voice._begin_work("first")
    voice._on_llm(LLMFullResponseStartFrame())
    voice._stop_work()
    voice._begin_work("second")
    voice._on_llm(LLMFullResponseEndFrame())
    assert voice.work.status == "working"


async def test_a_second_dictation_is_not_ended_by_the_first(room, monkeypatch):
    monkeypatch.setattr("voice.engine.NO_TRANSCRIPT_TIMEOUT_SECS", 1)
    voice = room.engine
    first = asyncio.create_task(voice._after_dictation(True))
    await asyncio.sleep(0.05)
    voice._begin_input(True)
    before = len(voice.events)
    await first
    assert "idle" not in [e.get("value") for e in voice.events[before:]]
    assert len(voice.waiting_for_words) == 1  # the first one's words are still on their way


async def test_a_restart_while_jarvis_speaks_leaves_nothing_behind(room):
    voice = room.engine
    room.answering()
    voice.claude_busy = voice.tools_running = True

    async def nothing(*_):
        pass

    voice._start = voice._stop = nothing
    await voice._restart({}, "key")
    assert not (voice.speaking or voice.claude_busy or voice.tools_running)

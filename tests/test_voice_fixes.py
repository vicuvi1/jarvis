"""The voice engine after the bug study of 2026-12-25: the microphone never stays open by
itself, phone questions stay quiet and never open the microphone, Jarvis is free again after a
turn without words, and a restart gives the audio devices back."""

import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
)

from tests.test_engine import engine  # noqa: F401
from tests.test_phone_turns import answer, ask, ready, wait
from voice import call_pipeline
from voice.dictation import DictationSwitch
from voice.echo import EchoCancellingOutput, QuietAudio
from voice.wake_word import WakeWordGate


def on_loop(voice, *calls):
    """Runs the calls on the engine's own thread, in this order."""
    for call, *args in calls:
        voice.loop.call_soon_threadsafe(call, *args)
    wait(voice)


def claude_says(voice, text, tool=False):
    frames = [LLMFullResponseStartFrame(), LLMTextFrame(text)]
    if tool:
        frames.append(FunctionCallsStartedFrame(function_calls=[]))
    on_loop(voice, *((voice._on_llm, frame) for frame in (*frames, LLMFullResponseEndFrame())))


def audio_of(voice, context_id) -> TTSAudioRawFrame:
    """The voice asks for speech, and its first sound passes the engine."""
    frame = TTSAudioRawFrame(b"\0\0", 16000, 1)
    frame.context_id = context_id
    on_loop(voice, (voice._on_synthesis, context_id), (voice._on_audio, frame))
    return frame


class Said:
    """Stands in for the pipeline: keeps what Jarvis was told to say on its own."""

    def __init__(self, voice):
        self.texts = []
        voice.brain = SimpleNamespace(router=self)

    async def push_frame(self, frame):
        if isinstance(frame, TTSSpeakFrame):
            self.texts.append(frame.text)


class TurnModel:
    def set_sample_rate(self, rate):
        pass

    def update_vad_start_secs(self, secs):
        pass

    def clear(self):
        pass


def real_gate(voice) -> WakeWordGate:
    """The real gate in push-to-talk mode, without a pipeline around it."""
    gate = WakeWordGate("off", None, TurnModel(), voice._on_wake, voice._after_turn)

    async def nothing(*args, **kwargs):
        pass

    gate.broadcast_interruption = gate.push_frame = nothing
    voice.gate = gate
    voice.dictation = DictationSwitch(voice._on_dictated)
    voice.barge_in = voice.follow_up = True
    voice.started_with = ({"custom_words": ""}, "")
    return gate


@pytest.mark.parametrize("dictate", [True, False])
def test_the_microphone_closes_after_a_key_press_over_jarvis(engine, dictate):  # noqa: F811
    voice = ready(engine)
    gate = real_gate(voice)
    on_loop(voice, (voice._on_audio, BotStartedSpeakingFrame()))
    assert gate.follow_up_until == float("inf")
    voice.run(voice._press(dictate))
    on_loop(voice, (voice._on_audio, BotStoppedSpeakingFrame()))
    voice.run(voice._release())
    if dictate:
        on_loop(voice, (voice._on_dictated, "hello there"))
    assert voice.status == "idle" and not gate.held
    assert gate.follow_up_until <= time.monotonic()


def test_idle_never_leaves_the_microphone_open_for_ever(engine):  # noqa: F811
    voice = ready(engine)
    gate = real_gate(voice)
    gate.open_while_speaking()
    voice.on_event({"type": "status", "value": "idle"})
    assert gate.follow_up_until == 0


def test_idle_keeps_listening_while_jarvis_still_speaks(engine):  # noqa: F811
    voice = ready(engine)
    gate = real_gate(voice)
    on_loop(voice, (voice._on_audio, BotStartedSpeakingFrame()))
    voice.on_event({"type": "status", "value": "idle"})
    assert gate.follow_up_until == float("inf")


def test_a_phone_answer_is_not_heard_at_the_pc(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "What's the capital of France?", "phone0000001")
    claude_says(voice, "Paris.")
    assert voice.replies[-1]["text"] == "Paris."
    assert type(audio_of(voice, "answer")) is QuietAudio


def test_an_instant_phone_answer_is_not_heard_either(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "What time is it?", "phone0000001")
    on_loop(voice, (voice._on_reply, "It's 10:05."))
    assert type(audio_of(voice, "answer")) is QuietAudio


def test_the_speakers_skip_quiet_audio_whatever_its_size():
    frame = TTSAudioRawFrame(b"\0\0", 16000, 1)
    frame.__class__ = QuietAudio
    piece = type(frame)(b"\0\0", sample_rate=16000, num_channels=1)  # as Pipecat cuts it
    assert asyncio.run(EchoCancellingOutput.write_audio_frame(SimpleNamespace(), piece)) is True


def test_a_phone_answer_is_heard_when_the_user_wants_that(engine):  # noqa: F811
    voice = ready(engine)
    voice.manager.app_settings["speak_phone_questions"] = True
    ask(voice, "Hi", "phone0000001")
    claude_says(voice, "Hello.")
    assert not isinstance(audio_of(voice, "answer"), QuietAudio)


def test_a_timer_during_a_quiet_phone_answer_is_heard_after_it(engine):  # noqa: F811
    voice = ready(engine)
    said = Said(voice)
    ask(voice, "Tell me a story", "phone0000001")
    ask(voice, "And another", "phone0000002")
    voice.run(voice._announce("Your tea timer is done."))
    assert said.texts == [] and voice.unspoken == ["Your tea timer is done."]
    answer(voice, "Once upon a time.")
    assert said.texts == ["Your tea timer is done."]
    assert len(voice.transcript_tap.frames) == 1, "the next phone question must wait for the timer"
    assert type(audio_of(voice, "timer")) is TTSAudioRawFrame
    voice.on_event({"type": "status", "value": "idle"})
    wait(voice)
    assert voice.transcript_tap.frames[-1].text == "And another"


def test_a_held_timer_is_said_after_the_pc_took_over(engine):  # noqa: F811
    voice = ready(engine)
    said = Said(voice)
    ask(voice, "Tell me a story", "phone0000001")
    on_loop(voice, (voice._tell_reply, "Once upon a time."))
    voice.run(voice._announce("Your tea timer is done."))
    voice.run(voice._send_text("What time is it?"))
    answer(voice, "Ten.")
    assert said.texts == ["Your tea timer is done."]


def test_speech_after_the_phone_turn_is_heard_again(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "Hi", "phone0000001")
    answer(voice, "Hello.")
    assert type(audio_of(voice, "later")) is TTSAudioRawFrame


def test_the_yes_question_of_a_phone_turn_is_heard_at_the_pc(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "Send the email", "phone0000001")
    voice.asked = "Send it? Say yes or no."
    on_loop(voice, (voice._on_reply, voice.asked))
    assert voice.replies[-1]["text"] == "Please check the confirmation on your PC."
    assert not isinstance(audio_of(voice, "question"), QuietAudio)


class Opened(WakeWordGate):
    """Notes each time the engine lets speech open a turn."""

    def __init__(self):
        self.held, self.always_open, self.opened = False, False, []

    def open_while_thinking(self):
        self.opened.append("thinking")

    def open_while_speaking(self):
        self.opened.append("speaking")

    def open_follow_up(self):
        self.opened.append("follow-up")

    def close_follow_up(self):
        pass


def test_a_phone_question_never_opens_the_microphone(engine):  # noqa: F811
    voice = ready(engine)
    voice.gate = Opened()
    voice.follow_up = voice.barge_in = True
    ask(voice, "What's on my calendar?", "phone0000001")
    claude_says(voice, "Let me check.", tool=True)
    on_loop(voice, (voice._on_audio, BotStartedSpeakingFrame()), (voice._on_audio, BotStoppedSpeakingFrame()))
    claude_says(voice, "Nothing today.")
    on_loop(voice, (voice._on_audio, BotStartedSpeakingFrame()), (voice._on_audio, BotStoppedSpeakingFrame()))
    assert voice.gate.opened == []
    assert not voice.answering_phone and not voice.reply_given


def test_stop_from_the_phone_does_not_open_the_microphone(engine):  # noqa: F811
    voice = ready(engine)
    voice.gate = Opened()
    voice.follow_up = voice.barge_in = True
    ask(voice, "stop", "phone0000001")
    on_loop(voice, (voice._after_stop,))
    assert voice.gate.opened == []


def test_a_question_at_the_pc_still_opens_the_microphone(engine):  # noqa: F811
    voice = ready(engine)
    voice.gate = Opened()
    voice.follow_up = voice.barge_in = True
    ask(voice, "Hi", "phone0000001")
    answer(voice, "Hello.")
    voice.run(voice._send_text("What time is it?"))
    claude_says(voice, "Ten.")
    on_loop(voice, (voice._on_audio, BotStartedSpeakingFrame()), (voice._on_audio, BotStoppedSpeakingFrame()))
    assert voice.gate.opened == ["thinking", "speaking", "follow-up"]


def busy_with_a_tool(voice):
    voice.gate.released_at = 0
    voice.dictation = SimpleNamespace()
    voice.run(voice._send_text("check my email"))
    claude_says(voice, "Let me check.", tool=True)
    assert voice.claude_busy


def the_phone_is_answered(voice) -> bool:
    ask(voice, "What's the weather?", "phone0000009")
    return voice.transcript_tap.frames[-1].text == "What's the weather?"


def test_a_tap_on_the_key_during_a_tool_leaves_jarvis_free(engine):  # noqa: F811
    voice = ready(engine)
    busy_with_a_tool(voice)
    on_loop(voice, (voice._begin_input, False), (voice._after_turn, False))
    assert voice.status == "idle" and not voice.claude_busy
    assert the_phone_is_answered(voice)


def test_a_recording_without_a_transcript_leaves_jarvis_free(engine):  # noqa: F811
    voice = ready(engine)
    busy_with_a_tool(voice)
    on_loop(voice, (voice._begin_input, False), (voice._after_turn, True))
    on_loop(voice, (voice._transcript_missing, voice.turn))
    assert voice.status == "idle" and not voice.claude_busy
    assert the_phone_is_answered(voice)


def test_dictating_during_a_tool_leaves_jarvis_free(engine):  # noqa: F811
    voice = ready(engine)
    busy_with_a_tool(voice)
    on_loop(voice, (voice._begin_input, True))
    voice.run(voice._after_dictation(False))
    assert voice.status == "idle" and not voice.claude_busy
    assert the_phone_is_answered(voice)


def test_a_noise_after_a_recognition_that_was_cut_off_ends_the_turn(engine):  # noqa: F811
    voice = ready(engine)
    voice.gate.released_at, voice.dictation = 0, SimpleNamespace()
    words = TranscriptionFrame(text="hello", user_id="", timestamp="")

    def three_turns():
        voice._begin_input(False)
        voice._after_turn(True)  # its recognition is cut off by the next press
        voice._begin_input(False)
        voice._after_turn(True)
        voice._on_heard(words)
        voice._on_transcript(words)
        voice._begin_input(False)
        voice._after_turn(True)
        voice._on_nothing_heard()

    on_loop(voice, (three_turns,))
    assert voice.status == "idle" and not voice.waiting_for_words


def test_no_words_of_an_older_recording_still_change_nothing(engine):  # noqa: F811
    voice = ready(engine)
    voice.gate.released_at, voice.dictation = 0, SimpleNamespace()

    def result_comes_late():
        voice._begin_input(False)
        voice._after_turn(True)
        voice._begin_input(False)  # the key is down again
        voice.on_event({"type": "status", "value": "listening"})
        voice._on_nothing_heard()

    on_loop(voice, (result_comes_late,))
    assert voice.status == "listening"


def test_a_dictation_without_words_ends_at_once(engine):  # noqa: F811
    voice = ready(engine)
    voice.waiting_for_words.append((voice.inputs, True))
    voice.on_event({"type": "status", "value": "thinking"})
    on_loop(voice, (voice._on_nothing_heard,))
    assert voice.status == "idle" and not voice.waiting_for_words


@pytest.mark.parametrize("dictated_first", [True, False])
def test_words_go_with_their_own_recording_when_one_before_got_no_answer(engine, dictated_first):  # noqa: F811
    voice = ready(engine)
    voice.waiting_for_words.extend([(1, dictated_first), (2, not dictated_first)])
    words = TranscriptionFrame(text="hello", user_id="", timestamp="", finalized=True)
    on_loop(voice, (voice._on_heard, words))
    assert words.metadata["dictated"] is not dictated_first and not voice.waiting_for_words


class Audio:
    """Stands in for the transport and its PortAudio."""

    def __init__(self, open_stream=None, fails=False):
        self.terminated, self.fails = 0, fails
        self._pyaudio = self
        self._input = SimpleNamespace(_in_stream=None)
        self._output = SimpleNamespace(_out_stream=open_stream)

    def terminate(self):
        self.terminated += 1
        if self.fails:
            raise OSError("PortAudio")


def test_a_stop_gives_the_audio_devices_back_once(engine):  # noqa: F811
    audio = engine.transport = Audio()
    engine.run(engine._stop())
    engine.run(engine._stop())
    assert audio.terminated == 1 and engine.transport is None


def test_the_audio_is_never_closed_under_an_open_stream(engine):  # noqa: F811
    audio = engine.transport = Audio(open_stream=object())
    engine.run(engine._stop())
    assert audio.terminated == 0


def test_a_stop_goes_on_when_the_audio_cannot_be_closed(engine):  # noqa: F811
    audio = engine.transport = Audio(fails=True)
    engine.run(engine._stop())
    assert audio.terminated == 1


def test_a_restart_during_a_phone_turn_asks_it_again_once(engine):  # noqa: F811
    voice = ready(engine)
    ask(voice, "What's the weather?", "phone0000001")
    tap = voice.transcript_tap
    voice.run(voice._stop())
    assert voice.remote_turn is None and len(voice.remote_queue) == 1 and voice.replies == []
    voice.transcript_tap = tap
    voice.on_event({"type": "status", "value": "idle"})
    wait(voice)
    assert [frame.text for frame in tap.frames] == ["What's the weather?"] * 2
    voice.run(voice._stop())
    assert not voice.remote_queue
    voice.transcript_tap = tap
    voice.on_event({"type": "status", "value": "idle"})
    wait(voice)
    assert len(tap.frames) == 2 and voice.replies[-1]["request_id"] == "phone0000001"


def test_a_call_that_cannot_start_closes_its_connection(monkeypatch):
    closed = []

    class Http:
        async def close(self):
            closed.append(True)

    def no_cable(call):
        raise call_pipeline.AudioError(call_pipeline.NO_CABLE)

    monkeypatch.setattr(call_pipeline.aiohttp, "ClientSession", Http)
    monkeypatch.setattr("voice.stt.make_stt", lambda *args: None)
    monkeypatch.setattr("voice.speech.make_tts", lambda *args: None)
    monkeypatch.setattr(call_pipeline, "app_ends", no_cable)
    with pytest.raises(call_pipeline.AudioError):
        asyncio.run(call_pipeline.run_call({"app": "viber"}, SimpleNamespace(), None))
    assert closed == [True]

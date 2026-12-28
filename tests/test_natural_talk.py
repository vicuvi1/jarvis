"""Talking naturally: stop, yes and "okay" as really said (sentences from the user's talk log),
going on after a false cut-off, and quieter music during a conversation."""
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSTextFrame,
)

from brain.confirm import ConfirmGate, PendingAction, is_stop, is_yes, needs_no_answer
from brain.pipeline import ends_with_question
from tests.test_brain import manager, router_processor  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from tests.test_follow_up import FakeGate
from voice.ducking import QUIET, MusicDucker
from voice.engine import NOISE_CUT_ANSWER, NOISE_NOTE

SAVE = 'Should I update my memory to "my birthday is eleven August 2007"? Say yes or no.'


@pytest.mark.parametrize("text, question", [
    ("Yes, save it.", SAVE), ("Yeah, close all of them.", "Close Obsidian and Notion? Say yes or no."),
    ("Yes, do that", SAVE), ("Of course.", SAVE), ("Yes please, delete it", "Delete the note? Say yes or no."),
])
def test_a_yes_that_repeats_the_action(text, question):
    assert is_yes(text, question)


@pytest.mark.parametrize("text, question", [
    ("Yes, save it.", "Send the email to Dana? Say yes or no."),
    ("Okay, close it.", "Delete the note? Say yes or no."),
    ("Yes, save it.", ""), ("Yes, delete the other one", "Delete the note? Say yes or no."),
    ("Yes, send it tomorrow", "Send the email? Say yes or no."),
    ("Yes, close all of them.", "Open or switch to Obsidian? Say yes or no."),
])
def test_a_yes_to_something_else_never_confirms(text, question):
    assert not is_yes(text, question)


@pytest.mark.parametrize("text", ["Still", "Wait.", "Hold on a second.", "No, no, no, no, no."])
def test_more_ways_to_say_stop(text):
    assert is_stop(text)


@pytest.mark.parametrize("text", ["No, no.", "Is it still raining?", "Wait for the bus", "Still not good"])
def test_not_a_stop(text):
    assert not is_stop(text)


def test_okay_needs_no_answer_unless_jarvis_asked():
    for text in ("Okay.", "Okay, very good. Thank you.", "Thanks, Jarvis."):
        assert needs_no_answer(text, jarvis_asked=False)
        assert not needs_no_answer(text, jarvis_asked=True)
    for text in ("Okay, so", "Okay, well", "Would you"):
        assert needs_no_answer(text, jarvis_asked=True)
    for text in ("Now", "So?", "Okay?", "Okay, open Notepad", "How are you?", "Yeah."):
        assert not needs_no_answer(text, jarvis_asked=False)


def test_knows_whether_jarvis_asked_something():
    asked = {"role": "assistant", "content": "Want a timer? "}
    assert ends_with_question([asked, {"role": "user", "content": "Okay"}])
    assert not ends_with_question([asked, {"role": "assistant", "content": "Done."}])
    assert not ends_with_question([])


async def test_okay_is_remembered_but_not_answered(manager):  # noqa: F811
    said, handled = [], []
    processor = router_processor(manager, ConfirmGate(), said)
    processor.on_handled = lambda kind, detail: handled.append(kind)
    assert await processor.handle("Okay.") is True
    assert said == [] and handled == ["quiet"]
    assert processor.pushed[0].messages == [{"role": "user", "content": "Okay."}]


async def test_yes_save_it_runs_the_action(manager):  # noqa: F811
    async def run():
        return "Saved."

    gate, said = ConfirmGate(), []
    gate.ask(PendingAction(prompt=SAVE, run=run, from_tool=False))
    assert await router_processor(manager, gate, said).handle("Yes, save it.", local=True) is True
    assert said == ["Saved."]


@pytest.fixture
def talking(engine):  # noqa: F811
    """An engine in the middle of an answer. pushed: what it sends to the voice or to Claude."""
    pushed = []

    async def push_frame(frame):
        pushed.append(frame)

    engine.gate = FakeGate()
    engine.dictation = SimpleNamespace()
    engine.brain = SimpleNamespace(router=SimpleNamespace(push_frame=push_frame), llm=None)
    engine.pushed = pushed
    engine._on_llm(LLMFullResponseStartFrame())
    return engine


def noise(engine):  # noqa: F811
    async def happens():
        engine._on_wake()
        engine._on_nothing_heard()

    engine.run(happens())
    engine.run(happens_later())


async def happens_later():
    """Lets the tasks that were just started run."""


def claude_wrote(engine, text):  # noqa: F811
    engine._on_llm(LLMTextFrame(text))
    engine._on_llm(LLMFullResponseEndFrame())


def test_after_a_noise_jarvis_goes_on_with_the_part_not_spoken_yet(talking):
    claude_wrote(talking, "It will rain. Take an umbrella. Maybe boots.")
    talking._on_spoken(TTSTextFrame("It will rain.", "sentence"))
    noise(talking)
    assert [frame.text for frame in talking.pushed] == ["Take an umbrella. Maybe boots."]
    talking._on_spoken(TTSTextFrame("Take an umbrella.", "sentence"))
    noise(talking)
    assert talking.pushed[1].text == "Maybe boots."
    assert talking.false_cuts == 2


def test_a_noise_after_the_answer_says_nothing(talking):
    claude_wrote(talking, "It will rain.")
    talking._on_spoken(TTSTextFrame("It will rain.", "sentence"))
    noise(talking)
    assert talking.pushed == [] and talking.events[-1] == {"type": "status", "value": "idle"}


def test_a_noise_while_claude_thinks_or_before_a_tool_began_lets_claude_go_on(talking):
    """Phase 10 sent nothing, because a second model request could run a tool twice. Since 0.16.0 a
    tool that began goes on and its result is there, so Claude finishes the request."""
    noise(talking)
    assert [frame.run_llm for frame in talking.pushed] == [True]
    talking.claude_busy = talking.tools_running = True
    noise(talking)
    assert len(talking.pushed) == 2 and NOISE_NOTE in str(talking.pushed[1].messages)
    talking.claude_busy = True
    noise(talking)
    assert len(talking.pushed) == 2, "after two false cuts the user is told instead"
    assert {"type": "error", "message": NOISE_CUT_ANSWER, "outcome": "incomplete"} in talking.events


async def test_real_words_drop_the_old_answer(talking):
    claude_wrote(talking, "It will rain. Take an umbrella.")
    talking._on_wake()
    talking._on_transcript(TranscriptionFrame(text="And tomorrow?", user_id="", timestamp=""))
    assert talking.cut_off == "" and talking.reply_text == ""


class FakeApp:
    """One app's volume in Windows, as pycaw shows it."""

    def __init__(self, name, volume, playing=True):
        self.Identifier, self.State, self.volume = name, int(playing), volume
        self.ProcessId = 1
        self.SimpleAudioVolume = self

    def GetMasterVolume(self):
        return self.volume

    def SetMasterVolume(self, volume, context):
        self.volume = volume


def ducker(tmp_path, *apps):
    duck = MusicDucker(lambda: list(apps), tmp_path / "turned_down.json")
    duck.enabled = True
    return duck


@pytest.mark.windows_only
def test_music_gets_quiet_and_comes_back(tmp_path):
    music, paused = FakeApp("music", 0.8), FakeApp("paused", 0.5, playing=False)
    duck = ducker(tmp_path, music, paused)
    duck.follow("listening")
    duck.follow("thinking")
    duck.thread.submit(lambda: None).result()
    assert music.volume == pytest.approx(0.8 * QUIET) and paused.volume == 0.5
    duck.follow("idle")
    duck.restore().result()
    assert music.volume == 0.8 and not duck.file.exists()


@pytest.mark.windows_only
def test_volumes_come_back_after_a_crash_unless_you_changed_them(tmp_path):
    music, video = FakeApp("music", 0.8), FakeApp("video", 0.6)
    ducker(tmp_path, music, video).turn_down()
    video.volume = 0.9
    ducker(tmp_path, music, video).restore().result()
    assert music.volume == 0.8 and video.volume == 0.9


@pytest.mark.windows_only
def test_switched_off_it_changes_nothing(tmp_path):
    music = FakeApp("music", 0.8)
    duck = ducker(tmp_path, music)
    duck.enabled = False
    duck.follow("listening")
    duck.thread.submit(lambda: None).result()
    assert music.volume == 0.8


def test_too_short_interruption_resumes_without_another_model_call(talking):
    claude_wrote(talking, "Already said. Still to say.")
    talking._on_spoken(TTSTextFrame("Already said.", "sentence"))

    async def brief_noise():
        talking._on_wake()
        talking._after_turn(False)

    talking.run(brief_noise())
    talking.run(happens_later())
    assert [frame.text for frame in talking.pushed] == ["Still to say."]


# Roadmap phase 5, slice 3: "mm-hmm" while Jarvis talks, and "go on".

@pytest.mark.parametrize("text", ["Mm-hmm.", "Okay.", "Uh-huh", "Yeah, right.", "I see.", "Da.", "Aha", "Bine."])
def test_a_backchannel(text):
    from brain.confirm import is_backchannel
    assert is_backchannel(text)


@pytest.mark.parametrize("text", ["Okay, stop.", "Yeah, open Spotify", "Right now?", "What?", "No."])
def test_not_a_backchannel(text):
    from brain.confirm import is_backchannel
    assert not is_backchannel(text)


def heard(engine, text):  # noqa: F811
    frame = TranscriptionFrame(text=text, user_id="", timestamp="")
    frame.metadata.update(origin="mic", raw=text)
    return engine._on_transcript(frame)


def talked_over(engine, text):  # noqa: F811
    async def happens():
        engine.speaking = True
        engine._on_wake()
        return heard(engine, text)

    result = engine.run(happens())
    engine.run(happens_later())
    return result


def test_mm_hmm_mid_reply_lets_jarvis_go_on(talking):
    claude_wrote(talking, "It will rain. Take an umbrella. Maybe boots.")
    talking._on_spoken(TTSTextFrame("It will rain.", "sentence"))
    assert talked_over(talking, "Mm-hmm.") is False
    assert [frame.text for frame in talking.pushed] == ["Take an umbrella. Maybe boots."]
    assert talking.false_cuts == 0
    assert "user" not in [event["type"] for event in talking.events]


def test_mm_hmm_never_swallows_a_yes_that_is_waiting(talking):
    async def run():
        return "Sent."

    talking.approvals.add(PendingAction(prompt="Send it? Say yes or no.", run=run, from_tool=False))
    claude_wrote(talking, "I wrote the email. Should I send it?")
    assert talked_over(talking, "Yeah.") is not False
    assert talking.pushed == []


def test_mm_hmm_while_claude_still_writes_asks_it_to_go_on(talking):
    talking._on_llm(LLMTextFrame("It will rain, "))
    assert talked_over(talking, "Uh-huh.") is False
    assert "Uh-huh." in talking.pushed[0].messages[0]["content"]


def test_go_on_gives_the_part_that_was_cut_off(talking):
    claude_wrote(talking, "It will rain. Take an umbrella.")
    talking._on_spoken(TTSTextFrame("It will rain.", "sentence"))
    talked_over(talking, "Wait.")
    assert talking.take_rest() == "Take an umbrella." and talking.take_rest() == ""


async def test_go_on_is_answered_without_claude(manager):  # noqa: F811
    said, handled = [], []
    processor = router_processor(manager, ConfirmGate(), said)
    processor.on_handled = lambda kind, detail: handled.append(detail)
    processor.take_rest = lambda: "Take an umbrella."
    assert await processor.handle("Sorry, go on.", local=True) is True
    assert said == ["Take an umbrella."] and handled == ["resume"]
    processor.take_rest = lambda: ""
    assert await processor.handle("Continue", local=True) is False

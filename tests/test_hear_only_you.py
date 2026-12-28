"""Reliability plan, phase 1 (28 December 2026): Jarvis hears only its user. Never a virtual cable,
no answer to a song, one sentence out of two halves, and a reason for each silence. The situations
come from the user's talk log; every word and name here is made up."""
import time
from types import SimpleNamespace

import pytest
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import LLMFullResponseStartFrame, LLMTextFrame, TranscriptionFrame

import voice.engine as engine_module
from brain.confirm import PendingAction
from brain.pipeline import without_last_question
from core.db import add_history, connect, replace_last_question
from tests.test_engine import engine  # noqa: F401
from tests.test_wake_word import FakeTurnModel, FakeVad, frame, hears
from voice import profiles
from voice.audio import is_sound_mapper, non_bluetooth_microphone, real_microphone
from voice.ducking import MusicDucker
from voice.engine import JOIN_SECS, VoiceEngine
from voice.name import says_name
from voice.wake_word import WakeWordGate, join_sentences, unfinished

MAPPER = {"index": 0, "name": "Microsoft Sound Mapper - Input"}
WEBCAM = {"index": 1, "name": "Microphone (Webcam)"}
CABLE = {"index": 2, "name": "CABLE Output (VB-Audio Virtual "}
BUDS = {"index": 4, "name": "Headset (Buds Hands-Free AG Audi"}


# The microphone

def test_the_sound_mapper_is_never_taken_for_a_microphone_of_its_own():
    assert is_sound_mapper(MAPPER["name"]) and not is_sound_mapper(WEBCAM["name"])
    assert non_bluetooth_microphone([MAPPER, CABLE, BUDS, WEBCAM]) == WEBCAM


@pytest.mark.windows_only
def test_the_mapper_says_which_microphone_it_really_is(monkeypatch):
    """Before: a cable behind the mapper counted as "Microsoft Sound Mapper", a real microphone."""
    monkeypatch.setattr(profiles, "input_devices", lambda: [MAPPER, CABLE, WEBCAM])
    monkeypatch.setattr("pycaw.pycaw.AudioUtilities", SimpleNamespace(
        GetMicrophone=lambda: None, GetSpeakers=lambda: SimpleNamespace(FriendlyName="Speakers"),
        CreateDevice=lambda device: SimpleNamespace(FriendlyName=CABLE["name"])))
    assert profiles.device_pair(0) == f"{CABLE['name']} / Speakers"
    assert profiles.device_pair(1) == f"{WEBCAM['name']} / Speakers"


@pytest.mark.parametrize("devices, default, wanted", [
    ([MAPPER, CABLE, WEBCAM], CABLE["name"], WEBCAM),
    ([MAPPER, CABLE, BUDS, WEBCAM], "", WEBCAM),
    ([MAPPER, CABLE, {"index": 5, "name": "Desk mic"}, WEBCAM], "Microphone (Webcam)", WEBCAM),
    ([MAPPER, CABLE, BUDS], CABLE["name"], BUDS),
    ([MAPPER, CABLE], CABLE["name"], None),
])
def test_a_real_microphone_instead_of_the_cable(devices, default, wanted):
    assert real_microphone(devices, default) == wanted


def test_it_goes_back_when_windows_has_a_real_default_again_and_only_then(monkeypatch):
    me = SimpleNamespace(mic_reason="avoided_virtual", conversation=False, started_with=({}, "key"),
                         default_mic=CABLE["name"])
    for now, changed in ((CABLE["name"], False), (BUDS["name"], False), (WEBCAM["name"], True)):
        monkeypatch.setattr(engine_module, "device_pair", lambda index, now=now: f"{now} / Speakers")
        assert VoiceEngine._real_default_came(me) is changed
    me.default_mic = WEBCAM["name"]  # it started again with this one: nothing changed since
    assert VoiceEngine._real_default_came(me) is False


# Music and videos

def gate_with(events, plays, heard="", verdicts=(EndOfTurnState.COMPLETE,), named=True):
    gate = WakeWordGate("off", hears(heard) if named else None, FakeTurnModel(verdicts), lambda: events.append("open"),
                        lambda had_speech: events.append("end"), hear=hears(heard))

    async def push_frame(pushed, direction=None):
        pass

    async def something_plays():
        return plays

    gate.push_frame = push_frame
    gate.something_plays = something_plays
    gate.on_ignored = events.append
    return gate


async def says(gate, chunks=10):
    """Somebody talks for a moment and stops."""
    gate.vad = FakeVad([VADState.SPEAKING] * chunks + [VADState.QUIET] * 2)
    for _ in range(chunks + 2):
        await gate.process_frame(frame(1000), None)


@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("window", ["open_follow_up", "open_while_thinking"])
async def test_a_song_after_an_answer_opens_no_turn(window, named):
    """The talk log had thirty lines of a song, each answered by Claude."""
    events = []
    gate = gate_with(events, plays=True, heard="Dance with me tonight", named=named)
    getattr(gate, window)()
    await says(gate)
    assert "open" not in events and "playing" in events


async def test_the_name_still_works_over_a_song():
    events = []
    gate = gate_with(events, plays=True, heard="Jarvis, what time is it?")
    gate.open_follow_up()
    await says(gate)
    assert "open" in events and gate.by_name


async def test_a_follow_up_without_music_needs_no_name():
    events = []
    gate = gate_with(events, plays=False, heard="And tomorrow?")
    gate.open_follow_up()
    await says(gate)
    assert "open" in events and "playing" not in events and not gate.by_name


async def test_lets_talk_goes_on_while_something_plays():
    """The user asked for an open microphone; Claude may answer (silent) there."""
    events = []
    gate = gate_with(events, plays=True, heard="What do you think?")
    gate.always_open = True
    await says(gate)
    assert "open" in events


async def test_a_noise_never_makes_the_time_for_a_follow_up_longer():
    """Before: each cough gave 20 more seconds, so a room with people in it was heard for minutes."""
    gate = gate_with([], plays=False)
    gate.open_follow_up()
    ends = gate.follow_up_until
    await says(gate)
    gate.back_to_window()
    assert gate.follow_up_until == ends


class App:
    ProcessId = 7

    def __init__(self, level, active=True):
        self.level, self.State = level, int(active)


@pytest.mark.windows_only
@pytest.mark.parametrize("apps, plays", [
    ([App(0.2)], True), ([App(0.0)], False), ([App(0.2, active=False)], False), ([], False), ([App(0.0), App(0.1)], True),
])
async def test_only_an_app_that_can_be_heard_counts(tmp_path, monkeypatch, apps, plays):
    monkeypatch.setattr("voice.ducking.LOOK_EVERY_SECS", 0)
    duck = MusicDucker(lambda: apps, tmp_path / "turned_down.json")
    duck.loudness = lambda app: app.level
    assert await duck.plays() is plays


# Halves of a sentence

@pytest.mark.parametrize("text", ["Okay, just", "So don't", "Look for a cheap hotel and", "Open the", "Caută un hotel și"])
def test_unfinished(text):
    assert unfinished(text)


@pytest.mark.parametrize("text", ["Close the window.", "What time is it?", "Turn it on", "No, I don't want to", "Is it so?"])
def test_finished(text):
    assert not unfinished(text)


def test_two_halves_become_one_sentence():
    assert join_sentences("So don't.", "Open it, make a new one.") == "So don't Open it, make a new one."
    assert join_sentences("I have two.", "files on my desktop") == "I have two files on my desktop"
    assert join_sentences("Close the window.", "Open the door.") == "Close the window. Open the door."


@pytest.fixture
def hearing(engine, monkeypatch):  # noqa: F811
    """An engine whose sentences go nowhere: `sent` is what the router would get."""
    sent = []

    async def push_turn(turn_frame):
        sent.append(turn_frame)

    monkeypatch.setattr(engine, "_push_turn", push_turn)
    monkeypatch.setattr(engine_module, "WAIT_FOR_REST_SECS", 0.05)
    engine.gate = WakeWordGate("off", None, FakeTurnModel(), lambda: None, lambda had_speech: None)
    engine.barge_in = True
    routes = {"Set a timer for ten minutes.": "instant"}
    engine.brain = SimpleNamespace(router=SimpleNamespace(
        router=SimpleNamespace(route=lambda text: routes.get(text, "ai"))), llm=None)
    engine.sent_frames = sent
    return engine


def talk(engine, text, named=False):  # noqa: F811
    """The user's sentence is over and speech recognition has its words."""
    async def happens():
        engine._on_wake()
        return words(engine, text, named)

    return engine.run(happens())


def words(engine, text, named=False):  # noqa: F811
    engine.turn = {**engine.turn, "released": time.perf_counter(), "endpoint": 200}
    engine.words_input = engine.inputs
    said = TranscriptionFrame(text=text, user_id="", timestamp="")
    said.metadata.update(origin="mic", raw=text, named=named)
    return said if engine._on_transcript(said) else None


def wait(engine, secs):  # noqa: F811
    async def nothing():
        import asyncio
        await asyncio.sleep(secs)

    engine.run(nothing())


def shown(engine):  # noqa: F811
    return [event["text"] for event in engine.events if event["type"] == "user"]


def test_an_unfinished_sentence_waits_for_its_other_half(hearing):
    """ "So don't" and, half a second later, "open it, just make one" were two questions."""
    assert talk(hearing, "So don't.") is None and shown(hearing) == []
    whole = talk(hearing, "Open it, just make a new one.")
    assert whole.text == whole.metadata["raw"] == "So don't Open it, just make a new one."
    assert shown(hearing) == [whole.text] and "instead_of" not in whole.metadata


def test_without_another_half_it_is_the_whole_request(hearing):
    assert talk(hearing, "Okay, just") is None
    wait(hearing, 0.2)
    assert [one.text for one in hearing.sent_frames] == ["Okay, just"] == shown(hearing)
    assert hearing.went_on is None


def test_a_cough_does_not_lose_the_first_half(hearing):
    talk(hearing, "Look for a cheap hotel and")

    async def coughs():
        hearing._on_wake()
        hearing._on_nothing_heard()

    hearing.run(coughs())
    wait(hearing, 0.02)
    assert [one.text for one in hearing.sent_frames] == ["Look for a cheap hotel and"]


@pytest.mark.parametrize("how", ["mute", "typed"])
def test_the_half_that_waits_is_never_sent_after_mute_or_another_question(hearing, how):
    assert talk(hearing, "Okay, just") is None
    hearing.transcript_tap = SimpleNamespace()
    hearing.run(hearing._cancel_turn() if how == "mute" else hearing._send_text("stop"))
    wait(hearing, 0.2)
    assert [one.text for one in hearing.sent_frames] == ([] if how == "mute" else ["stop"])
    assert hearing.went_on is None
    if how == "mute":
        assert hearing.events[-1] == {"type": "status", "value": "idle"}


def test_going_on_before_claude_answers_is_one_question(hearing):
    first = talk(hearing, "Close the big window.")
    assert first.text == "Close the big window."
    hearing._on_llm(LLMFullResponseStartFrame())
    whole = talk(hearing, "and the small one too")
    assert whole.text == "Close the big window and the small one too"
    assert whole.metadata["instead_of"] == "Close the big window."
    assert [event.get("went_on") for event in hearing.events if event["type"] == "user"] == [None, True]


@pytest.mark.parametrize("change", ["answered", "late", "tool", "stop", "approval"])
def test_what_is_never_joined(hearing, change):
    talk(hearing, "Close the big window.")
    hearing._on_llm(LLMFullResponseStartFrame())
    if change == "answered":
        hearing._on_llm(LLMTextFrame("Which one? "))
    if change == "late":
        hearing.sent["ended"] -= JOIN_SECS + 1
    if change == "tool":
        hearing.tools_running = 1
    if change == "approval":
        async def run():
            return "Done."
        hearing.approvals.add(PendingAction(prompt="Close it? Say yes or no.", run=run, from_tool=False))
    said = "Stop." if change == "stop" else "What is the weather like?"
    assert talk(hearing, said).text == said


def test_an_instant_command_and_an_answer_never_wait(hearing):
    assert talk(hearing, "Set a timer for ten minutes.").text == "Set a timer for ten minutes."
    hearing.last_spoken = "Shall I open it?"
    hearing.turn_opened_by = "key"
    assert not hearing._half_a_sentence(SimpleNamespace(text="No, I don't", metadata={}), asked_question=True)


def test_claude_gets_the_whole_sentence_in_place_of_the_half():
    before = [{"role": "assistant", "content": "Hi."}]
    half = {"role": "user", "content": "Close the big window.\n\n[Now: Monday]"}
    assert without_last_question([*before, half], "Close the big window.") == before
    answered = [*before, half, {"role": "assistant", "content": "Done."}]
    assert without_last_question(answered, "Close the big window.") == answered
    assert without_last_question([], "Close") == []


def test_the_history_keeps_the_whole_sentence_only(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_history(db, "user", "Close the zebra.", 3)
    replace_last_question(db, "Close the zebra and the giraffe.", 3)
    assert [row[0] for row in db.execute("SELECT text FROM history")] == ["Close the zebra and the giraffe."]
    found = "SELECT count(*) FROM history_index WHERE history_index MATCH ?"
    assert db.execute(found, ("giraffe",)).fetchone()[0] == 1
    assert db.execute(found, ("zebra",)).fetchone()[0] == 1
    add_history(db, "assistant", "Done.", 3)
    replace_last_question(db, "Something new.", 3)
    assert db.execute("SELECT count(*) FROM history").fetchone()[0] == 3
    db.close()


# Why Jarvis stayed quiet

def why(engine):  # noqa: F811
    return [event["why"] for event in engine.events if event["type"] == "ignored"]


def test_um_is_ignored_also_while_jarvis_listens_for_more(hearing):
    """0.13.3 ignored it only outside the time for a follow-up, which is when nobody could say it."""
    hearing.gate.follow_up_until = time.monotonic() + 20
    assert talk(hearing, "Um") is None
    assert why(hearing) == ["noise"] and shown(hearing) == []


def test_words_without_the_name_may_be_meant_for_somebody_else(hearing):
    assert talk(hearing, "They were cheaper last week").metadata["overheard"]
    assert "overheard" not in talk(hearing, "What is the weather like?", named=True).metadata
    hearing.turn_opened_by = "key"
    assert "overheard" not in words(hearing, "Tell me a story").metadata


def test_music_is_explained_once_a_minute(hearing):
    for _ in range(5):
        hearing._on_playing("playing")
    assert why(hearing) == ["playing"]


def test_the_name_at_either_end_counts():
    assert says_name("Jarvis, stop.") and says_name("What time is it, Jarvis?")
    assert not says_name("I told him about it")

"""Round 3, 05: "Check my microphone" says one true thing about the level, a saved Windows
endpoint is only used when it can't be confused, the microphone is opened again once and never
after Stop, and the pause corpus shows where a sentence would be cut. All sound and all devices
here are made up; nothing was measured on a real microphone."""
import asyncio
import time
from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.audio.turn.base_turn_analyzer import EndOfTurnState
from pipecat.audio.vad.vad_analyzer import VADState
from pipecat.frames.frames import InputAudioRawFrame

from tests.test_wake_word import CHUNK_SAMPLES, FakeTurnModel, FakeVad, frame, make_gate, say_jarvis
from tests.test_whole_engine import PassOn, whole_engine  # noqa: F401
from voice import audio, profiles
from voice import engine as engine_module
from voice.audio import MicRecovery, judge_microphone, microphone_by_endpoint
from voice.push_to_talk import PushToTalkGate

RATE = 16000
FRAME_MS = CHUNK_SAMPLES * 1000 // RATE  # 80


def noise(seconds: float, dbfs: float, seed=1) -> np.ndarray:
    """A steady hiss, like a fan, at about this level."""
    samples = np.random.default_rng(seed).normal(0, 1, int(seconds * RATE))
    return (samples * 32768 * 10 ** (dbfs / 20)).astype(np.int16)


def talking(seconds: float, dbfs: float, room: float = -70.0, said: float = 0.6) -> np.ndarray:
    """Made-up speech: bursts of a 180 Hz tone with pauses between them (`said` of the time),
    over the room's hiss. It has a voice's rhythm and level, nothing more."""
    count = int(seconds * RATE)
    tone = np.sin(2 * np.pi * 180 * np.arange(count) / RATE) * 32768 * 10 ** (dbfs / 20) * 1.41
    rhythm = (np.arange(count) % int(0.5 * RATE)) < int(0.5 * RATE * said)
    return np.clip(tone * rhythm + noise(seconds, room, seed=2), -32768, 32767).astype(np.int16)


@pytest.mark.parametrize("quiet, speech, result", [
    (noise(2, -65), talking(5, -20, -65), "ok"),
    (noise(2, -65), talking(5, -52, -65), "too_quiet"),
    (noise(2, -65), talking(5, -3, -65) * 3, "overloaded"),        # int16 wraps: full-scale samples
    (noise(2, -38), noise(5, -38, seed=3), "noisy"),                # a fan alone never passes
    (noise(2, -38), talking(5, -32, -38), "noisy"),                 # a voice barely over the fan
    (noise(2, -65), noise(5, -65, seed=3), "too_little_speech"),    # nobody talked
    (noise(2, -65), talking(5, -20, -65, said=0.1), "too_little_speech"),  # one short word
    (np.zeros(2 * RATE, np.int16), np.zeros(5 * RATE, np.int16), "silent"),
    (np.zeros(0, np.int16), np.zeros(0, np.int16), "no_signal"),
])
def test_the_check_tells_the_ways_a_microphone_fails_apart(quiet, speech, result):
    if result == "overloaded":
        speech = np.clip(talking(5, -3, -65).astype(np.int32) * 3, -32768, 32767).astype(np.int16)
    answer = judge_microphone(quiet, speech)
    assert answer["result"] == result
    assert answer["message"] and answer["next"] and "\n" not in answer["next"]
    assert "understood" not in answer["message"]  # loudness is never called intelligibility


def test_overload_at_the_microphone_and_clipping_by_the_gain_are_two_findings(monkeypatch):
    loud = np.clip(talking(5, -3, -65).astype(np.int32) * 3, -32768, 32767).astype(np.int16)
    raw = judge_microphone(noise(2, -65), loud)
    assert raw["result"] == "overloaded" and raw["detail"]["saturated_in"] >= audio.CHECK_OVERLOADED
    monkeypatch.setattr(audio, "GAIN_LIMITER", False)  # the old plain clip, to see the second kind
    pushed = judge_microphone(noise(2, -65), talking(5, -20, -65), gain=30)
    assert pushed["result"] == "clipping"
    assert pushed["detail"]["saturated_in"] == 0 and pushed["detail"]["clipped"] > 0


def test_the_room_is_measured_in_the_quiet_part_and_the_voice_only_where_it_stands_out():
    detail = judge_microphone(noise(2, -60), talking(5, -20, -60))["detail"]
    assert -63 < detail["noise"] < -57 and -23 < detail["voice"] < -14
    assert 2.5 < detail["speech_secs"] < 3.5  # 60 % of five seconds


# --- the check itself: listens only, changes nothing ------------------------------------------

class Saved(dict):
    def __init__(self, values):
        super().__init__(values)
        self.writes = []

    def set(self, key, value):
        self.writes.append(key)


def checking_engine(feed, **changes):
    events = []
    gate = SimpleNamespace(held=False, muted=False, tap=None, recent=np.zeros(0, np.int16))
    engine = SimpleNamespace(gate=gate, status="idle", checking=False, cancel_check=False, muted=False,
                             on_event=events.append, events=events,
                             manager=SimpleNamespace(app_settings=Saved({"gain": "auto"})))
    for key, value in changes.items():
        setattr(engine, key, value)

    def push(event):
        events.append(event)
        feed(engine, event)

    engine.on_event = push
    return engine


@pytest.fixture
def quick_check(monkeypatch):
    """Seven seconds pass at once: the made-up microphone delivers 0.1 s per tick."""
    async def no_wait(seconds):
        pass

    monkeypatch.setattr(profiles.asyncio, "sleep", no_wait)


async def test_a_check_listens_with_the_gate_closed_and_saves_nothing(quick_check):
    quiet, speech = noise(2, -65), talking(5, -20, -65)
    position = {"quiet": 0, "speech": 0}
    was_muted = []

    def feed(engine, event):
        source = quiet if event["step"] == "quiet" else speech
        start = position[event["step"]]
        position[event["step"]] = start + RATE // 10
        engine.gate.tap.append(source[start:start + RATE // 10].tobytes())
        was_muted.append(engine.gate.muted and engine.checking)

    engine = checking_engine(feed)
    engine.gate.tap = None
    # the first tick has no sound yet: the microphone answers after the first event
    result = await profiles.check_microphone(engine)
    assert result["result"] == "ok"
    assert all(was_muted) and len(was_muted) == 70
    assert engine.gate.tap is None and not engine.gate.muted and not engine.checking
    assert engine.manager.app_settings.writes == []
    assert {event["type"] for event in engine.events} == {"mic_check"}
    assert set(engine.events[0]) == {"type", "step", "message", "left", "level"}  # numbers, no sound
    assert [event["step"] for event in engine.events[::10]] == ["quiet", "quiet"] + ["speech"] * 5


@pytest.mark.parametrize("changes, said", [
    ({"status": "speaking"}, "Wait until Jarvis is ready."),
    ({"checking": True}, "Wait until Jarvis is ready."),
    ({"muted": True}, "The microphone is muted. Unmute it first."),
])
async def test_a_check_never_starts_over_an_answer_another_check_or_mute(quick_check, changes, said):
    engine = checking_engine(lambda engine, event: None, **changes)
    assert await profiles.check_microphone(engine) == {"error": said}
    assert engine.events == [] and engine.gate.tap is None


@pytest.mark.parametrize("stop", ["cancel_check", "muted"])
async def test_cancel_and_mute_stop_a_check_at_once(quick_check, stop):
    def feed(engine, event):
        if len(engine.events) == 5:
            setattr(engine, stop, True)

    engine = checking_engine(feed)
    result = await profiles.check_microphone(engine)
    assert result["result"] == "stopped" and len(engine.events) == 5
    assert engine.gate.tap is None and not engine.checking
    assert engine.gate.muted is (stop == "muted")  # Mute stays; Cancel gives the gate back


async def test_the_gate_hands_its_sound_to_a_check_only_while_one_runs():
    gate = make_gate([])
    await gate.process_frame(frame(100), None)
    assert gate.tap is None
    gate.muted, gate.tap = True, []
    await gate.process_frame(frame(100), None)
    await gate.process_frame(InputAudioRawFrame(audio=b"\0\0" * 480, sample_rate=48000, num_channels=1), None)
    assert len(gate.tap) == 1 and len(gate.tap[0]) == CHUNK_SAMPLES * 2
    assert gate.chunks == [] and not gate.held  # muted: nothing was listened to


# --- B: Windows' endpoint id ------------------------------------------------------------------

ENDS = [{"id": "{0.0.1.00000000}.{aaa}", "name": "Microphone (USB Audio Device)"},
        {"id": "{0.0.1.00000000}.{bbb}", "name": "Headset (Galaxy Buds Hands-Free AG Audio)"}]
DEVICES = [{"index": 3, "name": "Microphone (USB Audio Device)"},
           {"index": 9, "name": "Headset (Galaxy Buds Hands-Free AG Audio)"[:31]}]


def test_a_saved_endpoint_finds_its_microphone_after_the_numbers_changed():
    assert microphone_by_endpoint("{0.0.1.00000000}.{bbb}", ENDS, DEVICES) == (9, "endpoint")
    moved = [{"index": 1, "name": DEVICES[1]["name"]}, {"index": 2, "name": DEVICES[0]["name"]}]
    assert microphone_by_endpoint("{0.0.1.00000000}.{bbb}", ENDS, moved) == (1, "endpoint")
    assert microphone_by_endpoint("{0.0.1.00000000}.{aaa}", ENDS, moved) == (2, "endpoint")


def test_an_unplugged_endpoint_is_missing_and_twins_are_never_guessed_between():
    assert microphone_by_endpoint("{0.0.1.00000000}.{zzz}", ENDS, DEVICES) == (None, "endpoint_missing")
    assert microphone_by_endpoint("{0.0.1.00000000}.{aaa}", ENDS, DEVICES[1:]) == (None, "endpoint_missing")
    twins = ENDS + [{"id": "{0.0.1.00000000}.{ccc}", "name": "Microphone (USB Audio Device)"}]
    two = DEVICES + [{"index": 4, "name": "Microphone (USB Audio Device)"}]
    for wanted in ("{0.0.1.00000000}.{aaa}", "{0.0.1.00000000}.{ccc}"):
        assert microphone_by_endpoint(wanted, twins, two) == (None, "endpoint_ambiguous")
    assert microphone_by_endpoint("{0.0.1.00000000}.{bbb}", twins, two) == (9, "endpoint")


def test_the_endpoint_path_is_off_until_it_is_proven_on_windows(monkeypatch):
    """Off, a saved id changes nothing: the name rules decide, as before."""
    assert audio.ENDPOINT_IDENTITY is False
    asked = []
    monkeypatch.setattr(engine_module, "input_devices", lambda: DEVICES)
    monkeypatch.setattr(engine_module, "microphone_endpoints", lambda: asked.append(1) or ENDS)
    me = SimpleNamespace(mic_reason="")
    settings = {"input_device": 3, "favourite_mic": "", "favourite_mic_id": "{0.0.1.00000000}.{bbb}"}
    assert engine_module.VoiceEngine._microphone(me, settings) == 3 and me.mic_reason == "chosen"
    assert asked == []
    monkeypatch.setattr(engine_module, "ENDPOINT_IDENTITY", True)
    assert engine_module.VoiceEngine._microphone(me, settings) == 9 and me.mic_reason == "endpoint"
    settings["favourite_mic_id"] = "{0.0.1.00000000}.{gone}"  # unplugged: the saved choice stays, the rules decide
    assert engine_module.VoiceEngine._microphone(me, settings) == 3 and me.mic_reason == "chosen"
    assert settings["favourite_mic_id"] == "{0.0.1.00000000}.{gone}"


# --- C: one recovery --------------------------------------------------------------------------

def test_twenty_notifications_in_a_second_are_one_try():
    recovery = MicRecovery()
    answers = [recovery.may(100 + i * 0.05) for i in range(20)]
    assert answers.count("go") == 1 and set(answers[1:]) == {"debounced"}


def test_tries_run_out_and_only_a_reset_starts_them_again():
    recovery = MicRecovery()
    answers = [recovery.may(100 + i * 4) for i in range(6)]
    assert answers == ["go", "go", "go", "give_up", "gave_up", "gave_up"]
    recovery.reset()
    assert recovery.may(130) == "go"


@pytest.mark.parametrize("held", ["stopped", "muted", "private", "phone_line", "busy"])
def test_stop_mute_private_and_the_phone_line_come_before_every_retry(held):
    recovery = MicRecovery()
    for i in range(20):
        assert recovery.may(100 + i * 10, **{held: True}) == held
    assert recovery.tries == []  # waiting never uses up a try
    assert recovery.may(400) == "go"


def test_stop_wins_over_mute_and_the_rest():
    assert MicRecovery().may(1, stopped=True, muted=True, private=True, phone_line=True, busy=True) == "stopped"


def watched(monkeypatch, **changes):
    """An engine's watcher with made-up devices: counts what it opens."""
    starts, events = [], []

    async def restart(settings, key, recovery=False):
        starts.append(recovery)

    async def heal():
        starts.append("heal")

    monkeypatch.setattr(engine_module, "WATCH_EVERY_SECS", 0)
    monkeypatch.setattr(engine_module, "device_pair", lambda index: "Webcam / Bose")
    monkeypatch.setattr(engine_module, "microphones_connected", lambda: ["Webcam"])
    me = SimpleNamespace(status="idle", checking=False, device_index=None, conversation=False, muted=False,
                         pair="Webcam / Speakers", started_with=({"tts": "natural"}, "fake"),
                         _restart=restart, _heal=heal, gate=None, _favourite_came=lambda: False,
                         _real_default_came=lambda: False,
                         mic_recovery=MicRecovery(), mics_at_give_up=None, switching_privacy=False,
                         live_calls={}, on_event=events.append)
    me._recover = lambda why: engine_module.VoiceEngine._recover(me, why)
    for key, value in changes.items():
        setattr(me, key, value)
    return me, starts, events


async def test_a_changed_device_is_followed_once(monkeypatch):
    me, starts, events = watched(monkeypatch)
    await engine_module.VoiceEngine._watch_mic(me)
    assert starts == [True] and events == []
    for _ in range(19):  # Windows says it nineteen more times
        assert await me._recover("changed") is False
    assert starts == [True]


@pytest.mark.parametrize("changes", [
    {"started_with": None}, {"muted": True}, {"switching_privacy": True},
    {"live_calls": {1: object()}}, {"status": "speaking"}, {"checking": True},
])
async def test_nothing_is_opened_after_stop_while_muted_private_or_on_the_phone(monkeypatch, changes):
    me, starts, events = watched(monkeypatch, **changes)
    for why in ("changed", "silent") * 10:
        assert await me._recover(why) is False
    assert starts == [] and events == []


async def test_a_dead_microphone_during_a_wake_turn_is_recovered_but_not_during_an_answer(monkeypatch):
    me, starts, _ = watched(monkeypatch, status="listening")
    assert await me._recover("silent") is True and starts == ["heal"]
    me.status = "thinking"
    me.mic_recovery.reset()
    assert await me._recover("silent") is False


async def test_devices_that_keep_changing_are_said_once_and_a_new_device_list_starts_again(monkeypatch):
    me, starts, events = watched(monkeypatch)
    clock = iter(range(100, 10_000, 5))
    monkeypatch.setattr(engine_module.time, "monotonic", lambda: next(clock))
    done = [await me._recover("changed") for _ in range(8)]
    assert done == [True] * 3 + [False] * 5
    assert events == [{"type": "mic_recovery", "state": "gave_up"}]
    monkeypatch.setattr(engine_module, "microphones_connected", lambda: ["Webcam", "Buds"])
    assert await me._recover("changed") is True and len(starts) == 4


def test_twenty_reconnects_leave_one_capture_one_answer_and_none_after_stop(whole_engine, monkeypatch):  # noqa: F811
    engine = whole_engine.engine
    captures = {"open": 0, "most": 0, "opened": 0}
    start, stop = engine._start, engine._stop

    async def counted_start(settings, key):
        await start(settings, key)
        captures["open"] += 1
        captures["opened"] += 1
        captures["most"] = max(captures["most"], captures["open"])

    async def counted_stop():
        if engine.gate:
            captures["open"] -= 1
        await stop()

    captures["open"] = 1  # the fixture's own start
    microphones = []

    def new_devices(params):
        """Each start opens its own microphone, as the real transport does."""
        microphones.append(PassOn())
        return SimpleNamespace(input=lambda: microphones[-1], output=PassOn,
                               echo=SimpleNamespace(lost_db=lambda: 0.0, set_headset_mode=lambda on: None))

    monkeypatch.setattr(engine_module, "EchoCancellingTransport", new_devices)
    monkeypatch.setattr(engine, "_start", counted_start)
    monkeypatch.setattr(engine, "_stop", counted_stop)
    monkeypatch.setattr(engine_module, "microphones_connected", lambda: ["Fake"])
    monkeypatch.setattr(MicRecovery, "DEBOUNCE_SECS", 0)  # twenty real reconnects, spaced out
    monkeypatch.setattr(MicRecovery, "MAX_TRIES", 99)

    async def reconnect_twice_at_once():
        return await asyncio.gather(engine._recover("changed"), engine._recover("changed"))

    for _ in range(10):
        assert engine.run(reconnect_twice_at_once(), timeout=60) == [True, True]
    assert captures == {"open": 1, "most": 1, "opened": 20}

    whole_engine.settings.set("corrections", [{"heard": "What lime is", "meant": "What time is", "whole": False}])
    sound = (np.sin(np.arange(16000) / 10) * 16000).astype(np.int16).tobytes()
    engine.run(engine._press())
    assert len(microphones) == 20
    engine.run(microphones[-1].push_frame(InputAudioRawFrame(sound, 16000, 1)))
    time.sleep(0.2)
    engine.run(engine._release())
    def of(kind):
        return [event for event in whole_engine.events if event["type"] == kind]

    for _ in range(300):
        if of("assistant_end"):
            break
        time.sleep(0.05)
    time.sleep(0.5)
    # one command, one answer (the stand-in voice is shared by all 21 pipelines, so the events count)
    assert len(of("user")) == 1 and len(of("assistant_end")) == 1
    assert "It's" in of("assistant")[-1]["text"]

    running = engine.started_with
    engine.started_with = None  # what Stop does first
    for _ in range(20):
        assert engine.run(engine._recover("changed")) is False
        assert engine.run(engine._recover("silent")) is False
    engine.run(engine._restart(*running, recovery=True))  # one that was already waiting for its turn
    assert captures["opened"] == 20 and engine.started_with is None
    engine.started_with = running


# --- D: where a sentence would be cut ---------------------------------------------------------

SPEAKING, QUIET = VADState.SPEAKING, VADState.QUIET
VAD_LAG = 3  # frames (0.24 s) until the VAD calls a pause a pause: SHORT_PAUSE_SECS and one frame
FALLBACK = 19  # frames (1.5 s) of silence that end a turn whatever the turn model says
SENTENCES = ["Set a timer for … fifteen minutes", "Pune un temporizator de … cincisprezece minute"]


def two_parts(pause_ms: int, tail: int = FALLBACK + 2):
    """VAD states for a sentence said in two parts with a pause between, then silence."""
    pause = round(pause_ms / FRAME_MS)
    lag = min(pause, VAD_LAG)
    first = [SPEAKING] * 8 + [SPEAKING] * lag + [QUIET] * (pause - lag)
    return first, [SPEAKING] * 6 + [SPEAKING] * VAD_LAG + [QUIET] * tail


async def by_name(pause_ms: int, verdicts) -> dict:
    """The same sentence opened by the name. Returns whether its end was cut, why the turn
    ended and how long after the last word."""
    first, second = two_parts(pause_ms)
    events = []
    gate = make_gate(events, FakeTurnModel(verdicts, fallback_frames=FALLBACK))
    await say_jarvis(gate)
    gate.vad = FakeVad(first + second)
    ended_at = None
    for index in range(len(first) + len(second)):
        await gate.process_frame(frame(5), None)
        if "end:True" in events:
            ended_at = index
            break
    last_word = len(first) + 6 - 1
    return {"cut": ended_at is not None and ended_at < last_word, "ended_by": gate.ended_by,
            "delay_ms": (ended_at - last_word) * FRAME_MS if ended_at is not None and ended_at >= last_word else None}


@pytest.mark.parametrize("sentence", SENTENCES)
@pytest.mark.parametrize("pause_ms, questions", [(250, 0), (500, 1), (900, 1)])
async def test_a_pause_in_the_middle_never_cuts_a_sentence_the_turn_model_calls_unfinished(sentence, pause_ms, questions):
    """The words don't matter to the stand-ins: the rule is the same for both languages."""
    heard = await by_name(pause_ms, [EndOfTurnState.INCOMPLETE] * questions + [EndOfTurnState.COMPLETE])
    assert heard == {"cut": False, "ended_by": "smart_turn", "delay_ms": (VAD_LAG + 1) * FRAME_MS}


@pytest.mark.parametrize("pause_ms, cut", [(250, False), (500, True), (900, True)])
async def test_a_turn_model_that_is_wrong_at_the_pause_cuts_the_ending(pause_ms, cut):
    """The one way a 0.5 s or 0.9 s pause loses "fifteen minutes": the turn model calls
    "Set a timer for" finished. A 0.25 s pause is too short for the question to be asked."""
    heard = await by_name(pause_ms, [EndOfTurnState.COMPLETE] * 2)
    assert heard["cut"] is cut and heard["ended_by"] == "smart_turn"


async def test_a_soft_last_word_the_vad_misses_only_adds_nothing_and_ends_by_silence():
    """The sentence's last word is too quiet for the VAD: the turn still holds its sound (the
    recording goes on until the end) and ends at the long silence, 1.5 s after the last loud word."""
    events = []
    gate = make_gate(events, FakeTurnModel([EndOfTurnState.INCOMPLETE], fallback_frames=FALLBACK))
    await say_jarvis(gate)
    states = [SPEAKING] * 8 + [QUIET] * (FALLBACK + 1)
    gate.vad = FakeVad(states)
    for index, _ in enumerate(states):
        await gate.process_frame(frame(9 if index in (10, 11, 12) else 5), None)  # the soft word
        if "end:True" in events:
            break
    assert gate.ended_by == "silence" and index == 8 + FALLBACK - 1
    kept = np.frombuffer(b"".join(chunk.audio for chunk in gate.chunks), dtype=np.int16)
    assert np.count_nonzero(kept == 9) == 3 * CHUNK_SAMPLES


@pytest.mark.parametrize("pause_ms", [250, 500, 900])
async def test_with_the_key_a_pause_never_ends_the_turn(pause_ms):
    gate = PushToTalkGate("off")
    pushed = []

    async def push_frame(sent, direction=None):
        pushed.append(sent)

    gate.push_frame = push_frame
    first, second = two_parts(pause_ms, tail=1)
    await gate.press()
    for _ in first + second:
        await gate.process_frame(frame(5), None)
        assert gate.held
    assert await gate.release() is True and gate.ended_by == "key"
    sound = [sent for sent in pushed if isinstance(sent, InputAudioRawFrame)]
    assert sum(len(sent.audio) for sent in sound) == (len(first) + len(second)) * CHUNK_SAMPLES * 2


@pytest.mark.parametrize("heard", ["", "(coughing)", "the fan is loud"])
async def test_a_fan_or_a_cough_opens_no_turn_and_does_nothing(heard):
    """No name in what the recogniser makes of it: no wake, no turn, no command."""
    events = []
    gate = make_gate(events, heard=heard)
    gate.vad = FakeVad([SPEAKING, SPEAKING, QUIET] * 5)
    for _ in range(15):
        await gate.process_frame(frame(3000), None)
    assert events == [] and not gate.held and gate.chunks == []

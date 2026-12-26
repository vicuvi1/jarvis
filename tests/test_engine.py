import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ErrorFrame,
    LLMFullResponseEndFrame,
    LLMTextFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.processors.frame_processor import FrameDirection

import voice.engine as engine_module
from core.bus import EventBus
from voice.custom_words import fix_words, parse_words
from voice.dictation import DictationSwitch, clean_up, spoken_commands
from voice.engine import CLAUDE_UNREACHABLE, VoiceEngine
from voice.push_to_talk import PushToTalkGate


def settle(voice):
    """End what the engine still had scheduled (a reply on its way to the bus, the microphone
    watch) before its loop is closed: a coroutine that never ran would be "never awaited"."""
    async def end_all():
        waiting = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
        for task in waiting:
            task.cancel()
        await asyncio.gather(*waiting, return_exceptions=True)

    voice.run(end_all())


@pytest.fixture
def engine():
    events = []
    manager = SimpleNamespace(bus=EventBus(), db=None, app_settings={})
    voice = VoiceEngine(events.append, manager, mcp=None)
    voice.events = events
    yield voice
    settle(voice)
    voice.loop.call_soon_threadsafe(voice.loop.stop)
    while voice.loop.is_running():
        time.sleep(0.01)
    voice.loop.close()


def types(engine) -> list:
    return [event["type"] for event in engine.events]


def test_failed_start_is_reported_not_raised(engine, monkeypatch):
    async def broken_start(settings, api_key):
        raise OSError("no microphone")

    monkeypatch.setattr(engine, "_start", broken_start)
    engine.run(engine._restart({}, "key"))
    assert engine.events == [
        {"type": "status", "value": "loading"},
        {"type": "broken", "error": "OSError: no microphone"},
    ]


def test_typed_question_before_start_says_still_starting(engine):
    engine.run(engine._send_text("hello"))
    assert engine.events == [{"type": "error", "message": "Jarvis is still starting. Try again."}]


def test_latency_is_measured_from_key_release(engine):
    engine.turn = {"released": time.perf_counter() - 0.5}
    engine._on_transcript(TranscriptionFrame(text=" hi ", user_id="", timestamp=""))
    engine._on_llm(LLMTextFrame("Hello"))
    engine._on_audio(TTSAudioRawFrame(b"\0\0", 16000, 1))
    latency = engine.events[-1]
    assert latency["type"] == "latency"
    assert 500 <= latency["stt"] <= latency["llm"] <= latency["audio"] < 2000
    assert {"type": "user", "text": "hi", "spoken": True} in engine.events
    assert {"type": "assistant", "text": "Hello"} in engine.events


def test_status_follows_the_speaker(engine):
    engine._on_audio(BotStartedSpeakingFrame())
    engine._on_audio(BotStoppedSpeakingFrame())
    engine._on_llm(LLMFullResponseEndFrame())
    assert engine.events == [
        {"type": "status", "value": "speaking"},
        {"type": "status", "value": "idle"},
        {"type": "assistant_end"},
    ]


def test_claude_errors_are_spoken_at_most_every_20_seconds(engine, monkeypatch):
    spoken = []

    async def announce(text):
        spoken.append(text)

    monkeypatch.setattr(engine, "_announce", announce)
    llm = object()
    engine.brain = SimpleNamespace(llm=llm)

    async def two_errors():
        engine._on_error(ErrorFrame("offline", processor=llm))
        engine._on_error(ErrorFrame("offline", processor=llm))
        await asyncio.sleep(0)

    engine.run(two_errors())
    assert spoken == [CLAUDE_UNREACHABLE]
    assert types(engine) == ["error", "status", "error", "status"]


def test_other_errors_are_shown_but_not_spoken(engine, monkeypatch):
    monkeypatch.setattr(engine, "_announce", None)
    engine.brain = SimpleNamespace(llm=object())
    engine._on_error(ErrorFrame("STT broke", processor=object()))
    assert engine.events == [{"type": "error", "message": "STT broke"}]


def test_no_transcript_after_a_turn_says_didnt_catch_that(engine):
    turn = {"released": time.perf_counter()}
    engine.turn = turn
    engine._transcript_missing(turn)
    assert engine.events[-1] == {"type": "error", "message": "Didn't catch that. Try again.",
                                 "outcome": "not_heard"}


def test_a_virtual_cable_is_named_instead_of_try_again(engine):
    engine.pair = "CABLE Output (VB-Audio Virtual Cable) / Speakers"
    engine._say_not_heard()
    event = engine.events[-1]
    assert event["reason"] == "wrong_microphone" and "CABLE Output" in event["message"]
    engine.pair = "Microphone (HD Webcam) / Speakers"
    engine._say_not_heard()
    assert engine.events[-1]["message"] == "Didn't catch that. Try again."


def test_announcements_from_plugins_are_shown(engine):
    engine.run(engine.manager.bus.publish("announce", "Your timer is done."))
    assert engine.events == [{"type": "assistant", "text": "Your timer is done."},
                             {"type": "assistant_end"}]


def test_no_microphone_is_reported_and_retried(engine, monkeypatch):
    monkeypatch.setattr(engine_module, "input_devices", list)
    monkeypatch.setattr(engine_module, "RETRY_AFTER_FAILURE_SECS", 60)

    async def load_all():
        pass

    engine.manager.load_all = load_all
    engine.mcp = SimpleNamespace(start_all=load_all)
    engine.run(engine._restart({}, "key"))
    assert engine.events[-1] == {"type": "error", "message": engine_module.NO_MICROPHONE}
    assert engine.plugins_loaded
    assert engine.watch_task is not None and not engine.watch_task.done()


def test_two_restarts_at_once_run_one_after_the_other(engine, monkeypatch):
    running = []

    async def slow_start(settings, api_key):
        running.append(settings["n"])
        assert len(running) == 1
        await asyncio.sleep(0.05)
        running.pop()

    monkeypatch.setattr(engine, "_start", slow_start)

    async def both():
        await asyncio.gather(engine._restart({"n": 1}, "k"), engine._restart({"n": 2}, "k"))

    engine.run(both())
    assert types(engine).count("error") == 0


def test_rejected_api_key_gets_its_own_message(engine, monkeypatch):
    spoken = []

    async def announce(text):
        spoken.append(text)

    monkeypatch.setattr(engine, "_announce", announce)
    llm = object()
    engine.brain = SimpleNamespace(llm=llm)

    async def error():
        engine._on_error(ErrorFrame("401", processor=llm,
                                    category=engine_module.ErrorCategory.AUTHENTICATION))
        await asyncio.sleep(0)

    engine.run(error())
    assert engine.events == [{"type": "error", "message": engine_module.KEY_REJECTED, "turn": True},
                             {"type": "status", "value": "idle"}]
    assert spoken == ["Claude rejected my API key. Details are on screen."]


def test_restarts_slow_down_after_several_in_a_row(engine, monkeypatch):
    delays = []

    async def no_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(engine_module.asyncio, "sleep", no_sleep)
    for _ in range(4):
        engine.run(engine._heal())
    assert delays == [3, 3, 3, 30]
    assert engine.events == [{"type": "broken", "error": engine_module.KEEPS_STOPPING}]


def test_announcements_while_restarting_are_spoken_once_ready(engine, monkeypatch):
    pushed = []

    async def push_frame(frame):
        pushed.append(frame.text)

    async def start(settings, api_key):
        engine.brain = SimpleNamespace(router=SimpleNamespace(push_frame=push_frame))

    engine.run(engine.manager.bus.publish("announce", "Your timer is done."))
    assert pushed == []
    monkeypatch.setattr(engine, "_start", start)
    engine.run(engine._restart({}, "key"))
    assert pushed == ["Your timer is done."]
    assert engine.unspoken == []


def test_startup_time_is_logged(engine, monkeypatch):
    from loguru import logger

    async def start(settings, api_key):
        engine.brain = SimpleNamespace()

    monkeypatch.setattr(engine, "_start", start)
    logged = []
    sink = logger.add(logged.append, format="{message}")
    engine.run(engine._restart({}, "key"))
    logger.remove(sink)
    assert any(line.startswith("Startup: voice engine ready in") for line in logged)


async def test_dictation_switch_takes_the_dictated_words_and_hides_the_turn():
    typed, passed = [], []
    switch = DictationSwitch(typed.append)

    async def push_frame(frame, direction=None):
        passed.append(frame)

    switch.push_frame = push_frame
    hello = TranscriptionFrame(text=" Hello there. ", user_id="", timestamp="")
    for frame in (ProposedUserStartedSpeakingFrame(), ProposedUserStoppedSpeakingFrame(), hello):
        frame.metadata["dictated"] = True
        await switch.process_frame(frame, FrameDirection.DOWNSTREAM)
    assert typed == ["Hello there."] and passed == []

    hello.metadata["dictated"] = False
    await switch.process_frame(hello, FrameDirection.DOWNSTREAM)
    assert typed == ["Hello there."] and passed == [hello]


def test_dictation_key_types_instead_of_asking(engine):
    pushed = []

    async def push_frame(frame, direction=None):
        pushed.append(frame)

    gate = PushToTalkGate()
    gate.push_frame = push_frame
    engine.gate, engine.dictation = gate, DictationSwitch(engine._on_dictated)
    engine.run(engine._press(dictate=True))
    assert gate.dictated and gate.held
    engine.run(engine._release())
    assert engine.events == [{"type": "status", "value": "listening"},
                             {"type": "status", "value": "idle"}]

    engine._on_dictated("Dear Ana,")
    assert engine.events[-2:] == [{"type": "dictation", "text": "Dear Ana,"},
                                  {"type": "status", "value": "idle"}]
    engine.run(engine._press())
    assert gate.dictated is False
    engine.gate = engine.dictation = None


def test_custom_words_fix_near_misses_but_leave_other_words_alone():
    custom = parse_words("Ana, VS Code, Spotify,\nwork mode, Bucharest, Ana-Maria, Jarvis, ")
    assert custom[:3] == ["Ana", "VS Code", "Spotify"] and len(custom) == 7
    fixes = {
        "open vs code please": "open VS Code please",
        "Call anna maria and ana.": "Call Ana-Maria and Ana.",
        "Start workmode": "Start work mode",
        "What's the weather in Bukarest tomorrow?": "What's the weather in Bucharest tomorrow?",
        "Open spot if I.": "Open Spotify I.",
        "hey jarvis open Spotifi!": "hey Jarvis open Spotify!",
    }
    for heard, fixed in fixes.items():
        assert fix_words(heard, custom) == fixed
    for untouched in ("I need to specify the workload and analyze it", "and a banana",
                      "Set a timer for five minutes", "go to work mode now", ""):
        assert fix_words(untouched, custom) == untouched
    assert fix_words("Open spot if I", []) == "Open spot if I"


def test_spoken_new_line_and_new_paragraph_become_line_breaks():
    assert spoken_commands("Dear Ana, new line, thanks for the report.") == \
        "Dear Ana,\nthanks for the report."
    assert spoken_commands("First point. New paragraph. Second point.") == \
        "First point.\n\nSecond point."
    assert spoken_commands("Done. Newline") == "Done.\n"
    assert spoken_commands("A renewal in eleven days.") == "A renewal in eleven days."


async def test_clean_up_falls_back_to_the_heard_text(monkeypatch):
    from core import llm

    replies = []

    class FakeClaude:
        def __init__(self, **options):
            self.messages = SimpleNamespace(create=self.create)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *error):
            pass

        async def create(self, **request):
            self.request = request
            replies.append(request)
            if "broken" in request["messages"][0]["content"]:
                raise llm.anthropic.APIConnectionError(request=None)
            return SimpleNamespace(stop_reason="end_turn", model="claude-haiku-5-5",
                                   usage=SimpleNamespace(input_tokens=90, output_tokens=12),
                                   content=[SimpleNamespace(type="text", text=FakeClaude.says)])

    monkeypatch.setattr(llm.anthropic, "AsyncAnthropic", FakeClaude)
    FakeClaude.says = "Hi Ana, what time is it?"
    used = []
    assert await clean_up("hi anna what chime is it", "key", ["Ana"],
                          on_usage=lambda *counts: used.append(counts)) == "Hi Ana, what time is it?"
    assert used == [("claude-haiku-5-5", 90, 12, 0, 0)]
    assert "Ana" in replies[0]["system"] and "<dictation>" in replies[0]["messages"][0]["content"]
    FakeClaude.says = "It is three o'clock. " * 20
    assert await clean_up("what time is it", "key", []) == "what time is it"
    assert await clean_up("broken line", "key", []) == "broken line"


def test_dictation_goes_through_the_clean_up_when_it_is_on(engine, monkeypatch):
    import voice.engine as engine_module

    async def tidy(text, api_key, names, on_usage):
        return f"{text.capitalize()}. [{api_key}, {names}]"

    monkeypatch.setattr(engine_module, "clean_up", tidy)
    engine.clean_dictation = True
    engine.started_with = ({"custom_words": "Ana"}, "key")
    engine._on_dictated("hello new line there")
    for _ in range(100):
        if engine.events:
            break
        time.sleep(0.01)
    assert engine.events[0] == {"type": "dictation", "text": "Hello\nthere. [key, ['Ana']]"}


@pytest.mark.parametrize("during, phrase, expected", [
    (True, "Okay, it's not", "Stop."),
    (False, "Okay, it's not", "Okay, it's not"),
    (True, "Okay, it's not ready", "Okay, it's not ready"),
])
async def test_known_stop_mishearing_only_during_speech(engine, during, phrase, expected):
    engine.gate = SimpleNamespace(held=True)
    engine.dictation = DictationSwitch(engine._on_dictated)
    engine.speaking = during
    engine._on_wake()
    frame = TranscriptionFrame(text=phrase, user_id="", timestamp="")
    engine._on_heard(frame)
    engine._on_transcript(frame)
    assert frame.text == expected

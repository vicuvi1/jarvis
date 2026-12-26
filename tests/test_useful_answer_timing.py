"""Speed assignment 01: the time until the useful answer reaches the sound device.

An acknowledgement before a tool ("One moment.") is written to the speakers long before the
answer, so the turn's first write can't stand for the answer. These tests use a fake clock:
every number is exact."""
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    FunctionCallFromLLM,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TTSAudioRawFrame,
)
from pipecat.transports.local.audio import LocalAudioOutputTransport

from core.db import CORE_STEPS, add_answer_output, connect
from core.latency import breakdown, explain_slow, turn_report, why_slow
from core.migrations import migrate
from core.turns import TurnLog, recent_turns, slow_reason
from tests.test_engine import engine  # noqa: F401
from tests.test_latency_report import Saved, add_turn
from voice.echo import EchoCancellingOutput, QuietAudio

# The worked example: all times in ms from the release of the key.
ENDPOINT, STT, REQUEST, FILLER_WRITE = 260, 170, 240, 400
TOOL, TOOL_DONE, TEXT, SYNTHESIS, ANSWER, USEFUL_WRITE = 450, 750, 900, 1050, 1420, 1470

START = 1000.0  # the fake clock's time at the release, in seconds


class Clock:
    def __init__(self):
        self.ms = 0

    def __call__(self):
        return START + self.ms / 1000


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(time, "perf_counter", fake)
    return fake


@pytest.fixture
def speakers(monkeypatch):
    """The real output's write, with a sound device that takes everything."""
    async def write(self, frame):
        return True

    monkeypatch.setattr(LocalAudioOutputTransport, "write_audio_frame", write)
    out = object.__new__(EchoCancellingOutput)
    out.echo = SimpleNamespace(played=lambda *args: None)
    out.last_write = out.on_first_write = out.on_gap = out.on_answer_write = None
    return out


def audio(context_id=None) -> TTSAudioRawFrame:
    return TTSAudioRawFrame(bytes(960), 24000, 1, context_id=context_id)


def piece_of(frame):
    """What Pipecat's output makes of a frame: a new frame of the same class, nothing else."""
    return type(frame)(bytes(960), sample_rate=24000, num_channels=1)


def begin(engine, speakers, **values):  # noqa: F811
    engine.turns = Saved()
    engine.output = speakers
    engine.cpu_started = time.process_time()
    engine.turn = engine._new_turn(released=START, **values)
    return engine.turn


async def tool_turn(engine, speakers, clock):  # noqa: F811
    """A model turn with an acknowledgement, a 300 ms tool and then the answer."""
    turn = begin(engine, speakers, stt=STT, endpoint=ENDPOINT)
    clock.ms = REQUEST
    engine._mark("request")
    clock.ms = 300
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("One moment."))
    engine._on_synthesis("ctx-1")
    clock.ms = 380
    said_first = audio("ctx-1")
    engine._on_audio(said_first)
    clock.ms = FILLER_WRITE
    await speakers.write_audio_frame(piece_of(said_first))
    clock.ms = TOOL
    engine._on_llm(FunctionCallsStartedFrame([FunctionCallFromLLM("timers__list", "c1", {}, None)]))
    clock.ms = TOOL_DONE
    engine._on_tool(FunctionCallResultFrame("timers__list", "c1", {}, "9 minutes"))
    clock.ms = TEXT
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Nine minutes are left."))
    clock.ms = SYNTHESIS
    engine._on_synthesis("ctx-2")
    clock.ms = ANSWER
    answer = audio("ctx-2")
    engine._on_audio(answer)
    return turn, said_first, answer


def saved_row(engine, **more):  # noqa: F811
    values = engine.turns.values
    return {"how": "key", "answered_by": "Claude", "endpoint_ms": ENDPOINT, "stt_ms": STT,
            **{key: value for key, value in values.items() if key.endswith("_ms") or key == "route"},
            **more}


async def test_the_worked_example_counts_the_answer_not_the_acknowledgement(engine, speakers, clock):  # noqa: F811
    turn, said_first, answer = await tool_turn(engine, speakers, clock)
    assert turn["output"] == FILLER_WRITE and turn["filler"] == 380 and "answer_output" not in turn
    clock.ms = 1430
    await speakers.write_audio_frame(piece_of(said_first))  # the rest of "One moment."
    assert "answer_output" not in turn
    clock.ms = USEFUL_WRITE
    await speakers.write_audio_frame(piece_of(answer))
    clock.ms = 1600
    await speakers.write_audio_frame(piece_of(answer))
    assert turn["answer_output"] == USEFUL_WRITE
    info = breakdown(saved_row(engine))
    assert (info["total"], info["end"], info["basis"]) == (1730, "output", "the end of your speech")
    parts = {part["label"]: part["ms"] for part in info["parts"]}
    assert parts["using tools"] == 300 and parts["waiting for the model's text"] == 360
    assert parts["waiting for a whole phrase"] == 150 and parts["making the voice"] == 370
    assert parts["sending it to the speakers"] == 50
    assert sum(parts.values()) == 1730 and all(p["state"] == "measured" for p in info["parts"])


async def test_without_a_tool_the_same_times_give_the_same_total(engine, speakers, clock):  # noqa: F811
    turn = begin(engine, speakers, stt=STT, endpoint=ENDPOINT)
    clock.ms = REQUEST
    engine._mark("request")
    clock.ms = TEXT
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Nine minutes are left."))
    clock.ms = SYNTHESIS
    engine._on_synthesis("ctx-1")
    clock.ms = ANSWER
    answer = audio("ctx-1")
    engine._on_audio(answer)
    clock.ms = USEFUL_WRITE
    await speakers.write_audio_frame(piece_of(answer))
    assert turn["output"] == turn["answer_output"] == USEFUL_WRITE
    assert breakdown(saved_row(engine))["total"] == 1730


async def test_a_cut_turn_an_older_answer_and_a_phone_answer_never_count(engine, speakers, clock):  # noqa: F811
    turn, _, answer = await tool_turn(engine, speakers, clock)
    engine._begin_input(False)
    clock.ms = USEFUL_WRITE
    await speakers.write_audio_frame(piece_of(answer))
    assert "answer_output" not in turn and speakers.on_answer_write is None

    older, _, old_answer = await tool_turn(engine, speakers, clock)
    newer = begin(engine, speakers, stt=STT)
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Hello."))
    engine._on_synthesis("ctx-9")
    engine._on_audio(audio("ctx-9"))
    await speakers.write_audio_frame(piece_of(old_answer))
    assert "answer_output" not in older and "answer_output" not in newer

    quiet = begin(engine, speakers, stt=STT)
    engine.quiet_contexts.add("ctx-q")
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Hello."))
    engine._on_synthesis("ctx-q")
    for_the_phone = audio("ctx-q")
    engine._on_audio(for_the_phone)
    assert type(for_the_phone) is QuietAudio
    await speakers.write_audio_frame(piece_of(for_the_phone))
    assert "answer_output" not in quiet


async def test_sound_without_a_context_leaves_the_time_unknown(engine, speakers, clock):  # noqa: F811
    turn = begin(engine, speakers, stt=STT)
    engine._on_llm(LLMFullResponseStartFrame())
    engine._on_llm(LLMTextFrame("Hello."))
    engine._on_synthesis("")
    replayed = audio()
    engine._on_audio(replayed)
    clock.ms = 500
    await speakers.write_audio_frame(piece_of(replayed))
    assert turn["output"] == 500 and "answer_output" not in turn


async def test_the_time_is_saved_with_the_turn_and_explained(engine, speakers, clock, tmp_path):  # noqa: F811
    db = connect(tmp_path / "jarvis.db")
    await tool_turn(engine, speakers, clock)
    markers = dict(engine.turns.values)
    log = TurnLog(db, lambda: False, tmp_path)
    log.begin("key")
    log.set(answered_by="Claude", stt_ms=STT, endpoint_ms=ENDPOINT, text="made up", **markers)
    log.set(answer_output_ms=USEFUL_WRITE)
    saved = recent_turns(db, 1)[0]
    assert saved["answer_output_ms"] == USEFUL_WRITE
    assert slow_reason(saved).startswith(
        "1.7 s from the end of your speech until the answer's first sound was sent to the speakers")
    db.close()


def test_older_rows_stay_readable_and_say_what_they_measured(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_answer_output(db)
    migrate(db, "core", CORE_STEPS)
    with_filler = {"how": "key", "answered_by": "Claude", "route": "model+tools", "stt_ms": 170,
                   "request_ms": 240, "tool_ms": 450, "tool_done_ms": 750, "answer_text_ms": 900,
                   "answer_synthesis_ms": 1050, "filler_ms": 380, "audio_ms": 380,
                   "output_ms": 400, "answer_ms": 1420}
    info = breakdown(with_filler)
    assert (info["total"], info["end"]) == (1420, "answer")
    add_turn(db, **{key: value for key, value in with_filler.items() if key not in ("how", "answered_by")},
             how="key", answered_by="Claude")
    rows = {row["name"]: row for row in turn_report(db)}
    assert rows["Useful answer sent to the speakers"]["count"] == 0
    assert rows["Useful answer sent to the speakers"]["missing"] == 1
    assert rows["Claude reply, first sound of the useful answer"]["p50"] == 1420
    db.execute("ALTER TABLE turns DROP COLUMN answer_output_ms")
    assert {row["name"]: row for row in turn_report(db)}["Claude reply, first sound"]["p50"] == 400
    assert why_slow(db)[0]["n"] == 1
    db.close()


def test_a_real_zero_is_not_replaced_by_a_later_time(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    add_turn(db, "key", "instant: clock", stt_ms=0, audio_ms=40, output_ms=0, answer_ms=40)
    add_turn(db, "typed", "Claude", audio_ms=30, output_ms=0)
    rows = {row["name"]: row for row in turn_report(db)}
    assert rows["Instant reply, first sound"]["p50"] == 0
    assert rows["Typed question, first sound"]["p50"] == 0
    db.close()


def test_why_slow_names_the_largest_measured_part_and_never_an_unknown_one(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    for extra in (0, 100, 200):
        add_turn(db, "key", "Claude", route="model", build="b1", tts_engine="EdgeVoice",
                 cache_hit=0, stt_ms=170, request_ms=240, answer_text_ms=900 + extra,
                 answer_synthesis_ms=1050 + extra, answer_ms=1420 + extra,
                 audio_ms=1420 + extra, output_ms=1470 + extra, answer_output_ms=1470 + extra)
    add_turn(db, "key", "Claude", route="model", stt_ms=170, audio_ms=5000, output_ms=5050)
    add_turn(db, "key", "Claude", route="model", stt_ms=170, interrupt_ms=90)
    add_turn(db, "key", "Claude", route="model", stt_ms=170, error="offline")
    add_turn(db, "key", "instant: timers", route="instant", tts_engine="KokoroTTSService",
             cache_hit=1, stt_ms=150, router_ms=160, answer_synthesis_ms=165, answer_ms=300,
             audio_ms=300, output_ms=330)
    model, instant = why_slow(db)
    assert (model["route"], model["n"], model["cancelled"], model["failed"]) == ("model", 4, 1, 1)
    assert model["largest"] == {"label": "waiting for the model's text", "ms": 760, "n": 3}
    assert model["median"] == 1620 and model["voices"] == ["online", "unknown"]
    assert model["bases"] == ["releasing the key"] and model["to_speakers"] == 4
    assert (instant["median"], instant["largest"]["label"]) == (330, "recognising your words")
    assert (instant["voices"], instant["cache_hits"]) == (["on this PC"], 1)
    db.close()


def test_the_sentences_never_blame_time_that_was_not_measured():
    measured = {"route": "model+tools", "n": 3, "target": None, "median": 1730,
                "largest": {"label": "making the voice", "ms": 370, "n": 3}, "parts": [],
                "unknown_ms": 900, "to_speakers": 2, "cancelled": 1, "failed": 0, "not_timed": 0,
                "builds": ["b1"], "bases": ["the end of your speech"], "voices": ["online"],
                "cache_hits": 0, "fallbacks": 1}
    line = explain_slow([measured])[0]
    assert line.startswith("AI replies with a tool: 3 timed, median 1.7 s. Most of the measured "
                           "time went to making the voice: 0.4 s (3 answers). 0.9 s could not be "
                           "told apart. 1 end when the sound was ready")
    assert "Not counted: 1 cut off." in line and "a first look" in line
    unknown = explain_slow([{**measured, "largest": None}])[0]
    assert "Where the time went was not measured." in unknown
    assert explain_slow([]) == ["No timed answers yet. Ask a few questions by voice, then try again."]


def test_one_click_in_the_speed_view_shows_the_sentences():
    from playwright import sync_api

    from tests.desktop_page import chromium, open_page
    with sync_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        page, errors = open_page(browser, reduced=True)
        page.evaluate("window.whySlowLines = ['AI replies: 3 timed.', 'Instant replies: 9 timed.']")
        page.evaluate("document.getElementById('why-slow').click()")
        page.wait_for_function("document.querySelectorAll('#why-slow-answer p').length === 2")
        assert page.inner_text("#why-slow-answer p:first-child") == "AI replies: 3 timed."
        assert errors == []
        browser.close()


async def test_the_same_timer_question_as_an_instant_reply(engine, speakers, clock):  # noqa: F811
    """The matched "after" case: same end of speech, recognition, voice and queue times as the
    worked example, without the 660 ms model span and the 150 ms wait for a phrase."""
    turn = begin(engine, speakers, stt=STT, endpoint=ENDPOINT)
    clock.ms = STT + 1
    engine._on_reply("The timer for 10 minutes has 9 minutes left.")
    engine._on_synthesis("ctx-1")
    clock.ms = STT + 1 + (ANSWER - SYNTHESIS)
    answer = audio("ctx-1")
    engine._on_audio(answer)
    clock.ms += USEFUL_WRITE - ANSWER
    await speakers.write_audio_frame(piece_of(answer))
    assert turn["route"] == "instant" and "request" not in turn
    info = breakdown(saved_row(engine, answered_by="instant: timers"))
    assert (info["total"], info["end"]) == (851, "output")

"""Bugs found in Jarvis's own history of 23-28 December 2026: one test for each. All words, names and
numbers here are made up."""
import asyncio
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    LLMFullResponseStartFrame,
    LLMRunFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
)
from pipecat.processors.frame_processor import FrameDirection

from brain.calls import PlanError, check_number
from brain.confirm import ConfirmGate
from brain.prompts import with_time_note
from brain.router import without_small_words
from core import knowledge
from core.problems import keep_the_end
from plugins.files.plugin import file_text
from plugins.system.plugin import windows_of
from tests.test_brain import manager, router_processor  # noqa: F401
from tests.test_edge_tts import Voice, audio
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis  # noqa: F401
from tests.test_follow_up import FakeGate
from tests.test_natural_talk import heard
from voice.edge import first_clause
from voice.engine import NOT_HEARD, SHORT_PRESS, is_self_echo

# Calls

@pytest.mark.parametrize("said, region, number", [
    ("069 123 456", "MD", "+37369123456"), ("69123456", "MD", "+37369123456"), ("37369123456", "MD", "+37369123456"),
    ("+373 69 123 456", "RO", "+37369123456"), ("0721 123 456", "RO", "+40721123456"),
    ("(212) 555-0147", "US", "+12125550147"), ("02 1234 5678", "IT", "+390212345678")])
def test_a_number_said_the_way_people_say_it_at_home(said, region, number):
    assert check_number(said, region) == number


@pytest.mark.parametrize("said, region, why", [
    ("112", "MD", "emergency"), ("0900 12345", "MD", "premium"), ("+373 900 12345", "MD", "premium"),
    ("069 123 456", "", "country code"), ("069 123 456", "ZZ", "country code")])
def test_a_home_number_keeps_the_old_refusals(said, region, why):
    with pytest.raises(PlanError, match=why):
        check_number(said, region)


# Understanding

def test_words_after_jarvis_asked_are_an_answer_and_not_its_echo():
    assert not is_self_echo("try again", "Nothing plays yet. Want me to try again?", 0.4)
    assert not is_self_echo("the blue one", "Shall I take the red one or the blue one?", 0.4)
    assert not is_self_echo("you can open the", "I can open the window for you.", 5)
    assert is_self_echo("umbrella with you today", "Rain is coming. Take an umbrella with you today.", 0.4)


def test_the_time_note_says_how_far_from_utc():
    now = datetime(2026, 12, 28, 14, 5, tzinfo=timezone(timedelta(hours=2)))
    assert with_time_note("What time is it in Japan?", now).endswith("[Now: Monday 28 December 2026, 14:05 (UTC+02:00)]")


def test_small_words_around_a_question():
    assert without_small_words("Okay, great, so what time is it in Japan right now?") == "what time is it in Japan"


@pytest.mark.parametrize("said, found", [
    ("reportpdf", [1]), ("report pdf file", [1]), ("report dot pdf", [1]), ("Report.pdf", [1]), ("invoice pdf", [])])
def test_a_document_is_closed_by_the_name_that_was_said(said, found):
    windows = [(1, "Report.pdf - Adobe Acrobat Reader (64-bit)", "acrobat"), (2, "Untitled - Notepad", "notepad")]
    assert windows_of(said, windows) == found


# The talk key and "okay" while Claude thinks

def test_okay_while_claude_thinks_keeps_the_question(engine):  # noqa: F811
    pushed = []

    async def push_frame(frame):
        pushed.append(frame)

    engine.gate, engine.dictation = FakeGate(), SimpleNamespace()
    engine.brain = SimpleNamespace(router=SimpleNamespace(push_frame=push_frame), llm=None)
    engine._on_llm(LLMFullResponseStartFrame())

    async def says_okay():
        engine._on_wake()
        return heard(engine, "Okay.")

    assert engine.run(says_okay()) is False
    engine.run(asyncio.sleep(0.01))
    assert [type(frame) for frame in pushed] == [LLMRunFrame]


@pytest.mark.parametrize("peak, secs, opened_by, reason, message", [
    (-90.0, 3.0, "key", "silent_microphone", None), (-20.0, 0.4, "key", None, SHORT_PRESS),
    (-20.0, 3.0, "key", None, NOT_HEARD), (-20.0, 0.4, "voice", None, NOT_HEARD), (None, 0.0, "key", None, NOT_HEARD)])
def test_a_turn_without_words_says_why(engine, peak, secs, opened_by, reason, message):  # noqa: F811
    engine.pair = "Microphone (HD Webcam) / Speakers"
    engine.gate = SimpleNamespace(raw_peak=peak, secs=secs)
    engine.turn_opened_by = opened_by
    engine._say_not_heard()
    event = engine.events[-1]
    assert event.get("reason") == reason
    assert "HD Webcam" in event["message"] if reason else event["message"] == message


def test_a_timer_after_stop_is_not_timed_as_its_answer(engine):  # noqa: F811
    saved = {}
    engine.turns = SimpleNamespace(set=lambda **values: saved.update(values), current_id=lambda: 1)
    engine.gate = FakeGate()
    engine.turn = engine._new_turn(released=time.perf_counter() - 400, typed=True)
    engine._after_stop()
    engine._on_audio(TTSAudioRawFrame(audio=b"\0\0", sample_rate=24000, num_channels=1, context_id="timer"))
    assert "audio_ms" not in saved and "output_ms" not in saved


# The voice

async def test_a_voice_that_stays_silent_rests_and_comes_back():
    voice = Voice()
    voice.edge.fail = "at once"
    for number in range(4):
        assert audio(await voice.say(f"Sentence {number} is new.", f"reply-{number}")) == b"ko"
    assert voice.edge.calls == 2, "after two misses in a row nobody waits for it"
    voice.edge.fail, voice.edge.rests_until = None, 0.0
    assert audio(await voice.say("It works again now.", "reply-9")) == b"edge"
    assert voice.edge.misses == 0


def test_the_local_voice_gets_a_long_phrase_in_two():
    long = "It rains until four in the afternoon, so take the big umbrella and the warm coat with you."
    assert first_clause(long) == ["It rains until four in the afternoon,",
                                  "so take the big umbrella and the warm coat with you."]
    assert first_clause("Take an umbrella, it rains.") == ["Take an umbrella, it rains."]


# Background work that made answers late

@pytest.fixture
def stores(tmp_path):
    files = sqlite3.connect(tmp_path / "files.db")
    files.executescript("CREATE TABLE indexed (path TEXT PRIMARY KEY, changed REAL);"
                        "CREATE VIRTUAL TABLE texts USING fts5(path UNINDEXED, body);")
    for name, body in (("boat.txt", "The harbour contract ends in March"), ("cake.txt", "Lemon cake recipe")):
        files.execute("INSERT INTO indexed VALUES (?, 1.0)", (name,))
        files.execute("INSERT INTO texts VALUES (?, ?)", (name, body))
    files.commit()
    index = knowledge.init_db(sqlite3.connect(tmp_path / "knowledge.db"))
    return SimpleNamespace(folder=tmp_path, files=files, index=index)


def test_only_changed_files_are_read_again(stores):
    docs, same = knowledge._read_files_index(stores.folder, "pc", stores.index)
    assert len(docs) == 2 and not same
    knowledge.upsert_documents(stores.index, docs, replace_sources={"file"})
    docs, same = knowledge._read_files_index(stores.folder, "pc", stores.index)
    assert docs == [] and len(same) == 2
    stores.files.execute("UPDATE indexed SET changed = 2.0 WHERE path = 'cake.txt'")
    stores.files.commit()
    docs, same = knowledge._read_files_index(stores.folder, "pc", stores.index)
    assert [doc.uri for doc in docs] == ["cake.txt"] and len(same) == 1


def test_recall_finds_what_the_sentence_is_about_and_nothing_for_small_talk(stores):
    docs, _ = knowledge._read_files_index(stores.folder, "pc", stores.index)
    knowledge.upsert_documents(stores.index, docs, replace_sources={"file"})
    assert "March" in knowledge.relevant_context(stores.index, "When does the harbour contract end?")
    for small in ("How are you today?", "Can you open the last file again?", "What about the lemon harbour?"):
        assert not knowledge.relevant_context(stores.index, small)


async def test_the_answer_never_waits_long_for_background(manager, monkeypatch):  # noqa: F811
    from brain import pipeline
    monkeypatch.setattr(pipeline, "RECALL_SECS", 0.05)
    stuck = threading.Event()

    def slow_recall(question):
        stuck.wait(5)
        return "[Background]"

    manager.plugins["knowledge"] = SimpleNamespace(plugin=SimpleNamespace(recall=slow_recall), status="loaded",
                                                   intents=[], tools=[])
    processor = router_processor(manager, ConfirmGate(), [])
    started = time.monotonic()
    await processor.process_frame(TranscriptionFrame("when does the harbour contract end", "", ""),
                                  FrameDirection.DOWNSTREAM)
    took = time.monotonic() - started
    stuck.set()
    del manager.plugins["knowledge"]
    asked = processor.pushed[-1].text
    assert asked.startswith("when does the harbour contract end\n[Now: ") and "Background" not in asked
    assert took < 2


# Windows' media controls, files that aren't text, and the crash log

async def test_media_calls_have_a_thread_of_their_own():
    from plugins.media.plugin import on_media_thread, run_media_loop

    class Player:
        @on_media_thread
        async def where(self):
            return threading.current_thread().name, await self.inner()

        @on_media_thread
        async def inner(self):
            return threading.current_thread().name

        @on_media_thread
        async def fails(self):
            raise TimeoutError("Windows' media controls didn't answer")

    player = Player()
    player.media_loop = asyncio.new_event_loop()
    threading.Thread(target=run_media_loop, args=(player.media_loop,), daemon=True, name="media").start()
    assert await player.where() == ("media", "media")
    with pytest.raises(TimeoutError):
        await player.fails()
    player.media_loop.call_soon_threadsafe(player.media_loop.stop)


def test_a_texture_called_tex_is_not_text(tmp_path):
    (tmp_path / "paper.tex").write_text("\\section{Boats}", encoding="utf-8")
    (tmp_path / "wood.tex").write_bytes(b"TEXV0005\0\0\1\2" * 50)
    (tmp_path / "notepad.txt").write_text("Bună ziua", encoding="utf-16")
    assert file_text(tmp_path / "paper.tex") == "\\section{Boats}"
    assert file_text(tmp_path / "wood.tex") is None
    assert file_text(tmp_path / "notepad.txt") == "Bună ziua"


def test_the_crash_log_keeps_only_its_end(tmp_path):
    log = tmp_path / "crash.log"
    log.write_text("".join(f"line {number}\n" for number in range(1000)), encoding="utf-8")
    keep_the_end(log, most=20_000)
    assert log.read_text(encoding="utf-8").startswith("line 0\n"), "a small file stays whole"
    keep_the_end(log, most=1000)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert lines[-1] == "line 999" and lines[0].startswith("line ") and 40 < len(lines) < 60
    keep_the_end(tmp_path / "missing.log")


# Sentences Jarvis had no answer for

@pytest.mark.parametrize("said, plugin, risk", [
    ("go to sleep", "morning", "confirm"), ("Put the computer to sleep.", "morning", "confirm"),
    ("good night", "morning", "safe"), ("call me on my phone", "companion", "safe"), ("no call me", "companion", "safe"),
    ("update yourself", "updates", "confirm")])
async def test_sentences_that_are_instant_now(jarvis, said, plugin, risk):  # noqa: F811
    info, intent, _ = jarvis.manager.match(said)
    assert (info.name, intent.risk) == (plugin, risk)


@pytest.mark.parametrize("said", ["call me boss", "call me when you're done", "call mother", "I want to sleep better"])
async def test_sentences_that_still_go_to_claude(jarvis, said):  # noqa: F811
    found = jarvis.manager.match(said)
    assert not found or found[0].name not in ("companion", "morning")


async def test_claude_can_start_the_update_but_only_with_a_yes(jarvis):  # noqa: F811
    from plugins.tasks.plugin import NOT_FOR_WORKER
    assert jarvis.manager.tools()["updates__install"][1].risk == "confirm"
    assert "updates__install".startswith(NOT_FOR_WORKER), "a background job never updates Jarvis"


async def test_call_me_says_what_does_work(jarvis):  # noqa: F811
    info, intent, match = jarvis.manager.match("call me")
    assert "pair my phone" in await jarvis.manager.run_intent(info, intent, match)

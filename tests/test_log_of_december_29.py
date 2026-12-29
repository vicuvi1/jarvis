"""What still went wrong when the talk log of 23 to 29 December was played through 0.19.0 (0.19.1)."""
import ctypes
import sys

import pytest
from loguru import logger

from brain.confirm import is_stop, stops_listening
from plugins.system.plugin import windows_of
from tests.test_brain import manager  # noqa: F401
from tests.test_engine import engine  # noqa: F401
from tests.test_first_plugins import jarvis, say  # noqa: F401
from tests.test_problems import db, problem_log, saved  # noqa: F401
from tests.test_stop_reliability import room, settle  # noqa: F401

WINDOWS = [(1, "Report.pdf - Adobe Acrobat Reader (64-bit)", "acrobat"), (2, "Jarvis", "jarvis"),
           (3, "Notes - Notepad", "notepad")]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own window functions")
def test_the_mini_window_can_still_be_dragged_after_it_was_shown():
    """pywebview moves a dragged window with None for the size, through the ctypes.windll everybody shares."""
    from ui import mini

    mini.windows()
    no_window, only_move = 0, 0x15
    assert ctypes.windll.user32.SetWindowPos(no_window, None, 10, 20, None, None, only_move) == 0


@pytest.mark.parametrize("text", [
    "Can you hear me, my friend?", "So, can you hear me well?", "Okay, wait, wait, can you hear me now?",
    "Can you hear me? Can you hear me?", "Jervis, can you hear me?", "Hello, are you there?"])
async def test_can_you_hear_me_is_answered_at_once_however_it_is_asked(jarvis, text):  # noqa: F811
    assert await say(jarvis, text) == "Yes, I can hear you."


@pytest.mark.parametrize("text", ["Can you hear me typing?", "Can you hear me out on this idea?",
                                  "Can you hear me and Ana?", "So, can you hear the music?"])
async def test_a_longer_question_is_still_for_claude(jarvis, text):  # noqa: F811
    assert await say(jarvis, text) is None


@pytest.mark.parametrize("text, listens", [
    ("Stop listening.", False), ("Okay, stop listening now.", False), ("Don't listen to me anymore.", False),
    ("Stop.", True), ("Okay, stop.", True)])
async def test_stop_listening_closes_the_microphone_and_a_plain_stop_does_not(room, text, listens):  # noqa: F811
    room.answering()
    room.open_by_voice()
    await room.words(text)
    assert room.engine.gate.open is listens
    assert room.model_calls == 0 and room.spoken == []


@pytest.mark.parametrize("text, goes_on", [("Stop listening.", False), ("Stop.", True)])
async def test_stop_listening_ends_an_open_conversation(room, text, goes_on):  # noqa: F811
    told = []

    async def changed(on):
        told.append(on)

    room.engine.manager.bus.subscribe("conversation", changed)
    room.engine.conversation = True
    room.answering()
    room.open_by_voice()
    await room.words(text)
    await settle()
    assert told == ([] if goes_on else [False])


@pytest.mark.parametrize("text", ["Stop listening to the radio", "Don't listen to him", "Stop the music"])
def test_other_sentences_with_listen_are_no_stop(text):
    assert not is_stop(text) and not stops_listening(text)


@pytest.mark.parametrize("name, found", [("the PDF file", [1]), ("the PDF", [1]), ("report file", [1]),
                                         ("the notepad window", [3]), ("the word file", []), ("the file", [])])
def test_the_pdf_file_is_the_open_pdf(name, found):
    assert windows_of(name, WINDOWS) == found


def test_open_a_pdf_and_write_in_it_means_a_new_one(jarvis):  # noqa: F811
    tool = next(tool for tool in jarvis.manager.plugins["documents"].tools if tool.name.endswith("make_pdf"))
    assert "open a PDF and write" in tool.description and "don't ask which" in tool.description


def test_what_a_library_says_about_a_font_is_no_problem_of_jarvis(problem_log):  # noqa: F811
    def from_library(name, function, text):
        logger.patch(lambda record: record.update(name=name, function=function)).warning(text)

    from_library("phonemizer", "_resume", "words count mismatch on 100.0% of the lines (1/1)")
    from_library("fontTools.subset", "_subset_glyphs", "MERG NOT subset; don't know how to subset; dropped")
    from_library("fontTools.subset", "_subset_glyphs", "The font file is broken")
    assert [one["what"] for one in saved(problem_log)] == ["The font file is broken"]

"""Jarvis remembers what it just said (2027-01-01, found by holding long conversations with the real engine): an
answer the user cuts off with a typed question, the part of it that was only shown, and the end of an answer
with a table, after which Jarvis stayed on "Working" and held up everything that waits for a quiet moment."""
import asyncio
import time
from types import SimpleNamespace

import pytest
from pipecat.frames.frames import (
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
)

from brain.confirm import ConfirmGate
from brain.pipeline import IDLE_RESET_SECS, NOT_HEARD_NOTE, RouterProcessor
from core.conversations import Conversations
from core.db import connect
from tests.desktop_page import chromium, open_page, send
from tests.test_follow_up import engine  # noqa: F401
from tests.test_whole_engine import whole_engine  # noqa: F401
from voice.errors import VOICE_SILENT

sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright

STORY = "Once upon a time there was an otter. It met a fox. They went to the river."


def wait_for(ready, secs=10) -> bool:
    until = time.monotonic() + secs
    while not ready() and time.monotonic() < until:
        time.sleep(0.02)
    return bool(ready())


@pytest.fixture
def claude(whole_engine, monkeypatch):  # noqa: F811
    """The engine's Claude: answers[n] is its answer to the n-th question, and it goes on writing until it is cut off
    unless the answer ends with a full stop. asked: the conversation each question came with."""
    llm, asked, answers = whole_engine.engine.brain.llm, [], []

    async def process(context):
        asked.append([(message["role"], message["content"]) for message in context.get_messages()])
        await llm.push_frame(LLMFullResponseStartFrame())
        for word in answers[len(asked) - 1].split(" "):
            await llm.push_frame(LLMTextFrame(word + " "))
        if not answers[len(asked) - 1].rstrip().endswith((".", "|")):
            await asyncio.sleep(30)
        await llm.push_frame(LLMFullResponseEndFrame())

    monkeypatch.setattr(llm, "_process_context", process)
    whole_engine.asked, whole_engine.answers = asked, answers
    return whole_engine


def ask(rig, text: str):
    before = len(rig.asked)
    rig.engine.send_text(text)
    assert wait_for(lambda: len(rig.asked) > before), text


def test_a_typed_question_finds_the_answer_it_interrupts(claude):
    """Before: the question overtook what had been said, so Claude didn't know what "that" was."""
    claude.answers += ["Once upon a time there was an otter and", "By the river."]
    ask(claude, "Tell me a story.")
    assert wait_for(lambda: claude.engine.reply_text.split()[-1:] == ["and"])
    ask(claude, "Where was that?")
    said = claude.asked[-1]
    assert said[1][0] == "assistant" and said[1][1].startswith("Once upon a time")
    assert said[-1][0] == "user" and said[-1][1].startswith("Where was that?")


def test_what_was_shown_but_not_said_is_remembered_too(claude):
    claude.answers += [STORY, "To the river."]
    ask(claude, "Tell me a story.")
    assert wait_for(lambda: claude.engine.reply_text.strip() == STORY)
    claude.engine.speaking, claude.engine.words_spoken, claude.engine.played_by = True, 8, "model"
    ask(claude, "Where did they go?")
    shown = " ".join(text for role, text in claude.asked[-1] if role == "assistant")
    assert "It met a fox. They went to the river." in shown
    assert NOT_HEARD_NOTE.format(words="It met a fox. They went to the") in claude.asked[-1][-1][1]
    ask_again = claude.engine.brain.router
    assert ask_again.left_unsaid == "" and claude.engine.left_unsaid == "", "told once"


def test_an_answer_that_was_heard_whole_brings_no_note(claude):
    claude.answers += ["It is red.", "Yes."]
    ask(claude, "What colour is it?")
    assert wait_for(lambda: not claude.engine.claude_busy and claude.engine.reply_text.strip())
    claude.engine.words_spoken = 3
    ask(claude, "Really?")
    assert "cut off" not in claude.asked[-1][-1][1]


@pytest.mark.parametrize("answer", ["---\n| a | b |\n|---|---|\n| 1 | 2 |", "👍 .", "---\nJust a line to read."])
def test_an_answer_with_nothing_to_say_ends_the_work(claude, answer):
    """Before: the window stayed on "Working", and tasks, news and phone questions waited for a quiet moment."""
    claude.answers += [answer]
    ask(claude, "Show me a table.")
    assert wait_for(lambda: claude.engine.status == "idle"), claude.engine.status


def test_the_last_piece_of_a_table_can_come_after_the_end(engine):  # noqa: F811
    engine.brain = SimpleNamespace(router=SimpleNamespace(written=""))
    engine.claude_busy = False
    engine._on_written("| 1 | 2 |")
    assert not engine.writing and engine.brain.router.written == "| 1 | 2 |"
    engine.claude_busy = True
    engine._on_written("| 3 | 4 |")
    assert engine.writing


def test_go_on_after_a_cut_says_the_rest_once(claude):
    claude.answers += [STORY, "Gone."]
    ask(claude, "Tell me a story.")
    assert wait_for(lambda: claude.engine.reply_text.strip() == STORY)
    engine = claude.engine  # noqa: F811
    engine.claude_busy, engine.speaking, engine.words_spoken = False, True, 8
    engine.rest = engine._unspoken()
    engine.send_text("Go on.")
    assert wait_for(lambda: claude.speaker.said), "the rest is spoken"
    assert claude.speaker.said == ["It met a fox. They went to the river."]
    engine.speaking = False
    ask(claude, "And then?")
    everything = " ".join(text for _, text in claude.asked[-1])
    assert everything.count("It met a fox.") <= 2 and "Go on." not in everything


def talk(db, conversation: int, ago: float, *messages):
    for number, (role, text) in enumerate(messages):
        db.execute("INSERT INTO history (ts, role, text, conversation, channel) VALUES (?, ?, ?, ?, '')",
                   (time.time() - ago + number, role, text, conversation))


@pytest.fixture
def conversations(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    for _ in range(3):
        db.execute("INSERT INTO conversations (title) VALUES (NULL)")
    return Conversations(db)


def test_after_a_pause_claude_still_has_the_conversation_before(conversations):
    table = "Two trains.\n---\n" + "\n".join(f"| train {n} | {n}:15 | {n} euro |" for n in range(30))
    talk(conversations.db, 1, 9 * 3600, ("user", "What's a fox?"), ("assistant", "An animal."))
    talk(conversations.db, 2, 2 * 3600, ("user", "Trains to Cluj?"), ("assistant", table))
    talk(conversations.db, 3, 0, ("user", "And the second one?"))
    note = conversations.before_note(besides=3)
    assert "ended 2 hours ago" in note and "| train 29 | 29:15 | 29 euro |" in note, "the whole table"
    assert "fox" not in note and "And the second one?" not in note
    assert "And the second one?" in conversations.before_note(), "Jarvis was closed in the middle of it"


def test_a_conversation_of_yesterday_or_a_deleted_one_stays_away(conversations):
    assert conversations.before_note() == ""
    talk(conversations.db, 1, 20 * 3600, ("user", "Trains to Cluj?"), ("assistant", "At nine."))
    assert conversations.before_note() == ""


async def test_the_pause_empties_the_context_and_brings_the_note():
    async def no_answer(text):
        return None

    router = RouterProcessor(SimpleNamespace(answer=no_answer), ConfirmGate(None), lambda text: None)
    added = []

    async def add(text, reply=None):
        added.append(text)

    router.add_to_context, router.last_talk = add, lambda: "the talk before"
    await router.handle("hello there")
    assert added == [], "the conversation goes on"
    router.last_turn -= IDLE_RESET_SECS + 1
    await router.handle("where were we?")
    assert added == ["the talk before"]
    router.recalled, router.reset_requested = "the one the user opened", True
    await router.handle("and now?")
    assert added[1:] == ["the one the user opened"]
    router.private, router.reset_requested = True, True
    await router.handle("something private")
    assert len(added) == 2, "a private chat gets nothing from before"


def test_an_answer_no_voice_could_say_is_kept_and_the_work_ends(claude, monkeypatch):
    """Before: Jarvis stayed on "Working", and Claude didn't know its own answer with the next question."""
    voice = claude.speaker
    pass_on = voice.process_frame

    async def no_voice(frame, direction):
        if isinstance(frame, LLMFullResponseEndFrame):
            await voice.push_error("TTS context 1 completed with no audio")
        await pass_on(frame, direction)

    monkeypatch.setattr(voice, "process_frame", no_voice)
    claude.answers += ["The train leaves at nine.", "Yes, at nine."]
    ask(claude, "When does the train leave?")
    assert wait_for(lambda: claude.engine.status == "idle" and not claude.engine.claude_busy), claude.engine.status
    assert VOICE_SILENT in [event.get("message") for event in claude.events if event["type"] == "error"]
    ask(claude, "Are you sure?")
    said = claude.asked[-1]
    assert ("assistant", "The train leaves at nine.") in said and "cut off" not in said[-1][1]


def test_a_phone_answer_was_read_not_cut_off(engine):  # noqa: F811
    engine.reply_text, engine.words_spoken, engine.played_by, engine.status = STORY, 0, "model", "thinking"
    engine.turn = engine._new_turn(read=True)
    engine._note_unsaid()
    assert engine.left_unsaid == STORY and not engine.was_cut
    engine.turn = engine._new_turn(read=False)
    engine._note_unsaid()
    assert engine.was_cut


PAGES = {"my things": "openThings()", "history": "openHistoryPage()", "growth": "$('growth-button').click()"}


@pytest.mark.parametrize("name", PAGES)
def test_only_home_ends_the_conversation(name):
    """Before: the Make button on any page, and another look while History was open, began a new one without a word."""
    with sync_playwright() as playwright:
        browser = chromium(playwright)
        page, errors = open_page(browser, answers={"growth": {"enabled": False}})
        send(page, {"type": "user", "text": "Trains to Cluj?"})
        send(page, {"type": "assistant", "text": "At nine."})
        send(page, {"type": "assistant_end"}, {"type": "status", "value": "idle"})
        page.evaluate(PAGES[name])
        page.evaluate("$('make-button').click()")
        page.wait_for_function("!document.body.classList.contains('at-things')")
        assert page.locator("#chat .message").first.is_visible(), "back in the conversation"
        called = page.evaluate("calls.map((call) => call[0])")
        assert "leave_conversation" not in called
        page.evaluate("goHome()")
        assert "leave_conversation" in page.evaluate("calls.map((call) => call[0])")
        assert not errors
        browser.close()

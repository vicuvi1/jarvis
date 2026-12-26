# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
"""Fixes from the bug study of the memory, selection, files, study, mistakes and stage plugins."""
import sqlite3
import sys
import time

from plugins.documents import lines
from plugins.study.cards import DAY, Cards
from plugins.study.quiz import Quiz
from tests.test_first_plugins import jarvis, listen, say, selection_with  # noqa: F401


def module_of(jarvis, name):
    return sys.modules[type(jarvis.manager.plugins[name].plugin).__module__]


# ---------- the selection ----------

async def test_ctrl_c_is_never_pressed_in_a_terminal(jarvis, monkeypatch):
    app = selection_with(jarvis, monkeypatch, "git push --force")
    module = module_of(jarvis, "selection")
    pressed = []
    monkeypatch.setattr(module, "press_ctrl", pressed.append)
    monkeypatch.setattr(module, "in_terminal", lambda window: window == app["window"])

    read = await jarvis.manager.run_tool("selection__read", {})
    assert read.is_error and "terminal" in read.content
    assert await say(jarvis, "read this to me") == (
        "I don't copy from a terminal: Ctrl+C could stop what runs there.")
    assert (await say(jarvis, "Capture this")).startswith("I couldn't read a selection")
    assert pressed == []


async def test_a_privately_copied_text_goes_back_marked_private(jarvis, monkeypatch):
    app = selection_with(jarvis, monkeypatch, "a paragraph", clipboard="hunter2")
    module = module_of(jarvis, "selection")
    put_back = []

    def set_text(text, private=False):
        put_back.append((text, private))
        app["clipboard"], app["changes"] = text, app["changes"] + 1
        return True

    monkeypatch.setattr(module, "set_clipboard_text", set_text)
    monkeypatch.setattr(module, "copied_privately", lambda: app["clipboard"] == "hunter2")

    assert (await jarvis.manager.run_tool("selection__read", {})).content == "a paragraph"
    assert put_back == [("hunter2", True)]
    assert not (await jarvis.manager.run_tool("selection__replace", {"text": "shorter"})).is_error
    assert put_back == [("hunter2", True), ("shorter", False), ("hunter2", True)]


# ---------- files ----------

async def test_a_search_in_the_background_shows_no_buttons(jarvis, tmp_path, monkeypatch):
    documents = tmp_path / "Documents"
    documents.mkdir()
    (documents / "Tax 2026.pdf").write_text("x")
    monkeypatch.setattr(module_of(jarvis, "files"), "default_folders", lambda: [documents])
    shown = listen(jarvis, "found_files")
    await jarvis.manager.plugins["mistakes"].plugin.offer_names(time.time())
    assert shown == []
    found = await jarvis.manager.run_tool("files__find", {"query": "tax"})
    assert "Tax 2026.pdf" in found.content and len(shown) == 1


# ---------- study ----------

def test_i_was_right_gives_an_early_card_its_place_back():
    cards = Cards(sqlite3.connect(":memory:", isolation_level=None))
    cards.add("Bio", [("What makes ATP?", "mitochondria")])
    due = time.time() + 30 * DAY
    cards.store.execute("UPDATE cards SET box = 5, due = ?", (due,))
    quiz = Quiz(cards, cards.pick("Bio", 10, time.time()))
    quiz.mark(False)
    assert cards.store.execute("SELECT box FROM cards").fetchone() == (0,)
    assert quiz.was_right()
    assert cards.store.execute("SELECT box, due FROM cards").fetchone() == (5, due)


async def test_what_should_i_study_without_cards_is_for_claude(jarvis):
    assert await say(jarvis, "What should I study today?") is None
    assert (await say(jarvis, "Which flashcards do I have?")).startswith("You have no flashcards yet.")
    await jarvis.manager.run_tool("study__save_cards", {"deck": "Biology", "cards": [
        {"question": "What makes energy in a cell?", "answer": "the mitochondria"}]})
    assert "1 due today" in await say(jarvis, "What should I study today?")


# ---------- mistakes ----------

async def test_what_went_wrong_right_after_a_failure_is_for_claude(jarvis):
    mistakes = jarvis.manager.plugins["mistakes"].plugin
    assert await say(jarvis, "What went wrong?") == "None that I noticed since the last review."
    await jarvis.manager.bus.publish("reply", {"text": "I couldn’t reach Google Calendar."})
    assert await say(jarvis, "What went wrong?") is None
    assert await say(jarvis, "What went wrong lately?") == "None that I noticed since the last review."
    mistakes.failed_at -= 121
    assert await say(jarvis, "What went wrong?") == "None that I noticed since the last review."
    await jarvis.manager.bus.publish("reply", {"text": "Sorry, that didn't work."})
    await jarvis.manager.bus.publish("reply", {"text": "It's ten past nine."})
    assert await say(jarvis, "What went wrong?") == "None that I noticed since the last review."


async def test_a_wish_about_this_is_not_written_down_as_an_idea(jarvis):
    ideas = []
    jarvis.manager.plugins["mistakes"].plugin.ctx.add_idea = lambda said, idea: ideas.append(idea)
    assert await say(jarvis, "I wish you could see this") is None
    assert await say(jarvis, "You should be able to do that") is None
    assert await say(jarvis, "I wish you could call a taxi") == "Good idea, I wrote it down."
    assert await say(jarvis, "Idea: make it faster") == "Good idea, I wrote it down."
    assert ideas == ["I wish you could call a taxi", "make it faster"]


# ---------- the big screen and the modes ----------

async def test_back_to_normal_ends_a_mode_before_the_big_screen(jarvis):
    stage, modes = listen(jarvis, "stage"), []

    async def app(event):
        modes.append(event["name"])
        jarvis.manager.app_settings.set("mode", event["name"])
        event["done"] = True

    jarvis.manager.bus.subscribe("mode", app)
    jarvis.manager.app_settings.set("mode", "study")
    assert await say(jarvis, "Back to normal.") == "Back to normal."
    assert (modes, stage) == (["normal"], [])
    assert await say(jarvis, "back to normal") == "Back to normal."
    jarvis.manager.app_settings.set("mode", "work")
    assert await say(jarvis, "back to the normal window") == "Back to normal."
    assert (modes, stage) == (["normal"], [False, False])


# ---------- working on a file ----------

def test_a_changed_line_keeps_the_files_line_ends(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"# Title\r\n\r\n- one\r\n- two\r\n")
    lines.change(path, "one", "uno\ndos")
    assert path.read_bytes() == b"# Title\r\n\r\n- uno\r\n- dos\r\n- two\r\n"
    path.write_bytes(b"- one\n- two")
    lines.change(path, "two", "dos")
    assert path.read_bytes() == b"- one\n- dos"

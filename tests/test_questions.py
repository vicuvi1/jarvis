"""The few questions about mistakes: which ones are asked, and what an answer does."""
import time
from types import SimpleNamespace

import pytest

from core.questions import words_differ
from tests.test_desktop_app import make_app


def heard(app, *sentences, how="key", ago=600):
    """Turns said 20 seconds after each other, all answered by Claude."""
    for index, text in enumerate(sentences):
        app.db.execute(
            "INSERT INTO turns (ts, how, text, reply, answered_by, actions) "
            "VALUES (?, ?, ?, 'Sure.', 'Claude', '[]')", (time.time() - ago + index * 20, how, text))


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.lessons, app.quiet = [], []
    mistakes = SimpleNamespace(add_lesson=app.lessons.append, dont_ask_about=app.quiet.append)
    monkeypatch.setattr(app, "plugin", lambda name: mistakes if name == "mistakes" else None)
    return app


def test_yes_to_a_misheard_sentence_teaches_it(app):
    heard(app, "open the note bad app please", "open the notepad app please")
    [question] = app.questions(fresh=True)
    assert question["kind"] == "misheard" and question["meant"] == "open the notepad app please"
    assert app.answer_question(question["key"], "yes") == {"questions": [], "error": None}
    assert app.settings.get("corrections")[0]["meant"] == "the notepad"


def test_no_never_comes_back_and_teaches_nothing(app):
    heard(app, "call Anna this evening", "no, I meant call Hanna this evening")
    [question] = app.questions(fresh=True)
    assert question["meant"] == "call Hanna this evening"
    assert app.answer_question(question["key"], "")["questions"] == []
    assert app.questions(fresh=True) == [] and not app.settings.get("corrections")


def test_a_sentence_that_went_wrong_twice_becomes_a_lesson(app):
    for ago in (5000, 3000):
        heard(app, "start my work setup", "no, that's wrong", ago=ago)
    [question] = app.questions(fresh=True)
    assert question["kind"] == "lesson" and question["heard"] == "start my work setup"
    assert app.answer_question(question["key"], "Open Excel and Teams")["questions"] == []
    assert app.lessons == ['When the user says "start my work setup": Open Excel and Teams']
    assert app.quiet == ["start my work setup"]


def test_a_lesson_that_is_refused_stays_a_question(app, monkeypatch):
    for ago in (5000, 3000):
        heard(app, "start my work setup", "no, that's wrong", ago=ago)
    monkeypatch.setattr(app.plugin("mistakes"), "add_lesson", lambda text: "Too long.")
    result = app.answer_question(app.questions(fresh=True)[0]["key"], "x")
    assert result["error"] == "Too long." and len(result["questions"]) == 1


def test_what_is_not_asked(app):
    heard(app, "open the note bad app", "open the notepad app", how="typed", ago=9000)
    heard(app, "what's the weather", "what's the weather in Rome", ago=7000)
    heard(app, "open the note bad app", "open the notepad app", ago=40 * 86400)
    assert app.questions(fresh=True) == []


def test_at_most_three(app):
    for number, (wrong, right) in enumerate([("bad", "pad"), ("cat", "cap"), ("sun", "son"), ("bed", "red")]):
        heard(app, f"please find the {wrong} file now", f"please find the {right} file now",
              ago=20000 - number * 1000)
    assert len(app.questions(fresh=True)) == 3


def test_words_differ():
    assert words_differ("play the bells", "play the beatles")
    assert not words_differ("Play jazz.", "play jazz")
    assert not words_differ("play jazz", "what time is it")

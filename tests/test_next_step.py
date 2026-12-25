"""The suggested next step on turns that went wrong (core/next_step.py) and accepting it."""
import json
import time

import pytest

from core import instant
from tests.test_talk_log import add
from tests.test_talk_table import WRONG, make_app

LATER = 5000  # seconds ago: the turn is settled


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.recordings = tmp_path / "recordings"
    return app


def step(app, place=0):
    return app.talk.turns()[place]["next"]


def misheard(app):
    first = add(app.db, "Set a chimer for ten minutes", "I can't set a chimer.", ago=LATER)
    add(app.db, "Set a timer for ten minutes", "Timer set.", ago=LATER - 20)
    return first


def an_idea(app, said):
    app.db.execute("INSERT INTO instant_ideas VALUES (?, 'home__state', '{}', 3, ?, 0)",
                   (instant.plain(said), json.dumps(["2026-12-01", "2026-12-02"])))


def test_what_you_said_next_is_taught_and_settles_the_turn(app):
    turn = misheard(app)
    assert step(app, 1)["text"] == "Teach “a chimer” → “a timer”" and step(app, 0) is None
    assert app.settings.get("corrections") == [], "nothing happens by itself"
    assert "a timer" in app.talk.do("accept", turn, "teach")["text"]
    assert app.settings.get("corrections")[0]["meant"] == "a timer"
    assert app.talk.do("page", {})["open"] == 0 and step(app, 1) is None
    app.talk.do("take_back")
    assert app.settings.get("corrections") == [] and app.talk.do("page", {})["open"] == 1
    assert app.talk.do("take_back") is None, "one step took back both"


def test_words_that_were_taught_already_are_done(app):
    misheard(app)
    app.settings.set("corrections", [{"heard": "a chimer", "meant": "a timer", "whole": False}])
    assert step(app, 1) == {"kind": "done", "text": "Taught already, done"}


def test_a_slow_sentence_that_could_be_instant(app):
    turn = add(app.db, "Is the light on?", "It is on.", ago=LATER, audio_ms=4000)
    assert step(app) is None, "nothing the user can do about it"
    an_idea(app, "Is the light on?")
    assert step(app)["kind"] == "instant"
    app.talk.do("accept", turn, "instant")
    assert "is the light on" in app.settings.get(instant.SETTING)
    app.talk.do("take_back")
    assert app.settings.get(instant.SETTING) == {} and step(app)["kind"] == "instant"


@pytest.mark.parametrize("text, values, kind", [
    (None, {"reply": None, "ago": LATER}, "done"),
    (None, {"reply": None, "ago": LATER, "audio_ms": 4000}, "done"),
    ("Book a table", {"ago": LATER, **WRONG}, "note"),
    ("Book a table", {"ago": 100, **WRONG}, "ask"),
    ("Book a table", {"ago": LATER, "note": "use the site", **WRONG}, None),
    ("Book a table", {"ago": LATER, "reviewed": 1.0, **WRONG}, None),
    ("Book a table", {"ago": LATER, "hint_off": 1, **WRONG}, None),
    ("Book a table", {"ago": LATER, "text_kept": 0, **WRONG}, None),
    ("Next song", {"ago": LATER}, None),
])
def test_each_kind_of_mistake_has_one_step(app, text, values, kind):
    ts = time.time() - values["ago"]  # not from the start of the run: that can be longer ago than "just now"
    add(app.db, text, **{"reply": "Done.", "ts": ts, **values})
    assert (step(app) or {}).get("kind") == kind


def test_a_step_that_no_longer_fits_does_nothing(app):
    turn = misheard(app)
    app.talk.do("reviewed", [turn])
    assert "error" in app.talk.do("accept", turn, "teach")
    assert app.settings.get("corrections") == []

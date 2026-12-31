"""What runs before every answer never reads a whole table that only grows (two years of history
and a year of costs: 45 ms before each question, on the thread that also moves the sound)."""
import time

import pytest

from core.conversations import Conversations
from core.db import add_history, connect, cross_channel_context
from core.usage import spent_today


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    yield db
    db.close()


def test_a_question_reads_no_whole_table(db):
    asked = []
    db.set_trace_callback(asked.append)
    cross_channel_context(db, "pc")
    spent_today(db)
    Conversations(db).messages(3)
    db.set_trace_callback(None)
    questions = [one for one in asked if one.startswith("SELECT")]
    assert len(questions) >= 3
    for question in questions:
        plan = " ".join(row[3] for row in db.execute(f"EXPLAIN QUERY PLAN {question}"))
        newest = "ORDER BY id DESC LIMIT 1" in question
        assert newest or ("SCAN" not in plan and "INTEGER PRIMARY KEY" not in plan), f"{question}: {plan}"


def test_the_other_devices_words_come_newest_last_and_only_once(db):
    for number in range(8):
        add_history(db, "user", f"phone {number}", channel="phone")
    add_history(db, "user", "at the desk")
    db.execute("UPDATE history SET ts = ? WHERE text = 'phone 0'", (time.time() - 3600,))
    note, newest = cross_channel_context(db, "pc")
    assert "phone 0" not in note and note.index("phone 2") < note.index("phone 7") and newest == 8
    assert cross_channel_context(db, "pc", since_id=newest) == ("", newest)

"""The talk log kept in memory (AllTurns in core/talk_log.py) always says what the database says."""
import random
import time

import pytest

from core import talk_log
from core.db import connect
from tests.test_talk_log import add

SAID = ["Set a chimer for ten minutes", "Set a timer for ten minutes", "No, I said timer", "Next song", None]


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    yield db
    db.close()


def test_it_is_the_same_as_reading_everything_again_after_any_change(db, tmp_path):
    now, dice, kept = time.time(), random.Random(7), talk_log.AllTurns()
    ids = [add(db, dice.choice(SAID), ts=now - 9000 + number * 20) for number in range(60)]
    changes = [
        lambda: add(db, dice.choice(SAID), ts=now - dice.choice([5, 200]), how=dice.choice(["key", "jarvis"])),
        lambda: talk_log.star(db, dice.sample(ids, 3), True),
        lambda: talk_log.set_notes(db, {dice.choice(ids): "a note"}),
        lambda: db.execute("UPDATE turns SET reply = 'I can''t do that.' WHERE id = ?", (dice.choice(ids),)),
        lambda: talk_log.delete_turns(db, tmp_path, [dice.choice(ids)]),
        lambda: db.execute("DELETE FROM turns WHERE id = ?", (dice.choice(ids),)),
        lambda: (tmp_path / f"{dice.choice(ids)}.wav").touch(),
    ]
    for _ in range(80):
        dice.choice(changes)()
        assert kept.newest_first(db, tmp_path) == talk_log.everything(db, tmp_path)


def test_nothing_is_read_again_while_nothing_was_written(db, tmp_path, monkeypatch):
    for ago in (3000, 2000, 1000):
        add(db, "Next song", ts=time.time() - ago)
    kept, worked_out = talk_log.AllTurns(), []
    first = kept.newest_first(db, tmp_path)
    monkeypatch.setattr(talk_log, "read_turn", lambda row, *_: worked_out.append(row[0]) or dict(first[0]))
    assert kept.newest_first(db, tmp_path) is first
    talk_log.star(db, [2], True)
    kept.newest_first(db, tmp_path)
    assert worked_out == [2, 1], "the changed one, and the one before it"


def test_a_turn_that_just_ran_is_looked_at_again_as_time_goes_by(db, tmp_path, monkeypatch):
    add(db, "Open Edge", None, ts=time.time(), answered_by=None)
    kept = talk_log.AllTurns()
    assert kept.newest_first(db, tmp_path)[0]["problems"] == []
    later = time.time() + 60
    monkeypatch.setattr(talk_log.time, "time", lambda: later)
    assert kept.newest_first(db, tmp_path)[0]["problems"][0]["kind"] == "No answer"


def test_what_another_program_writes_is_seen(db, tmp_path):
    add(db, "Next song", ts=time.time() - 500)
    kept = talk_log.AllTurns()
    kept.newest_first(db, tmp_path)
    other = connect(tmp_path / "jarvis.db")
    other.execute("UPDATE turns SET note = 'from the script'")
    other.close()
    assert kept.newest_first(db, tmp_path)[0]["note"] == "from the script"

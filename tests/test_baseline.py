"""The offline baseline (scripts/baseline.py): percentile ranks, counted outcomes, old databases
and the fixed benchmark sentences. Synthetic data only."""
import sqlite3
import subprocess
from collections import Counter

import pytest

from core.latency import outcome, outcomes, percentile, read_rows, summary, turn_report
from scripts import baseline


@pytest.mark.parametrize(("values", "share", "expected"), [
    ([10, 20, 30, 40, 50, 60], 0.5, 30),
    (range(1, 11), 0.9, 9),
    (range(1, 21), 0.95, 19),
    (range(1, 101), 0.07, 7),
    ([10, 20], 0.5, 10),
    ([7], 0.5, 7),
    ([7], 0.9, 7),
    ([5, 5, 5, 9], 0.5, 5),
    ([30, None, 10, 20], 0.5, 20),
    ([], 0.5, None),
    ([None, None], 0.9, None),
])
def test_percentile_is_the_nearest_rank(values, share, expected):
    assert percentile(list(values), share) == expected


def test_a_summary_names_both_methods_and_counts_what_is_missing():
    assert summary([10, 20, 30, 40, 50, 60, None]) == {
        "turns": 7, "count": 6, "missing": 1, "median": 35, "p50": 30, "p90": 60, "p95": 60}
    assert summary([]) == {"turns": 0, "count": 0, "missing": 0, "median": None, "p50": None,
                           "p90": None, "p95": None}


@pytest.fixture
def current(tmp_path):
    db = baseline.current_fixture(tmp_path / "current.db")
    yield db
    db.close()


@pytest.fixture
def previous(tmp_path):
    db = baseline.previous_fixture(tmp_path / "previous.db")
    yield db
    db.close()


def test_every_outcome_is_counted_once_and_the_parts_add_up(current):
    counted = outcomes(current)
    assert counted["user_turns"] + counted["by_jarvis"] == len(baseline.TURNS)
    assert sum(counted["counts"].values()) == counted["user_turns"]
    assert counted["counts"] == {
        "instant reply": 2, "model reply": 3, "reply with a tool": 1, "silent on purpose": 2,
        "yes or no": 1, "replied, no sound measured": 1, "no reply (cancelled or lost)": 1,
        "nothing understood": 1, "failed": 1}


def test_a_failed_turn_stays_failed_whatever_else_it_has():
    turn = {"how": "key", "answered_by": "Claude", "text": "x", "reply": "x", "error": "Timed out",
            "actions": "[]", "audio_ms": 900, "output_ms": 950}
    assert outcome(turn) == "failed"
    assert outcome({**turn, "error": None}) == "model reply"
    assert outcome({**turn, "error": None, "actions": None}) == "model reply"


def test_the_report_says_how_many_turns_have_no_measurement(current):
    rows = {row["name"]: row for row in turn_report(current)}
    claude = rows["Claude reply, first sound"]
    assert (claude["turns"], claude["count"], claude["missing"]) == (6, 3, 3)
    assert claude["p50"] == 1960 and claude["median"] == 1960
    cut = rows["Talking over Jarvis until it is silent"]
    assert (cut["turns"], cut["count"], cut["missing"]) == (1, 1, 0)


def test_a_database_from_before_the_new_timings_is_read_without_changing_it(previous):
    before = previous.execute("SELECT sql FROM sqlite_master").fetchall()
    rows = {row["name"]: row for row in turn_report(previous)}
    assert rows["Window shows it heard you"]["count"] == 0
    assert rows["Window shows it heard you"]["missing"] == 2
    assert rows["Claude reply, first sound"]["p50"] == 1500
    assert sum(outcomes(previous)["counts"].values()) == 3
    assert read_rows(previous, "performance", ("total_ms",), 20) == []
    assert previous.execute("SELECT sql FROM sqlite_master").fetchall() == before


def test_a_real_database_is_opened_read_only(tmp_path):
    baseline.current_fixture(tmp_path / "a.db").close()
    db = baseline.open_read_only(tmp_path / "a.db")
    with pytest.raises(sqlite3.OperationalError):
        db.execute("DELETE FROM turns")
    db.close()
    with pytest.raises(sqlite3.OperationalError):
        baseline.open_read_only(tmp_path / "missing.db")
    assert not (tmp_path / "missing.db").exists()


def test_the_report_never_shows_what_was_said(current):
    current.execute("UPDATE turns SET text = 'SECRET', heard = 'SECRET', reply = 'SECRET', "
                    "actions = '[{\"name\": \"SECRET\"}]' WHERE how != 'jarvis'")
    current.execute("UPDATE turns SET error = 'SECRET' WHERE error IS NOT NULL")
    assert "SECRET" not in "\n".join(baseline.timing_lines(current, "Test"))


def test_the_corpus_is_complete():
    corpus = baseline.load_corpus()
    items = corpus["items"]
    assert len({item["id"] for item in items}) == len({item["text"] for item in items}) == 30
    assert Counter(item["group"] for item in items) == {"local": 10, "model": 10, "tool": 10}
    for group in ("local", "model", "tool"):
        assert {i["language"] for i in items if i["group"] == group} == {"en", "ro"}
    for item in items:
        assert item["scoring"] in corpus["scoring"] and isinstance(item["side_effects"], list)
        assert item["route"] in ("instant", "asks_first", "model")
        assert bool(item.get("tool")) == (item["group"] == "tool")
        assert not item["side_effects"] or item["group"] == "local"
    tags = {tag for item in items for tag in item["tags"]}
    assert {"short", "long", "date", "near miss"} <= tags


async def test_the_corpus_runs_no_real_command(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("the baseline started a program")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    first = await baseline.check_corpus(tmp_path / "one")
    second = await baseline.check_corpus(tmp_path / "two")
    assert first == second and len(first) == 30
    assert [row["id"] for row in first if not row["passed"]] == []


def test_two_runs_give_the_same_report():
    assert baseline.report() == baseline.report()


async def test_a_wrong_route_command_field_or_tool_fails(tmp_path, monkeypatch):
    items = {item["id"]: item for item in baseline.load_corpus()["items"]}
    wrong = [{**items["L01"], "route": "model"}, {**items["M01"], "route": "instant"},
             {**items["L04"], "commands": ["media: Next song"]},
             {**items["L02"], "fields": {"amount": "six"}},
             {**items["T05"], "tool": "google__gmail_send"}, {**items["L06"], "route": "instant"}]
    monkeypatch.setattr(baseline, "load_corpus", lambda: {"items": wrong})
    assert [row["passed"] for row in await baseline.check_corpus(tmp_path)] == [False] * len(wrong)


def test_a_measured_report_says_so_and_leaves_the_file_alone(tmp_path):
    path = tmp_path / "a.db"
    baseline.current_fixture(path).close()
    before = path.read_bytes()
    text = baseline.measured_report(path, 5)
    assert "MEASURED" in text and "SIMULATED" not in text and "4 turns of the user, plus 1" in text
    assert path.read_bytes() == before

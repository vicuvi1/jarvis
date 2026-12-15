"""Repair plan phase 01: the offline baseline report, its fixtures and nearest-rank percentiles.
Standard library only, so it also runs without the app's packages (pytest --noconftest)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from core import baseline
from core.latency import median, percentile

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(params=[False, True], ids=["current schema", "previous schema"])
def fixture_db(tmp_path, request):
    path = baseline.write_fixture(tmp_path / "fixture.db", previous_schema=request.param)
    db = baseline.open_read_only(path)
    yield db, request.param
    db.close()


def test_nearest_rank_and_the_conventional_median_are_different_methods():
    values = [10, 20, 30, 40, 50, 60]
    assert percentile(values, 0.5) == 30
    assert median(values) == 35


@pytest.mark.parametrize(("values", "share", "expected"), [
    (list(range(1, 11)), 0.9, 9),
    (list(range(1, 21)), 0.95, 19),
    (list(range(1, 101)), 0.5, 50),
    (list(range(1, 101)), 0.9, 90),
    ([], 0.5, None),
    ([7], 0.5, 7),
    ([7], 0.95, 7),
    ([5, 5, 5, 9], 0.5, 5),
    ([5, 5, 5, 9], 0.9, 9),
    ([3, None, 1, None, 2], 0.5, 2),
    ([None, None], 0.5, None),
    ([40, 10, 30, 20], 0.5, 20),
])
def test_percentile_is_the_ceil_rank(values, share, expected):
    assert percentile(values, share) == expected


def test_median_leaves_out_missing_values():
    assert median([None, 1, 3]) == 2
    assert median([None]) is None


def test_stats_count_what_is_missing_instead_of_using_it():
    assert baseline.stats([100, None, 300, None]) == {
        "n": 2, "missing": 2, "p50": 100, "p90": 300, "p95": 300, "median": 200}


def test_every_outcome_is_counted_once_over_the_user_turns(fixture_db):
    db, previous = fixture_db
    result = baseline.report(db, source="fixture")
    assert result["turns"] == 14 and result["background_turns"] == 1
    assert result["asked_turns"] == 13 == sum(result["outcomes"].values())
    counts = result["outcomes"]
    assert counts["instant"] == 2 and counts["tool"] == 1 and counts["silence"] == 1
    assert counts["missing_audio"] == 1 and counts["failed"] == 1 and counts["no_answer"] == 1
    assert counts["approval"] == 1
    if previous:
        assert result["absent_columns"] == list(baseline.NEW_TURN_COLUMNS)
        assert counts["cancelled"] == 1 and counts["model"] == 4
    else:
        assert result["absent_columns"] == []
        assert counts["cancelled"] == 2 and counts["model"] == 3


def test_first_sound_adds_the_wait_for_a_hands_free_turn(fixture_db):
    db, previous = fixture_db
    timing = baseline.report(db, source="fixture")["first_sound_ms"]
    if previous:
        assert timing["instant"] == {"n": 2, "missing": 0, "p50": 280, "p90": 310, "p95": 310,
                                     "median": 295}
    else:
        assert timing["instant"] == {"n": 2, "missing": 0, "p50": 340, "p90": 600, "p95": 600,
                                     "median": 470}
        assert timing["model"]["p50"] == 1150 and timing["model"]["p90"] == 1740
        assert timing["tool"]["p50"] == 3150


def test_two_runs_on_the_same_fixture_give_the_same_report(tmp_path):
    first = baseline.report(baseline.open_read_only(
        baseline.write_fixture(tmp_path / "a.db")), source="fixture")
    second = baseline.report(baseline.open_read_only(
        baseline.write_fixture(tmp_path / "b.db")), source="fixture")
    assert first == second
    assert baseline.markdown(first) == baseline.markdown(second)


def test_the_report_holds_no_text_from_the_talk_log(fixture_db):
    db, _ = fixture_db
    result = baseline.report(db, source="fixture")
    shown = baseline.markdown(result) + json.dumps(result)
    assert "SYNTHETIC" not in shown and "fake__tool" not in shown
    assert "simulated" in shown


def test_a_real_database_is_only_read(tmp_path):
    path = baseline.write_fixture(tmp_path / "jarvis.db", previous_schema=True)
    before = path.read_bytes()
    db = baseline.open_read_only(path)
    baseline.report(db)
    with pytest.raises(Exception, match="readonly"):
        db.execute("INSERT INTO turns (how) VALUES ('key')")
    db.close()
    assert path.read_bytes() == before


def test_the_corpus_has_ten_of_each_kind_in_both_languages():
    corpus = baseline.load_corpus()
    items = corpus["items"]
    assert len({item["id"] for item in items}) == len(items) == 30
    for kind in ("local", "model", "tool"):
        chosen = [item for item in items if item["kind"] == kind]
        assert len(chosen) == 10
        assert {item["language"] for item in chosen} == {"en", "ro"}
    for item in items:
        assert item["text"] and item["side_effects"] and item["expected_route"]
        assert item["expected_route"].startswith("instant" if item["kind"] == "local" else "ai")
    assert any("near miss" in item["notes"] for item in items)


def test_scoring_counts_passes_failures_and_missing():
    corpus = {"items": [{"id": "a", "expected_route": "instant:clock"},
                        {"id": "b", "expected_route": "ai:no_tool"},
                        {"id": "c", "expected_route": "ai:read_tool calendar"}]}
    assert baseline.score_routes(corpus, {"a": "instant", "b": "instant"}) == {
        "total": 3, "passed": ["a"], "failed": ["b"], "missing": ["c"]}


def test_one_command_reruns_the_baseline():
    run = [sys.executable, "-B", str(ROOT / "scripts" / "baseline.py")]
    first = subprocess.run(run, capture_output=True, text=True, check=True, cwd=ROOT).stdout
    second = subprocess.run(run, capture_output=True, text=True, check=True, cwd=ROOT).stdout
    assert first == second
    assert baseline.FIXTURE_VERSION in first and "baseline-corpus-1" in first
    assert "simulated" in first and "SYNTHETIC" not in first

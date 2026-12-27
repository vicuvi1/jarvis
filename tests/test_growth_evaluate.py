"""How to know it got better: the frozen design, the gates and each verdict (plugins/growth/evaluate.py)."""
import sqlite3

import pytest

from core.db import open_shared
from plugins.growth import evaluate

NOW = 1_800_000_000.0
BUNDLE = "b" * 64
SPEC = {"target": "First sound of a desktop answer", "defect": "slow@desktop", "metric": "useful_ms",
        "metric_version": 2, "direction": "lower", "unit": "ms", "cohort": "desktop warm",
        "minimum_change": 100, "constraints": [], "baseline_hash": "a" * 64, "bundle_hash": BUNDLE,
        "required_tests": ["tests/test_useful_answer_timing.py"]}


@pytest.fixture
def store(tmp_path):
    db = open_shared(tmp_path / "growth.db")
    evaluate.create(db)
    yield db
    db.close()


@pytest.fixture
def experiment(store):
    return evaluate.frozen(store, evaluate.design(store, NOW, SPEC))


def side(samples, errors=0, **changes):
    return {"samples": samples, "errors": errors, "n": len(samples), "metric_version": 2,
            "bundle_hash": BUNDLE, "cohort": "desktop warm", "flaky": False, **changes}


def around(middle, count=40):
    """count samples spread evenly around their median."""
    return [middle + 5 * (i - count // 2) + 2.5 for i in range(count)]


def test_a_design_is_frozen_with_its_digest(store):
    number = evaluate.design(store, NOW, SPEC)
    kept = evaluate.frozen(store, number)
    assert kept["id"] == number and kept["bundle_hash"] == BUNDLE and len(kept["digest"]) == 64
    assert not hasattr(evaluate, "update")
    with pytest.raises(sqlite3.DatabaseError):
        store.execute("UPDATE experiments SET spec='{}' WHERE id=?", (number,))
    with pytest.raises(sqlite3.DatabaseError):
        store.execute("DELETE FROM experiments")
    with pytest.raises(ValueError, match="already designed"):
        evaluate.design(store, NOW, SPEC)
    with pytest.raises(ValueError, match="no such experiment"):
        evaluate.frozen(store, "x000")


@pytest.mark.parametrize("field, value", [
    ("target", "x" * 121), ("direction", "faster"), ("minimum_change", 0), ("metric_version", "2"),
    ("constraints", [{"metric": "errors"}]), ("required_tests", []), ("cohort", ""), ("unit", None)])
def test_a_design_with_a_wrong_field_is_refused(store, field, value):
    with pytest.raises(ValueError):
        evaluate.design(store, NOW, {**SPEC, field: value})


def test_a_design_needs_every_field(store):
    with pytest.raises(ValueError, match="exactly these fields"):
        evaluate.design(store, NOW, {k: v for k, v in SPEC.items() if k != "bundle_hash"})


def test_a_fix_must_fail_before_and_pass_after():
    before = {"condition": "timer answer under 500 ms", "passed": False, "control": True}
    after = {**before, "passed": True}
    assert evaluate.reproduced(before, after)[0] is True
    assert evaluate.reproduced(after, after)[0] is False
    assert evaluate.reproduced(before, before)[0] is False
    assert evaluate.reproduced(before, {**after, "condition": "another"})[0] is False
    ok, why = evaluate.reproduced(before, {**after, "control": False})
    assert ok is False and "control" in why
    with pytest.raises(ValueError):
        evaluate.reproduced({"condition": "x", "passed": False}, after)


def test_a_skipped_required_test_blocks_auto():
    found = evaluate.checks([{"name": "unit", "status": "passed"}, {"name": "phone", "status": "skipped"}],
                            ["unit", "phone"])
    assert found["ok"] is True and found["blocks_auto"] is True and found["skipped"] == ["phone"]


def test_a_check_that_could_not_run_is_unavailable_never_passed():
    found = evaluate.checks([{"name": "unit", "status": "passed"},
                             {"name": "windows audio", "status": "unavailable"}],
                            ["unit", "windows audio", "phone page"])
    assert found["unavailable"] == ["windows audio", "phone page"]
    assert found["ok"] is True and found["blocks_auto"] is True


def test_a_failed_required_test_blocks_and_all_passed_does_not():
    assert evaluate.checks([{"name": "unit", "status": "failed"}], ["unit"])["ok"] is False
    fine = evaluate.checks([{"name": "unit", "status": "passed"}], ["unit"])
    assert fine == {"ok": True, "blocks_auto": False, "failed": [], "skipped": [], "unavailable": [],
                    "why": "Every required test passed."}
    with pytest.raises(ValueError):
        evaluate.checks([{"name": "unit", "status": "green"}], ["unit"])


def test_summary_counts_missing_and_gives_a_p95_only_from_20():
    few = evaluate.summary([10, None, 30, 20])
    assert few == {"n": 3, "missing": 1, "median": 20, "p95": None, "mean": 20}
    assert evaluate.summary(list(range(1, 101)))["p95"] == 95
    assert evaluate.summary([None])["median"] is None
    with pytest.raises(ValueError):
        evaluate.summary([1, "2"])


def test_paired_uses_only_runs_both_sides_have():
    found = evaluate.paired([100, None, 300, 400], [90, 150, None, 380, 1])
    assert found == {"differences": [-10, -20], "pairs": 2, "median": -15}


def test_the_desktop_pilot_saves_450_ms(experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1350)))
    assert found["outcome"] == "Improved" and found["blocked"] is False
    assert found["numbers"]["base"]["median"] == 1800 and found["numbers"]["candidate"]["median"] == 1350
    assert found["numbers"]["change"] == -450 and found["numbers"]["percent"] == 25
    assert found["numbers"]["paired_median"] == -450 and found["numbers"]["pairs"] == 40
    assert "1,800 to 1,350 ms: 450 ms lower (25%)" in found["why"]
    assert any("pilot" in line for line in found["limits"])
    assert evaluate.ONE_CONDITION in found["limits"]


def test_faster_but_wrong_is_worse_and_blocked(experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1350), errors=3))
    assert found["outcome"] == "Worse" and found["blocked"] is True
    assert found["numbers"]["errors"] == {"base": "0/40", "candidate": "3/40"}


def test_a_broken_constraint_is_worse_and_an_unmeasured_one_inconclusive(store):
    spec = {**SPEC, "constraints": [{"metric": "memory_mb", "limit": 900, "direction": "lower"}]}
    experiment = evaluate.frozen(store, evaluate.design(store, NOW, spec))
    base = side(around(1800), constraints={"memory_mb": 700})
    over = evaluate.verdict(experiment, base, side(around(1350), constraints={"memory_mb": 950}))
    assert over["outcome"] == "Worse" and over["blocked"] is True and "memory_mb" in over["why"]
    held = evaluate.verdict(experiment, base, side(around(1350), constraints={"memory_mb": 800}))
    assert held["outcome"] == "Improved"
    unknown = evaluate.verdict(experiment, base, side(around(1350)))
    assert unknown["outcome"] == "Inconclusive" and unknown["blocked"] is True


def test_unchanged_performance_is_equivalent(experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1790)))
    assert found["outcome"] == "Equivalent" and found["blocked"] is False


def test_another_metric_version_is_incomparable(experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1350), metric_version=3))
    assert found["outcome"] == "Incomparable" and found["blocked"] is True


def test_a_doctored_evaluator_is_incomparable(experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(900), bundle_hash="c" * 64))
    assert found["outcome"] == "Incomparable" and found["blocked"] is True
    assert "evaluator" in found["why"]


def test_cohorts_are_never_mixed(experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1350), cohort="phone cold"))
    assert found["outcome"] == "Incomparable" and found["blocked"] is True


def test_a_missing_microphone_is_incomparable_by_coverage(experiment):
    """Every run of the candidate lacks its measurement: the runs happened (40 eligible), so it is
    the coverage gap that speaks, not the count."""
    found = evaluate.verdict(experiment, side(around(1800)), side([None] * 40))
    assert found["outcome"] == "Incomparable" and found["blocked"] is True
    assert found["numbers"]["missing_share"] == {"base": 0.0, "candidate": 1.0}


def test_no_measurement_on_either_side_is_insufficient_data(experiment):
    found = evaluate.verdict(experiment, side([None] * 40), side([None] * 40))
    assert found["outcome"] == "Insufficient data" and found["blocked"] is True


def test_too_few_phone_samples_is_insufficient_data(store):
    experiment = evaluate.frozen(store, evaluate.design(store, NOW, {**SPEC, "cohort": "phone warm"}))
    found = evaluate.verdict(experiment, side(around(1800), cohort="phone warm"),
                             side(around(1350, 12), cohort="phone warm"))
    assert found["outcome"] == "Insufficient data" and found["blocked"] is True
    assert "12 of 30" in found["why"]


def test_a_noisy_capture_is_inconclusive(experiment):
    found = evaluate.verdict(experiment, side(around(1800), flaky=True), side(around(1350)))
    assert found["outcome"] == "Inconclusive" and found["blocked"] is True


def test_a_decline_after_release_is_worse(experiment):
    found = evaluate.verdict(experiment, side(around(1350)), side(around(1800)))
    assert found["outcome"] == "Worse" and found["blocked"] is True
    assert found["numbers"]["change"] == 450


def test_a_zero_baseline_shows_no_percent(store):
    spec = {**SPEC, "metric": "cut_off_words", "unit": "words", "direction": "higher", "minimum_change": 1}
    experiment = evaluate.frozen(store, evaluate.design(store, NOW, spec))
    found = evaluate.verdict(experiment, side([0] * 40), side([3] * 40))
    assert found["outcome"] == "Improved" and found["numbers"]["percent"] is None
    assert found["numbers"]["change"] == 3 and "%" not in found["why"]


def test_pairs_that_disagree_with_the_median_are_inconclusive(experiment):
    base = [1000] * 19 + [3000] * 21
    candidate = [1200] * 19 + [3200] * 11 + [500] * 10
    found = evaluate.verdict(experiment, side(base), side(candidate))
    assert found["numbers"]["change"] < 0 < found["numbers"]["paired_median"]
    assert found["outcome"] == "Inconclusive"


def test_a_p95_that_went_the_other_way_is_not_promoted_automatically(experiment):
    candidate = around(1350)[:36] + [9000] * 4
    by_hand = evaluate.verdict(experiment, side(around(1800)), side(candidate))
    assert by_hand["outcome"] == "Improved"
    assert any("p95" in line and "other way" in line for line in by_hand["limits"])
    auto = evaluate.verdict(experiment, side(around(1800)), side(candidate), for_auto=True)
    assert auto["outcome"] == "Inconclusive" and auto["blocked"] is True


def test_a_hundred_runs_a_side_is_no_pilot(experiment):
    found = evaluate.verdict(experiment, side(around(1800, 100)), side(around(1350, 100)))
    assert found["outcome"] == "Improved" and not any("pilot" in line for line in found["limits"])


def test_records_are_append_only(store, experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1350)))
    evidence = [{"name": r"C:\Users\someone\runs\timing log (1).json", "hash": "AB" * 32}]
    first = evaluate.record(store, NOW, experiment["id"], "cand-1", found, evidence)
    second = evaluate.record(store, NOW + 60, experiment["id"], "cand-1", found, evidence)
    kept = evaluate.records(store, experiment["id"])
    assert [row["id"] for row in kept] == [second["id"], first["id"]]
    assert all(row["intact"] and row["outcome"] == "Improved" and not row["blocked"] for row in kept)
    assert kept[0]["evidence"] == [{"name": "timing_log__1_.json", "hash": "ab" * 32}]
    assert kept[0]["numbers"]["change"] == -450
    assert evaluate.records(store, "other") == [] and len(evaluate.records(store)) == 2
    with pytest.raises(sqlite3.DatabaseError):
        store.execute("UPDATE evaluations SET outcome='Improved'")
    with pytest.raises(sqlite3.DatabaseError):
        store.execute("DELETE FROM evaluations")


def test_a_record_s_digest_changes_with_any_field(store, experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1350)))
    row = evaluate.record(store, NOW, experiment["id"], "cand-1", found,
                          [{"name": "log.json", "hash": "ab" * 32}])
    assert evaluate.record_digest(row) == row["digest"]
    changes = {"id": 99, "experiment": "x1", "candidate": "cand-2", "outcome": "Worse", "blocked": True,
               "numbers": {}, "limits": [], "evidence": [], "made": NOW + 1}
    for field, value in changes.items():
        assert evaluate.record_digest({**row, field: value}) != row["digest"], field


def test_a_record_needs_a_real_experiment_verdict_and_evidence(store, experiment):
    found = evaluate.verdict(experiment, side(around(1800)), side(around(1350)))
    with pytest.raises(ValueError):
        evaluate.record(store, NOW, "x000", "cand-1", found, [])
    with pytest.raises(ValueError):
        evaluate.record(store, NOW, experiment["id"], "cand-1", {"outcome": "Fixed"}, [])
    with pytest.raises(ValueError):
        evaluate.record(store, NOW, experiment["id"], "cand-1", found, [{"name": "a", "hash": "zz"}])
    assert evaluate.records(store) == []


def test_a_record_can_not_claim_a_blocked_outcome_is_free(store, experiment):
    row = evaluate.record(store, NOW, experiment["id"], "cand-1",
                          {"outcome": "Worse", "blocked": False}, [])
    assert row["blocked"] is True


def test_three_followups_are_planned():
    planned = evaluate.followups(NOW)
    assert [one["check"] for one in planned] == ["next_boot", "active_hours", "real_samples"]
    assert planned[1]["active_hours"] == 24 and planned[2]["samples_a_side"] == 30
    assert all(one["planned"] == NOW for one in planned)


def test_a_model_vote_can_not_overrule_a_failed_check(experiment):
    assert evaluate.review_question() == "What could be broken and what evidence would disprove it?"
    worse = evaluate.verdict(experiment, side(around(1800)), side(around(1350), errors=3))
    votes = [{"reviewer": "model-a", "agrees": True}, {"reviewer": "model-b", "agrees": True}]
    assert evaluate.overruled(worse, votes) == worse
    better = evaluate.verdict(experiment, side(around(1800)), side(around(1350)))
    doubted = evaluate.overruled(better, [{"reviewer": "model-a", "agrees": False}])
    assert doubted["outcome"] == "Improved" and doubted["review"] == {"agree": 0, "disagree": 1}
    assert len(doubted["limits"]) == len(better["limits"]) + 1


def test_the_owner_s_taste_is_kept_apart_from_what_was_measured(store, experiment):
    same = evaluate.verdict(experiment, side(around(1800)), side(around(1790)))
    evaluate.record(store, NOW, experiment["id"], "cand-1", same, [])
    liked = evaluate.preference(store, NOW + 5, experiment["id"], True)
    assert liked["liked"] is True and liked["measured"] == "Equivalent"
    assert "No improvement was measured" in liked["words"]
    assert evaluate.records(store, experiment["id"])[0]["outcome"] == "Equivalent"
    assert store.execute("SELECT experiment, liked FROM preferences").fetchall() == [(experiment["id"], 1)]
    with pytest.raises(ValueError):
        evaluate.preference(store, NOW, experiment["id"], "yes")

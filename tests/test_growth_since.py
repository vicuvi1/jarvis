"""Since you left (plugins/growth/since.py): what the Overview tells the owner since they last said "seen",
from the receipts alone. The real GrowthPlugin.tick with a made-up clock, a disposable checkout and an empty
profile (tests/test_growth_source_watch.py); candidates, verdicts and model attempts are written into the
ledger the way their own modules do. No chat turn, no model, no network."""
import pytest

from plugins.growth import center, evaluate, ledger, planner, reviews, since
from tests.test_growth_source_watch import STABLE, START, at, desk, edit, kinds  # noqa: F401


def told(desk) -> dict:  # noqa: F811
    desk.plugin.watcher.wake = lambda: None  # "Review now" is run by the test's own minute timer, not beside it
    return center.overview(desk.plugin.watcher, desk.clock.now)["since"]


def lines(desk) -> list[str]:  # noqa: F811
    return [line["text"] for line in told(desk)["lines"]]


def seen(desk, upto=None):  # noqa: F811
    shown = told(desk)
    desk.plugin.watcher.page("seen", {"events": shown["upto"] if upto is None else upto, "operation_id": f"seen-{desk.clock.now}-{upto}"})


async def test_the_first_review_is_told_with_its_numbers_and_looking_moves_nothing(desk):  # noqa: F811
    shown = told(desk)
    assert shown["nothing"] is False and shown["cursor"] == 0 and shown["since"] is None
    assert shown["lines"][0]["text"] == "Checked 1 of 1 check in 1 review."
    assert shown["lines"][1]["text"] == "Nothing was changed and nothing was installed."
    assert shown["lines"][2]["text"].startswith("No model was asked. Active ")
    assert shown["lines"][0]["runs"] == [shown["last_run"]] and shown["primary"] is None
    assert ledger.receipt(desk.ctx.store, shown["last_run"])["snapshot"]["kind"] == "review", "the line opens as a receipt"
    assert told(desk)["cursor"] == 0, "looking twice is still the same view"

    seen(desk)
    after = told(desk)
    assert after["nothing"] is True and after["cursor"] == shown["upto"] and after["since"] == desk.clock.now
    assert after["primary"] is None and after["last_run"] == ""


async def test_the_cursor_only_goes_forward_and_never_past_what_exists(desk):  # noqa: F811
    upto = told(desk)["upto"]
    seen(desk, upto + 500)
    assert told(desk)["cursor"] == upto
    seen(desk, 1)
    assert told(desk)["cursor"] == upto
    for wrong in (-1, "3", 2.5, True):
        with pytest.raises(ValueError):
            since.acknowledge(desk.ctx.store, desk.clock.now, wrong)


async def test_a_finding_that_came_and_one_that_went_are_both_told(desk):  # noqa: F811
    seen(desk)
    edit(desk, "one.py", "VALUE = 1  # BUG\n")
    await at(desk, 60)
    await at(desk, 60 + STABLE)
    await at(desk, 120 + STABLE)
    assert lines(desk)[1] == "1 new finding."
    seen(desk)
    edit(desk, "one.py", "VALUE = 1\n")
    await at(desk, 3000)
    await at(desk, 3000 + STABLE)
    await at(desk, 3060 + STABLE)
    shown = told(desk)
    assert shown["lines"][1]["text"] == "1 finding no longer found."
    assert [one["outcome"] for one in shown["outcomes"]] == ["done"], "a review after which a finding is gone is not 'nothing changed'"
    assert shown["lines"][1]["runs"] == [shown["last_run"]]


async def test_a_review_without_news_and_one_that_could_not_finish_are_told_too(desk):  # noqa: F811
    seen(desk)
    desk.plugin.watcher.page("review_now", None)
    await at(desk, 120)
    shown = told(desk)
    assert shown["nothing"] is False and [one["outcome"] for one in shown["outcomes"]] == ["no_change"]
    assert shown["lines"][0]["text"] == "Checked 1 of 1 check in 1 review." and shown["primary"] is None
    seen(desk)

    def broken(scope):
        raise RuntimeError("the check broke")

    real = reviews.sources
    reviews.sources = lambda: [("code", broken)]
    try:
        desk.plugin.watcher.page("review_now", None)
        await at(desk, 300)
    finally:
        reviews.sources = real
    shown = told(desk)
    assert shown["lines"][0]["text"] == "Checked 0 of 1 check in 1 review. 1 could not run: This check failed (RuntimeError)."
    assert shown["primary"]["label"] == "See what could not be checked" and shown["primary"]["run_id"] == shown["last_run"]
    assert [one["outcome"] for one in shown["outcomes"]] == ["incomplete"]


async def test_a_day_without_a_browser_says_which_part_was_skipped(desk):  # noqa: F811
    seen(desk)
    skipped = {"findings": [], "evidence": "runtime", "checked": [
        {"check": "journey.ink_dot", "what": "not walked: no browser could be started here", "reused": False, "state": "skipped"}]}
    real = reviews.sources
    reviews.sources = lambda: [*real(), ("ui", lambda scope: skipped)]
    try:
        desk.plugin.watcher.page("review_now", None)
        await at(desk, 120)
    finally:
        reviews.sources = real
    assert lines(desk)[0] == "Checked 1 of 2 checks in 1 review. 1 could not run: not walked: no browser could be started here."


def a_candidate(desk, outcome_numbers=(1, 0)) -> str:  # noqa: F811
    """A candidate run as the workshop writes it: proposed with one changed file, measured, waiting for the owner."""
    store, now = desk.ctx.store, desk.clock.now
    run_id = ledger.open_run(store, now, "candidate", "other", "b1")
    for kind, add in (("claimed", None), ("inspecting", None), ("proposed", {"files_changed": 1}), ("preparing", None),
                      ("evaluating", None), ("awaiting_approval", None)):
        ledger.append(store, run_id, kind, now, {}, add=add)
    spec = {"target": "stats.py", "defect": "average([]) crashes", "metric": "required tests that fail", "metric_version": 1,
            "direction": "lower", "unit": "tests", "cohort": "container", "minimum_change": 1, "constraints": [],
            "baseline_hash": "b" * 40, "bundle_hash": "t" * 64, "required_tests": ["test_average_of_nothing_is_zero"]}
    experiment = evaluate.design(store, now, spec)
    side = lambda value: {"samples": [value] * 30, "errors": 0, "n": 30, "metric_version": 1, "bundle_hash": "t" * 64,
                          "cohort": "container", "flaky": False}
    verdict = evaluate.verdict(evaluate.frozen(store, experiment), side(outcome_numbers[0]), side(outcome_numbers[1]))
    evaluate.record(store, now + 1, experiment, "c" * 64, verdict, [{"name": "candidate.patch", "hash": "d" * 64}])
    return run_id


async def test_a_measured_change_waits_for_the_owner_and_is_never_called_installed(desk):  # noqa: F811
    seen(desk)
    desk.clock.now += 600
    run_id = a_candidate(desk)
    shown = told(desk)
    assert shown["lines"][1]["text"] == (
        "Changed 1 file in 1 candidate, installed 0. 1 change waits for your decision and is not installed. "
        "Required tests that fail moved from 1 to 0 tests across 30 comparable trials a side (Improved).")
    assert shown["primary"] == {"label": "Decide on the change", "open": "receipt", "run_id": run_id,
                                "why": "A change was measured and waits for you. It is not installed."}
    assert shown["compare"] is True and run_id in shown["lines"][1]["runs"]
    assert shown["lines"][0]["text"] == "No review finished."


async def test_a_candidate_that_got_worse_is_told_as_worse(desk):  # noqa: F811
    seen(desk)
    desk.clock.now += 600
    a_candidate(desk, (0, 1))
    assert "moved from 0 to 1 tests across 30 comparable trials a side (Worse)" in lines(desk)[1]


async def test_tokens_nobody_reported_are_not_zero_and_an_unknown_cost_is_unresolved(desk):  # noqa: F811
    seen(desk)
    store, now = desk.ctx.store, desk.clock.now + 60
    run_id = ledger.open_run(store, now, "review", "all", "b1")
    quiet = ledger.attempt(store, now, run_id, "code_review", "A service", "some/free-model", "api", quota="free", held=0)
    ledger.sent(store, quiet, now)
    ledger.close(store, quiet, now, "settled", usage=None, model="some/free-model", cash=0, charge_source="listed price 0")
    assert lines(desk)[2].startswith("some/free-model reported no token counts (0 of 1 request). Cash $0.00, unresolved $0.00.")

    lost = ledger.attempt(store, now, run_id, "code_review", "A service", "some/paid-model", "api", quota="paid", held=4000)
    ledger.sent(store, lost, now)
    ledger.close(store, lost, now, "unknown")
    told_now = ledger.attempt(store, now, run_id, "code_review", "A service", "some/paid-model", "api", quota="paid", held=0)
    ledger.sent(store, told_now, now)
    ledger.close(store, told_now, now, "settled", usage=ledger.counts({"prompt_tokens": 900, "completion_tokens": 100}),
                 model="some/paid-model", cash=390, charge_source="the service")
    text = lines(desk)[2]
    assert "some/free-model, some/paid-model reported 1,000 tokens, 1 of 3 requests." in text
    assert "Cash $0.00, unresolved $0.00." in text  # $0.000390 and $0.004 round to cents; the amounts themselves:
    cost = ledger.add_up(ledger.attempts(store, "WHERE a.run_id = ?", (run_id,)))
    assert cost["cash_microusd"] == 390 and cost["unresolved_microusd"] == 4000
    local = ledger.attempt(store, now, run_id, "local checks", "This PC", "", "local-rules", quota="none", price="no-model")
    ledger.sent(store, local, now)
    assert "1 of 3 requests" in lines(desk)[2], "the local checks are not a model"


async def test_the_next_check_is_a_real_time_or_none(desk):  # noqa: F811
    store = desk.ctx.store
    assert told(desk)["next_check"] == reviews.state(store)["due"]  # the weekly one
    edit(desk, "one.py", "VALUE = 2\n")
    await at(desk, 60)
    assert told(desk)["next_check"] == START + 60 + STABLE, "ten quiet minutes after the last change"
    desk.plugin.watcher.page("review_auto", False)
    assert told(desk)["next_check"] is None, "with reviews off nothing is scheduled, and that is said"


async def test_three_days_alone(desk):  # noqa: F811
    """72 made-up hours with nobody talking to Jarvis: edits now and then, a finding that comes and goes, a day
    without a browser, a pause, speech in the room. The minute timer fires every five minutes."""
    store, hour = desk.ctx.store, 3600
    seen(desk)
    plan = {2: ("one.py", "VALUE = 2\n"), 9: ("one.py", "VALUE = 2  # BUG\n"), 9 + 1 / 12: ("two.py", "X = 1\n"),
            30: ("one.py", "VALUE = 2\n"), 50: ("three.py", "Y = 1\n")}
    reviews_while_talking = 0
    for step in range(72 * 12 + 1):
        when = step * 300
        for moment in [one for one in plan if abs(one * hour - when) < 1]:
            edit(desk, *plan[moment])
        if when == 20 * hour:
            planner.pause(store, START + when, START + 26 * hour)  # the owner paused Growth for six hours
        if when in (40 * hour, 40 * hour + 300, 40 * hour + 600):
            await desk.ctx.bus.publish("engine", {"type": "status", "value": "listening"})  # somebody is talking
            before = len(kinds(desk))
            await at(desk, when)
            reviews_while_talking += len(kinds(desk)) - before
            await desk.ctx.bus.publish("engine", {"type": "status", "value": "idle"})
            continue
        await at(desk, when)
    ran = kinds(desk)[1:]  # after the fixture's first review
    # hour 2, hour 9 and five minutes later (two edits close together: one review), hour 30, hour 50
    assert ran.count("changed") == 4, ran
    assert set(ran) <= {"changed", "idle", "weekly"} and reviews_while_talking == 0
    jobs = store.execute("SELECT status FROM jobs WHERE type='changed_files'").fetchall()
    assert len(jobs) == 4 and all(status == "done" for (status,) in jobs), "no job twice, none left over after the pause"
    assert desk.ctx.main_db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0, "nothing was charged"
    assert store.execute("SELECT COUNT(*) FROM model_attempts WHERE runner != 'local-rules'").fetchone()[0] == 0
    assert desk.ctx.main_db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0, "and nobody was spoken to"
    assert store.execute("SELECT COUNT(*) FROM notices").fetchone()[0] <= len(ran), "no burst of notices"

    shown = told(desk)
    reviewed = len(shown["lines"][0]["runs"])
    assert reviewed == len(ran) and shown["lines"][0]["text"].startswith(f"Checked {reviewed} of {reviewed} checks in {reviewed} reviews.")
    assert shown["lines"][1]["text"] == "1 new finding and 1 finding no longer found."
    assert shown["lines"][2]["text"].startswith("No model was asked. Active ")
    seen(desk)
    assert told(desk)["nothing"] is True

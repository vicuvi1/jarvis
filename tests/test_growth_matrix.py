"""The coverage matrix and the rule counts (plugins/growth/matrix.py): a database in memory, the time handed in."""
import itertools
import sqlite3

import pytest

from plugins.growth import code_review, matrix, reviews, ui_review

DAY = 86400
START = 1_800_000_000.0


@pytest.fixture
def store():
    made = sqlite3.connect(":memory:", isolation_level=None)
    matrix.create(made)
    matrix.create(made)  # a second start changes nothing
    return made


def ran(name, state="checked"):
    """The `checked` entries of a review in which every check of this challenge ended like this."""
    return [{"check": check, "what": f"what {check} looks at", "reused": state == "reused", "state": state}
            for check in matrix.CHALLENGES[name]["checks"]]


def everything(state="checked"):
    names = dict.fromkeys(check for one in matrix.CHALLENGES.values() for check in one["checks"])
    return [{"check": check, "what": check, "reused": False, "state": state} for check in names]


def row(store, name, now=START):
    return next(one for one in matrix.table(store, now) if one["name"] == name)


WITH_CHECKS = [name for name, one in matrix.CHALLENGES.items() if one["checks"]]
WITHOUT = [name for name, one in matrix.CHALLENGES.items() if not one["checks"]]


# The challenges themselves


def test_the_eleven_areas_are_there_with_a_weight_and_a_rhythm():
    assert list(matrix.CHALLENGES) == ["first_use", "provider_setup", "voice_start", "phone_call_recovery", "accessibility",
                                       "offline_use", "task_approvals", "update_rollback", "cost", "memory", "runtime_performance"]
    for one in matrix.CHALLENGES.values():
        assert one["title"] and one["weight"] in (1, 2, 3) and one["every"] == matrix.EVERY[one["weight"]]
    assert matrix.EVERY[3] < matrix.EVERY[2] < matrix.EVERY[1], "the important ones come round more often"


def test_every_check_named_here_really_exists():
    real = {rule["id"]: rule["area"] for rule in code_review.RULES} | {one["id"]: one["area"] for one in ui_review.JOURNEYS}
    for name, challenge in matrix.CHALLENGES.items():
        for check in challenge["checks"]:
            assert check in real, f"{name}: no check is called {check} any more"
        area = matrix.area_for(name)
        assert area == "all" or area in reviews.AREAS
        assert all(area in ("all", real[check]) for check in challenge["checks"]), f"a review of “{area}” doesn't run all of {name}"
        ids = [rule["id"] for rule in code_review.RULES]
        for start in challenge["rules"]:
            assert challenge["checks"], f"{name} counts findings but has no check"
            assert start.endswith(".") and (start == "screen." or any(one.startswith(start) for one in ids)
                                            or start in ("voice.", "phone.")), start


def test_a_check_ends_as_the_reviews_say_it_did():
    for entry in ({"state": "skipped"}, {"state": "build", "reused": True}, {"reused": True}, {"reused": False},
                  {"state": "nonsense", "reused": False}, {"state": "failed"}, {"state": "incomplete"}):
        assert matrix.state_of(entry) == reviews.state_of(entry)
    assert set(matrix.GOOD) < set(reviews.STATES)


def test_area_for_an_unknown_challenge_is_refused():
    assert matrix.area_for("voice_start") == "voice"
    with pytest.raises(ValueError):
        matrix.area_for("coffee")


# record and table


def test_an_empty_matrix_says_never_and_no_check(store):
    rows = matrix.table(store, START)
    assert [one["name"] for one in rows] == list(matrix.CHALLENGES)
    assert set(rows[0]) == {"name", "title", "weight", "state", "last_run", "last_pass", "skipped_why", "next", "overdue", "words"}
    for one in rows:
        if one["name"] in WITHOUT:
            assert (one["state"], one["next"], one["overdue"], one["words"]) == ("no_check", None, False, matrix.NO_CHECK)
        else:
            assert (one["state"], one["next"], one["overdue"], one["last_run"]) == ("never", START, True, None)
    assert matrix.words(store, START) == "0 of 11 areas checked in the last week; 5 were never looked at; 6 have no check yet."


def test_a_clean_run_passes(store):
    assert matrix.record(store, START, "b1", ran("voice_start")) == ["voice_start"]
    one = row(store, "voice_start", START + 60)
    assert (one["state"], one["last_run"], one["last_pass"], one["skipped_why"]) == ("passed", START, START, "")
    assert one["next"] == START + DAY and not one["overdue"]
    assert row(store, "voice_start", START + DAY)["overdue"]
    assert store.execute("SELECT runs, passes, build FROM matrix WHERE challenge='voice_start'").fetchone() == (1, 1, "b1")


def test_reused_and_build_evidence_count_as_looked_at(store):
    matrix.record(store, START, "b1", ran("voice_start", "reused"))
    assert row(store, "voice_start")["state"] == "passed"
    matrix.record(store, START + 1, "b1", ran("phone_call_recovery", "build"))
    assert row(store, "phone_call_recovery")["state"] == "passed"
    matrix.record(store, START + 2, "b1", [{"check": "timing.first_sound_as_answer", "what": "x", "reused": True}])
    assert row(store, "runtime_performance")["state"] == "passed", "an entry without a state was looked at"


def test_a_finding_in_it_is_a_run_without_a_pass(store):
    matrix.record(store, START, "b1", ran("voice_start"))
    matrix.record(store, START + DAY, "b2", ran("voice_start"), [{"rule": "voice.mic.no_next_step", "confidence": "verified"}])
    one = row(store, "voice_start", START + DAY)
    assert (one["state"], one["last_run"], one["last_pass"]) == ("found", START + DAY, START), "the last pass stays the older one"
    assert one["words"] == "Checked, something found"
    assert store.execute("SELECT runs, passes, build FROM matrix WHERE challenge='voice_start'").fetchone() == (2, 1, "b2")


def test_findings_count_only_where_they_belong(store):
    found = ["calls.callback.without_owner", {"rule": "screen.sideways_scroll", "confidence": "verified"},
             {"rule": "growth.models.far_from_status", "confidence": "opinion"}, {"rule": "voice.route.words_differ", "confidence": "opinion"}]
    assert matrix.record(store, START, "b1", everything(), found) == WITH_CHECKS
    states = {name: row(store, name)["state"] for name in WITH_CHECKS}
    assert states == {"provider_setup": "passed", "voice_start": "passed", "phone_call_recovery": "found",
                      "accessibility": "found", "runtime_performance": "passed"}, "an opinion is no issue"


def test_the_reason_a_check_was_skipped_is_kept(store):
    checked = ran("phone_call_recovery")
    checked[1] |= {"state": "skipped", "what": "not walked: this app has no browser to drive"}
    matrix.record(store, START, "b1", checked)
    one = row(store, "phone_call_recovery")
    assert (one["state"], one["last_run"], one["last_pass"]) == ("skipped", START, None)
    assert one["skipped_why"] == "not walked: this app has no browser to drive" and one["skipped_why"] in one["words"]
    matrix.record(store, START + DAY, "b1", ran("phone_call_recovery", "failed")[:1] + ran("phone_call_recovery", "incomplete")[1:])
    assert row(store, "phone_call_recovery")["skipped_why"].startswith("what calls.callback"), "the first one that didn't run"
    matrix.record(store, START + 2 * DAY, "b1", ran("phone_call_recovery"))
    one = row(store, "phone_call_recovery")
    assert (one["state"], one["skipped_why"], one["last_pass"]) == ("passed", "", START + 2 * DAY)


def test_a_review_of_another_area_does_not_do_the_challenge(store):
    assert matrix.record(store, START, "b1", ran("voice_start")) == ["voice_start"]
    assert row(store, "accessibility")["state"] == "never", "one of its four journeys is not the challenge"
    assert matrix.record(store, START, "b1", ran("accessibility")) == ["voice_start", "accessibility"]
    assert matrix.record(store, START, "b1", []) == []
    assert matrix.record(store, START, "b1", [{"source": "code", "expected": 5, "checked": 5}, "nonsense", None]) == [], \
        "the per-source numbers name no check"


def test_a_challenge_without_checks_is_never_reported_as_checked(store):
    matrix.record(store, START, "b1", everything(), ["cost.anything", "memory.anything"])
    for name in WITHOUT:
        one = row(store, name)
        assert (one["state"], one["last_run"], one["last_pass"], one["overdue"]) == ("no_check", None, None, False)
    assert store.execute("SELECT COUNT(*) FROM matrix").fetchone()[0] == len(WITH_CHECKS)
    store.execute("INSERT INTO matrix (challenge, last_run, last_pass, last_state) VALUES ('cost', ?, ?, 'passed')", (START, START))
    assert row(store, "cost")["state"] == "no_check", "even a row that got there some other way"


# next_due


def test_what_never_ran_comes_first_the_heaviest_first(store):
    due = matrix.next_due(store, START)
    assert (due["name"], due["area"], due["state"]) == ("voice_start", "voice", "never")
    matrix.record(store, START, "b1", ran("voice_start"))
    assert matrix.next_due(store, START)["name"] == "phone_call_recovery"
    matrix.record(store, START, "b1", ran("phone_call_recovery"))
    assert matrix.next_due(store, START)["name"] == "provider_setup", "equal weights go by their order"


def test_nothing_is_due_right_after_everything_ran(store):
    matrix.record(store, START, "b1", everything())
    assert matrix.next_due(store, START + DAY - 1) is None
    assert matrix.next_due(store, START + DAY)["name"] == "voice_start"
    assert matrix.next_due(store, START + 3 * DAY)["name"] == "voice_start", "3 x 3 days beats 2 x 3 days"


def test_a_long_gap_beats_a_higher_weight(store):
    matrix.record(store, START, "b1", ran("provider_setup"))
    matrix.record(store, START + 8 * DAY, "b1", everything()[2:])  # everything but provider setup's two rules
    assert row(store, "provider_setup", START + 9 * DAY)["last_run"] == START
    assert matrix.next_due(store, START + 9 * DAY)["name"] == "provider_setup", "2 x 9 days against 3 x 1 day"


def test_a_time_from_a_wrong_clock_does_not_block_a_challenge_for_good(store):
    matrix.record(store, START + 400 * DAY, "b1", everything())
    assert matrix.next_due(store, START) is not None
    matrix.record(store, START + 3600, "b1", everything())
    assert matrix.next_due(store, START) is None, "an hour ahead only waits"


def test_over_a_month_nothing_starves_and_the_important_ones_come_more_often(store):
    done = []
    for day in range(30):
        due = matrix.next_due(store, START + day * DAY)
        assert due is not None and due["name"] in WITH_CHECKS
        matrix.record(store, START + day * DAY, "b1", ran(due["name"]))
        done.append(due["name"])
    assert done[:5] == ["voice_start", "phone_call_recovery", "provider_setup", "accessibility", "runtime_performance"]
    assert all(done.count(name) for name in WITH_CHECKS), done
    runs = dict(store.execute("SELECT challenge, runs FROM matrix"))  # the journeys of accessibility also do voice start
    for heavy in ("voice_start", "phone_call_recovery"):
        for light in ("provider_setup", "accessibility", "runtime_performance"):
            assert runs[heavy] > runs[light], runs
    for name in WITH_CHECKS:
        days = [day for day, one in enumerate(done) if one == name]
        assert max(later - earlier for earlier, later in itertools.pairwise(days)) <= 8, f"{name} waited too long: {days}"
    assert not set(done) & set(WITHOUT)


def test_the_sentence_counts_each_kind_once(store):
    matrix.record(store, START, "b1", ran("voice_start"))
    matrix.record(store, START, "b1", ran("provider_setup"), ["settings.search.misses_action"])
    matrix.record(store, START, "b1", ran("runtime_performance", "skipped"))
    assert matrix.words(store, START + DAY) == ("2 of 11 areas checked in the last week; 1 could not be checked; "
                                                "2 were never looked at; 6 have no check yet.")
    assert matrix.words(store, START + 8 * DAY) == ("0 of 11 areas checked in the last week; 2 not for more than a week; "
                                                    "1 could not be checked; 2 were never looked at; 6 have no check yet.")
    matrix.record(store, START + 8 * DAY, "b1", everything())
    assert matrix.words(store, START + 8 * DAY) == "5 of 11 areas checked in the last week; 6 have no check yet."


# The rules


def test_a_rule_nobody_saw_has_zeros(store):
    assert matrix.rule_score(store, "settings.search.misses_action") == {
        "shown": 0, "adopted": 0, "dismissed": 0, "fixed": 0, "noisy": False, "why": "Nothing of it was shown yet."}
    assert matrix.noisy(store) == set() and matrix.rules_table(store) == []
    assert matrix.rank_penalty(store, "settings.search.misses_action") == 0


def test_shown_counts_once_per_finding(store):
    assert matrix.rule_event(store, START, "screen.sideways_scroll", "shown", "f1") is True
    assert matrix.rule_event(store, START + 1, "screen.sideways_scroll", "shown", "f1") is False
    assert matrix.rule_event(store, START + 2, "screen.sideways_scroll", "shown", "f2") is True
    score = matrix.rule_score(store, "screen.sideways_scroll")
    assert score["shown"] == 2 and score["why"] == "2 suggestions shown, none used or turned down yet."
    assert matrix.rules_table(store)[0]["last"] == START + 2
    for _ in range(2):  # each of the other three once per finding too
        matrix.rule_event(store, START + 3, "screen.sideways_scroll", "dismissed", "f1")
        matrix.rule_event(store, START + 3, "screen.sideways_scroll", "adopted", "f2")
        matrix.rule_event(store, START + 3, "screen.sideways_scroll", "fixed", "f2")
    score = matrix.rule_score(store, "screen.sideways_scroll")
    assert (score["shown"], score["adopted"], score["dismissed"], score["fixed"]) == (2, 1, 1, 1)
    matrix.rule_event(store, START + 4, "screen.sideways_scroll", "shown")
    matrix.rule_event(store, START + 4, "screen.sideways_scroll", "shown")
    assert matrix.rule_score(store, "screen.sideways_scroll")["shown"] == 4, "without a fingerprint every call counts"


def count(store, rule, shown=0, adopted=0, dismissed=0, fixed=0):
    for what, times in (("shown", shown), ("adopted", adopted), ("dismissed", dismissed), ("fixed", fixed)):
        for _ in range(times):
            matrix.rule_event(store, START, rule, what)


@pytest.mark.parametrize(("adopted", "dismissed", "fixed", "noisy"), [
    (0, 2, 0, False),  # two "Never" are not enough
    (0, 3, 0, True),
    (1, 3, 0, True),   # 3 >= 2 x 1
    (1, 3, 1, False),  # 3 < 2 x 2
    (1, 4, 1, True),
    (2, 5, 1, False),
    (3, 6, 0, True),
    (0, 0, 9, False),
])
def test_noisy_starts_at_three_and_twice_as_many_as_were_used(store, adopted, dismissed, fixed, noisy):
    count(store, "a.rule", shown=adopted + dismissed + fixed, adopted=adopted, dismissed=dismissed, fixed=fixed)
    assert matrix.rule_score(store, "a.rule")["noisy"] is noisy
    assert matrix.rank_penalty(store, "a.rule") == int(noisy)
    assert matrix.noisy(store) == ({"a.rule"} if noisy else set())


def test_the_reason_is_a_plain_sentence(store):
    count(store, "loud.rule", shown=5, dismissed=4, adopted=1)
    assert matrix.rule_score(store, "loud.rule")["why"] == "You said Never to 4 of its 5 suggestions."
    count(store, "good.rule", shown=5, adopted=2, fixed=1, dismissed=1)
    assert matrix.rule_score(store, "good.rule")["why"] == "You used 3 of its 5 suggestions and said Never to 1."
    count(store, "one.rule", shown=1)
    assert matrix.rule_score(store, "one.rule")["why"] == "1 suggestion shown, none used or turned down yet."
    count(store, "unshown.rule", dismissed=3)
    assert matrix.rule_score(store, "unshown.rule")["why"] == "You said Never to 3 of its 3 suggestions.", "never more than it has"


def test_the_noisy_ones_lead_the_table_and_nothing_is_removed(store):
    count(store, "b.fine", shown=6, adopted=3, dismissed=2)
    count(store, "c.loud", shown=4, dismissed=3)
    count(store, "a.quiet", shown=1)
    count(store, "d.louder", shown=9, dismissed=7, fixed=1)
    listed = matrix.rules_table(store)
    assert [one["rule"] for one in listed] == ["d.louder", "c.loud", "b.fine", "a.quiet"]
    assert set(listed[0]) == {"rule", "shown", "adopted", "dismissed", "fixed", "noisy", "why", "last"}
    assert matrix.noisy(store) == {"c.loud", "d.louder"}
    assert [matrix.rank_penalty(store, one["rule"]) for one in listed] == [1, 1, 0, 0]
    count(store, "c.loud", adopted=2)
    assert matrix.noisy(store) == {"d.louder"}, "a rule that gets used again is no longer noisy"


@pytest.mark.parametrize(("rule", "what"), [("a.rule", "liked"), ("a.rule", ""), ("a.rule", "SHOWN"), ("a.rule", "last"),
                                            ("", "shown"), ("  ", "shown"), (None, "shown"), (7, "dismissed")])
def test_bad_input_is_refused_and_counts_nothing(store, rule, what):
    with pytest.raises(ValueError):
        matrix.rule_event(store, START, rule, what, "f1")
    assert matrix.rules_table(store) == []
    assert store.execute("SELECT COUNT(*) FROM rule_counted").fetchone()[0] == 0

"""Growth's planner: what is due, once, and a queue whose jobs are never done twice. The clock is pretended."""
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from core.db import open_shared
from plugins.growth import planner, reviews

BUCHAREST = ZoneInfo("Europe/Bucharest")
ALL_SIX = list(planner.ORDER)


def at(year, month, day, hour=0, minute=0) -> float:
    return datetime(year, month, day, hour, minute, tzinfo=BUCHAREST).timestamp()


NOON = at(2026, 6, 10, 12)  # a Wednesday


def ready(now, **changed) -> dict:
    """A PC where everything may run: plugged in, idle, online, with room, changed files and new evidence."""
    return {"source_digest": "d1", "digest_since": now - 3600, "idle_secs": 3600, "on_ac": True, "mic": False,
            "call": False, "locked": False, "online": True, "cpu": 5, "free_memory_mb": 8000,
            "free_disk_mb": 50000, "new_evidence": True, "coverage": {"voice": None, "phone": 5.0},
            "private": False, "paused_until": None, "stopped": False, "active_ms_today": 0} | changed


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(reviews, "ZONE", BUCHAREST)
    store = open_shared(tmp_path / "growth.db")
    planner.create(store)
    return store


def queue_due(store, now, facts) -> list:
    return [planner.enqueue(store, now, job) for job in planner.due(store, now, facts)]


def work_off(store, now, outcome="done", active_ms=1000) -> int:
    done = 0
    while taken := planner.claim(store, "worker", now):
        assert planner.finish(store, taken["job"]["id"], taken["fence"], now, outcome, active_ms, {"ok": True})
        done += 1
    return done


def rows(store, where="1") -> list:
    return store.execute(f"SELECT type, period, status, created FROM jobs WHERE {where} ORDER BY id").fetchall()


def extra(store, now, source, kind="candidate") -> dict:
    return planner.enqueue(store, now, {"type": kind, "source": source})


def test_the_rules_start_with_the_defaults_and_are_checked_when_changed(store):
    assert planner.rules(store) == planner.RULES
    assert (planner.RULES["digest_stable_mins"], planner.RULES["idle_mins"], planner.RULES["job_mins"]) == (10, 15, 10)
    assert (planner.RULES["active_jobs"], planner.RULES["external_calls"], planner.RULES["active_mins_day"]) == (1, 1, 30)
    assert (planner.RULES["artifact_mb"], planner.RULES["worker_memory_mb"]) == (1024, 2048)
    assert planner.revision(store) == 1
    assert planner.set_rules(store, {"idle_mins": 20})["idle_mins"] == 20
    assert planner.revision(store) == 2
    planner.set_rules(store, {"idle_mins": 20})
    assert planner.revision(store) == 2
    for bad in ({"idle_mins": 0}, {"idle_mins": "15"}, {"idle_mins": True}, {"nothing": 1}, {"active_jobs": 9}):
        with pytest.raises(ValueError):
            planner.set_rules(store, bad)
    planner.create(store)
    assert planner.rules(store)["idle_mins"] == 20


def test_each_rule_asks_once_for_its_period(store):
    facts = ready(NOON)
    first = planner.due(store, NOON, facts)
    assert [job["type"] for job in first] == ALL_SIX
    assert all(job["why"] and job["key"] for job in first)
    assert next(job for job in first if job["type"] == "coverage")["target"] == "voice"
    assert all(not job["reused"] for job in queue_due(store, NOON, facts))
    assert planner.due(store, NOON + 60, facts) == []
    assert work_off(store, NOON + 120) == 6
    assert planner.due(store, NOON + 180, facts) == []
    assert planner.due(store, NOON + 2 * 3600, facts) == []
    other = planner.due(store, NOON + 2 * 3600, facts | {"evidence_digest": "e2"})
    assert [job["type"] for job in other] == ["exploration"]
    changed = planner.due(store, NOON + 2 * 3600, facts | {"source_digest": "d2", "digest_since": NOON + 3600})
    assert [job["type"] for job in changed] == ["changed_files", "quick_check", "exploration"]
    tomorrow = planner.due(store, at(2026, 6, 11, 0, 5), facts)
    assert [job["type"] for job in tomorrow] == ["coverage", "watchlist", "quick_check"]


def test_changed_files_wait_until_they_stayed_the_same_for_ten_minutes(store):
    facts = ready(NOON, digest_since=NOON - 300, new_evidence=False, idle_secs=3600)
    assert "changed_files" not in [job["type"] for job in planner.due(store, NOON, facts)]
    assert "changed_files" in [job["type"] for job in planner.due(store, NOON + 300, facts)]
    assert "quick_check" not in [job["type"] for job in planner.due(store, NOON, facts | {"idle_secs": 600})]
    assert "exploration" not in [job["type"] for job in planner.due(store, NOON, facts)]
    assert "coverage" not in [job["type"] for job in planner.due(store, NOON, facts | {"coverage": {}})]


@pytest.mark.parametrize("worker", [True, False])
def test_a_day_of_minutes_with_the_same_facts_adds_nothing_twice(store, worker):
    start = at(2026, 6, 10)
    facts = ready(start)
    for minute in range(1440):
        now = start + minute * 60
        queue_due(store, now, facts)
        if worker:
            work_off(store, now)
    assert sorted(kind for kind, *_ in rows(store)) == sorted(ALL_SIX)
    assert planner.counts(store)["done" if worker else "queued"] == 6


def test_two_watchers_never_get_the_same_job(store, tmp_path):
    first, second = extra(store, NOON, "a"), extra(store, NOON, "b")
    one = planner.claim(store, "one", NOON)
    assert one["job"]["id"] == first["id"] and one["fence"] == 1
    assert planner.claim(store, "two", NOON) is None
    planner.set_rules(store, {"active_jobs": 2})
    two = planner.claim(store, "two", NOON)
    assert two["job"]["id"] == second["id"]
    assert planner.claim(store, "three", NOON) is None
    for taken in (one, two):
        assert planner.finish(store, taken["job"]["id"], taken["fence"], NOON, "done", 0)

    extra(store, NOON, "c")
    start, got = threading.Barrier(2), []

    def watcher(name):
        mine = open_shared(tmp_path / "growth.db")
        start.wait()
        got.append(planner.claim(mine, name, NOON + 1))

    threads = [threading.Thread(target=watcher, args=(name,)) for name in ("left", "right")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len([taken for taken in got if taken]) == 1


def test_a_lease_that_ran_out_goes_back_and_the_old_fence_is_refused(store):
    queued = extra(store, NOON, "a")
    old = planner.claim(store, "crashed", NOON, lease=120)
    assert planner.checkpoint(store, queued["id"], old["fence"], "network", {"step": 2}, NOON + 10)
    assert planner.expire(store, NOON + 60) == []
    back = planner.expire(store, NOON + 121)
    assert [(job["status"], job["attempt"], job["reason"]) for job in back] == [("queued", 1, "interrupted")]
    assert back[0]["checkpoint"] == {"step": 2} and back[0]["stage"] == "network"

    assert not planner.current(store, queued["id"], old["fence"])
    new = planner.claim(store, "other", NOON + 130)
    assert new["fence"] == old["fence"] + 1 and new["job"]["id"] == queued["id"]
    assert planner.current(store, queued["id"], new["fence"])
    assert not planner.current(store, queued["id"], old["fence"])
    assert not planner.heartbeat(store, queued["id"], old["fence"], NOON + 140)
    assert not planner.checkpoint(store, queued["id"], old["fence"], "write", {"step": 9}, NOON + 140)
    assert not planner.finish(store, queued["id"], old["fence"], NOON + 140, "done", 500, {"late": True})
    before = planner.one(store, queued["id"])
    assert planner.late(store, queued["id"], old["fence"], NOON + 141, "it cost 2 cents")
    assert planner.one(store, queued["id"]) == before
    assert before["status"] == "claimed" and before["checkpoint"] == {"step": 2}
    assert planner.late_notes(store, queued["id"]) == [{"fence": 1, "ts": NOON + 141, "note": "it cost 2 cents"}]
    assert planner.finish(store, queued["id"], new["fence"], NOON + 150, "no_change", 700, {"same": True})
    done = planner.one(store, queued["id"])
    assert (done["status"], done["result"], done["owner"]) == ("no_change", {"same": True}, None)


def test_three_attempts_and_the_job_has_failed(store):
    queued = extra(store, NOON, "a")
    now = NOON
    for attempt in (1, 2, 3):
        assert planner.claim(store, "weak", now, lease=60)["fence"] == attempt
        now += 61
        assert planner.expire(store, now)[0]["attempt"] == attempt
    failed = planner.one(store, queued["id"])
    assert (failed["status"], failed["outcome"]) == ("failed", "failed")
    assert planner.claim(store, "weak", now) is None


def test_a_heartbeat_only_extends_the_lease_and_never_past_the_longest_job(store):
    queued = extra(store, NOON, "a")
    taken = planner.claim(store, "worker", NOON, lease=120)
    before = planner.one(store, queued["id"])
    assert planner.heartbeat(store, queued["id"], taken["fence"], NOON + 100)
    after = planner.one(store, queued["id"])
    assert after["lease_until"] == NOON + 220
    assert {**after, "lease_until": 0} == {**before, "lease_until": 0}
    assert planner.heartbeat(store, queued["id"], taken["fence"], NOON + 590)
    assert planner.one(store, queued["id"])["lease_until"] == NOON + 600
    assert not planner.heartbeat(store, queued["id"], taken["fence"], NOON + 601)
    assert planner.expire(store, NOON + 601)[0]["reason"] == "took longer than 10 minutes"


def test_a_checkpoint_is_small_plain_and_before_a_known_stage(store):
    queued = extra(store, NOON, "a")
    fence = planner.claim(store, "worker", NOON)["fence"]
    assert planner.STAGES == ("network", "process", "write", "activation")
    for stage in planner.STAGES:
        assert planner.checkpoint(store, queued["id"], fence, stage, {"at": stage}, NOON + 1)
    assert planner.one(store, queued["id"])["checkpoint"] == {"at": "activation"}
    for stage, data in (("lunch", {}), ("write", {"x": "y" * 5000}), ("write", {1, 2})):
        with pytest.raises(ValueError):
            planner.checkpoint(store, queued["id"], fence, stage, data, NOON + 2)
    with pytest.raises(ValueError):
        planner.finish(store, queued["id"], fence, NOON + 3, "great", 0)
    with pytest.raises(ValueError):
        planner.finish(store, queued["id"], fence, NOON + 3, "done", -1)


def test_a_deferred_job_waits_a_few_minutes_and_keeps_its_place(store):
    queued = extra(store, NOON, "a")
    fence = planner.claim(store, "worker", NOON)["fence"]
    assert planner.finish(store, queued["id"], fence, NOON + 5, "deferred", 100, {"why": "The service is busy"})
    waiting = planner.one(store, queued["id"])
    assert (waiting["status"], waiting["reason"], waiting["next_due_utc"]) == (
        "queued", "The service is busy", NOON + 5 + planner.RETRY_SECS)
    assert planner.claim(store, "worker", NOON + 60) is None
    assert planner.claim(store, "worker", NOON + 5 + planner.RETRY_SECS)["fence"] == fence + 1


def test_eight_missed_nights_are_one_catch_up(store):
    facts = ready(NOON)
    queue_due(store, NOON, facts)
    later = NOON + 8 * 86400
    missed = {one["type"]: one["missed"] for one in planner.catch_up(store, later, ready(later, source_digest="d9"))}
    assert missed == {"quick_check": 1, "coverage": 1, "deep": 1, "watchlist": 1, "exploration": 1}
    queue_due(store, later, ready(later, source_digest="d9"))
    queued = [kind for kind, _, status, _ in rows(store) if status == "queued"]
    assert sorted(queued) == sorted([*ALL_SIX, "changed_files"])  # the old digest's review and the new one's
    today = [period for kind, period, status, _ in rows(store) if kind == "coverage" and status == "queued"]
    assert today == ["2026-06-18"]
    assert planner.catch_up(store, later + 60) == []


def test_eight_waiting_days_of_one_type_become_one_job(store):
    for day in range(1, 9):
        planner.enqueue(store, at(2026, 6, day, 9), {"type": "coverage", "source": f"d{day}"})
    assert planner.catch_up(store, at(2026, 6, 20, 9)) == [{"type": "coverage", "missed": 8, "period": "2026-06-20"}]
    assert [(period, status) for _, period, status, _ in rows(store, "status='queued'")] == [("2026-06-20", "queued")]
    assert planner.counts(store)["expired"] == 7
    assert "coverage" not in [job["type"] for job in planner.due(store, at(2026, 6, 20, 9), ready(at(2026, 6, 20, 9)))]


def test_done_work_and_many_days_asleep_ask_once(store):
    facts = ready(NOON)
    queue_due(store, NOON, facts)
    work_off(store, NOON)
    later = NOON + 8 * 86400
    assert planner.catch_up(store, later) == []
    assert [job["type"] for job in planner.due(store, later, facts)] == ["deep", "coverage", "watchlist", "quick_check"]


@pytest.mark.parametrize("saturday, sunday", [((2026, 3, 28), (2026, 3, 29)), ((2026, 10, 24), (2026, 10, 25))])
def test_the_days_the_clock_changes_have_one_weekly_job(store, saturday, sunday):
    now, end = at(*saturday), at(sunday[0], sunday[1], sunday[2] + 1, 23, 55)
    facts = ready(now)
    while now <= end:
        queue_due(store, now, facts)
        work_off(store, now)
        now += 300
    deep = [created for kind, _, _, created in rows(store) if kind == "deep"]
    assert deep == [at(*saturday), at(*sunday, 10)]
    for daily in ("coverage", "watchlist", "quick_check"):
        assert len([1 for kind, *_ in rows(store) if kind == daily]) == 3
    assert len([1 for kind, *_ in rows(store) if kind == "exploration"]) == 1


def test_a_clock_that_went_back_never_does_the_work_again(store):
    facts = ready(NOON)
    queue_due(store, NOON, facts)
    work_off(store, NOON)
    for earlier in (NOON - 3600, NOON - 3 * 86400):
        assert planner.due(store, earlier, ready(earlier)) == []
    waiting = extra(store, NOON, "a")
    assert planner.claim(store, "worker", NOON - 3600) is None
    assert planner.claim(store, "worker", NOON)["job"]["id"] == waiting["id"]


def test_pause_until_tomorrow_holds_new_work_and_lets_a_running_job_end(store):
    running, waiting = extra(store, NOON, "a"), extra(store, NOON, "b")
    fence = planner.claim(store, "worker", NOON)["fence"]
    assert planner.tomorrow(NOON) == at(2026, 6, 11)
    planner.pause(store, NOON, planner.tomorrow(NOON))
    assert planner.blocked(store, NOON + 60, ready(NOON), "quick_check") == "Paused until tomorrow"
    assert planner.due(store, NOON + 60, ready(NOON)) == []
    assert planner.checkpoint(store, running["id"], fence, "write", {"n": 1}, NOON + 60)
    assert planner.finish(store, running["id"], fence, NOON + 90, "done", 0)
    assert planner.claim(store, "worker", NOON + 120) is None
    coming = planner.next_due(store, NOON + 120, ready(NOON))
    assert at(2026, 6, 11) <= coming["at"] < at(2026, 6, 11) + 300
    assert planner.blocked(store, at(2026, 6, 11), ready(NOON), "quick_check") == ""
    assert planner.claim(store, "worker", at(2026, 6, 11))["job"]["id"] == waiting["id"]
    with pytest.raises(ValueError):
        planner.pause(store, NOON, NOON - 1)
    planner.pause(store, NOON, None)
    assert planner.blocked(store, at(2026, 7, 1), ready(NOON), "coverage") == "Paused"
    planner.resume(store)
    assert planner.blocked(store, NOON, ready(NOON), "coverage") == ""
    assert planner.blocked(store, NOON, ready(NOON, paused_until=NOON + 600), "coverage") == "Paused until 12:10"


@pytest.mark.parametrize("control", ["stop", "private"])
def test_stop_and_private_cancel_what_waits_and_hand_back_what_runs(store, control):
    running = extra(store, NOON, "a")
    extra(store, NOON, "b")
    extra(store, NOON, "c")
    fence = planner.claim(store, "worker", NOON)["fence"]
    to_kill = planner.stop(store, NOON + 1) if control == "stop" else planner.private_on(store, NOON + 1)
    assert [job["id"] for job in to_kill] == [running["id"]]
    assert (planner.counts(store)["queued"], planner.counts(store)["cancelled"]) == (0, 2)
    assert planner.finish(store, running["id"], fence, NOON + 2, "cancelled", 0)
    facts = ready(NOON, private=control == "private")
    assert planner.blocked(store, NOON + 3, facts, "coverage") == ("Stopped" if control == "stop" else "Paused in Private")
    assert planner.due(store, NOON + 3, facts) == []
    assert planner.next_due(store, NOON + 3, facts)["at"] is None
    again = extra(store, NOON + 4, "b")
    assert not again["reused"]
    if control == "stop":
        assert planner.claim(store, "worker", NOON + 5) is None
        planner.resume(store)
    assert planner.claim(store, "worker", NOON + 6)["job"]["id"] == again["id"]


@pytest.mark.parametrize("changed, kind, reason", [
    ({"on_ac": False}, "changed_files", "Waiting for AC power"),
    ({"on_ac": None}, "deep", "Waiting for AC power"),
    ({"on_ac": False}, "candidate", "Waiting for AC power"),
    ({"on_ac": False}, "quick_check", ""),
    ({"mic": True}, "deep", "The microphone is in use"),
    ({"call": True}, "visual", "A call is in progress"),
    ({"idle_secs": 30}, "changed_files", "Waiting for idle"),
    ({"cpu": 95}, "deep", "The PC is busy"),
    ({"free_memory_mb": 1000}, "candidate", "Not enough free memory: 2 GB needed"),
    ({"free_disk_mb": 100}, "deep", "Not enough free disk space: 1 GB needed"),
    ({"locked": True}, "visual", "Waiting for the PC to be unlocked"),
    ({"locked": True}, "deep", ""),
    ({"locked": True}, "coverage", ""),
    ({"online": False}, "watchlist", "Waiting for the internet"),
    ({"online": False}, "exploration", "Waiting for the internet"),
    ({"online": False}, "coverage", ""),
    ({"stopped": True}, "coverage", "Stopped"),
    ({}, "deep", ""),
])
def test_a_job_that_can_not_start_says_what_is_missing(store, changed, kind, reason):
    assert planner.blocked(store, NOON, ready(NOON, **changed), kind) == reason


def test_on_battery_the_heavy_jobs_wait_and_the_light_ones_go_on(store):
    facts = ready(NOON, on_ac=False)
    assert [job["type"] for job in planner.due(store, NOON, facts)] == ["coverage", "watchlist", "quick_check", "exploration"]
    waits = planner.held(store, NOON, facts)
    assert [(one["type"], one["why"]) for one in waits] == [
        ("changed_files", "Waiting for AC power"), ("deep", "Waiting for AC power")]
    with pytest.raises(ValueError):
        planner.blocked(store, NOON, facts, "holiday")
    with pytest.raises(ValueError):
        planner.due(store, NOON, None)
    assert planner.blocked(store, NOON, {}, "deep") == "Waiting for AC power"


def test_thirty_active_minutes_a_day(store):
    queued = extra(store, NOON, "a")
    fence = planner.claim(store, "worker", NOON)["fence"]
    assert planner.active_today(store, NOON + 30) == 30000
    assert planner.finish(store, queued["id"], fence, NOON + 60, "done", 30 * 60000)
    assert planner.active_today(store, NOON + 61) == 30 * 60000
    assert planner.blocked(store, NOON + 61, ready(NOON), "quick_check") == "Today's 30 active minutes are used"
    assert planner.due(store, NOON + 61, ready(NOON)) == []
    assert planner.active_today(store, at(2026, 6, 11, 0, 1)) == 0
    assert planner.blocked(store, at(2026, 6, 11, 0, 1), ready(NOON), "quick_check") == ""
    told = ready(NOON, active_ms_today=31 * 60000)
    assert planner.blocked(store, at(2026, 6, 11, 0, 1), told, "coverage") == "Today's 30 active minutes are used"


def test_quiet_hours_for_reviews_and_for_sound_are_two_things(store):
    late_evening, morning = at(2026, 6, 10, 23), at(2026, 6, 11, 7)
    assert planner.blocked(store, late_evening, ready(NOON), "coverage") == ""
    rule = planner.set_rules(store, {"review_quiet_from": 22, "review_quiet_until": 7})
    assert planner.blocked(store, late_evening, ready(NOON), "coverage") == "Quiet hours until 07:00"
    assert planner.blocked(store, morning, ready(NOON), "coverage") == ""
    assert planner.quiet(rule, late_evening, "review") and not planner.quiet(rule, late_evening, "sound")
    rule = planner.set_rules(store, {"sound_quiet_from": 9, "sound_quiet_until": 17})
    assert planner.quiet(rule, NOON, "sound") and not planner.quiet(rule, NOON, "review")


def test_the_same_key_reuses_the_result_and_force_never_passes_a_limit(store):
    job = planner.due(store, NOON, ready(NOON))[0]
    first = planner.enqueue(store, NOON, job)
    assert (first["type"], first["reused"], first["forced"]) == ("changed_files", False, 0)
    assert planner.enqueue(store, NOON + 1, job)["id"] == first["id"]
    work_off(store, NOON + 2)
    again = planner.enqueue(store, NOON + 3, job)
    assert (again["id"], again["reused"], again["status"], again["result"]) == (first["id"], True, "done", {"ok": True})
    forced = planner.enqueue(store, NOON + 4, job, force=True)
    assert forced["id"] != first["id"] and forced["forced"] == 1 and not forced["reused"]
    on_battery = ready(NOON, on_ac=False)
    assert planner.blocked(store, NOON + 5, on_battery, "changed_files") == "Waiting for AC power"
    assert planner.claim(store, "worker", NOON + 5, only=[]) is None
    assert planner.claim(store, "worker", NOON + 5, only=["quick_check"]) is None
    planner.stop(store, NOON + 6)
    forced = planner.enqueue(store, NOON + 7, job, force=True)
    assert planner.claim(store, "worker", NOON + 8) is None
    assert planner.one(store, forced["id"])["status"] == "queued"
    with pytest.raises(ValueError):
        planner.enqueue(store, NOON, {"type": "holiday"})


def test_the_test_run_writes_nothing_and_lists_the_next_day(store):
    extra(store, NOON - 60, "a")
    before = [list(store.execute(f"SELECT * FROM {table}")) for table in ("jobs", "periods", "rules", "planner", "late")]
    plan = planner.simulate(store, NOON, ready(NOON))
    after = [list(store.execute(f"SELECT * FROM {table}")) for table in ("jobs", "periods", "rules", "planner", "late")]
    assert before == after
    assert [(one["at"], one["type"]) for one in plan[:6]] == [(NOON, kind) for kind in ALL_SIX]
    assert [(one["at"], one["type"]) for one in plan[6:-1]] == [
        (at(2026, 6, 11), kind) for kind in ("coverage", "watchlist", "quick_check")]
    assert plan[-1] == {"at": NOON + 86400, "type": "idle", "why": "Nothing is due"}
    assert all(one["why"] for one in plan)

    on_battery = planner.simulate(store, NOON, ready(NOON, on_ac=False), hours=1)
    assert "changed_files" not in [one["type"] for one in on_battery]
    assert on_battery[-1]["why"] == "Waiting for AC power"
    assert planner.simulate(store, NOON, ready(NOON, stopped=True)) == [
        {"at": NOON + 86400, "type": "idle", "why": "Stopped"}]
    with pytest.raises(ValueError):
        planner.simulate(store, NOON, ready(NOON), hours=0)


def test_with_nothing_to_do_the_planner_says_when_to_look_again(store):
    facts = ready(NOON)
    assert planner.next_due(store, NOON, facts)["at"] == NOON
    queue_due(store, NOON, facts)
    work_off(store, NOON)
    coming = planner.next_due(store, NOON + 60, facts)
    assert (coming["type"], coming["why"]) == ("coverage", "The daily coverage check: voice has never been checked")
    assert at(2026, 6, 11) <= coming["at"] < at(2026, 6, 11) + 300


def test_counts_and_the_list_for_the_window(store):
    assert planner.listing(store) == []
    assert planner.counts(store)["queued"] == 0
    first, second = extra(store, NOON, "a"), extra(store, NOON + 1, "b")
    work_off(store, NOON + 2, outcome="rejected")
    extra(store, NOON + 3, "c")
    assert [job["id"] for job in planner.listing(store)][:2] == [second["id"] + 1, second["id"]]
    assert [job["id"] for job in planner.listing(store, limit=1)] == [second["id"] + 1]
    found = planner.counts(store)
    assert (found["queued"], found["rejected"], found["claimed"], found["done"]) == (1, 2, 0, 0)
    assert planner.one(store, first["id"])["next_due_utc"] is None and planner.one(store, 999) is None

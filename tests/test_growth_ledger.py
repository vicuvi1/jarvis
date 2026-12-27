"""Receipts before more autonomy (packet 02): run events, attempt receipts and totals that add up by hand.
A temporary store, a pretend clock, no request to anybody."""
import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from core.db import connect, open_shared
from plugins.growth import ledger, purse

BUCHAREST = ZoneInfo("Europe/Bucharest")
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=BUCHAREST).timestamp()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "ZONE", BUCHAREST)
    made = open_shared(tmp_path / "growth.db")
    ledger.create(made)
    return made


def started(store, now=NOW, **more):
    run_id = ledger.open_run(store, now, "review", **more)
    ledger.append(store, run_id, "claimed", now)
    ledger.append(store, run_id, "inspecting", now)
    return run_id


def fixture_of_the_packet(store):
    """The example of packet 13: local rules, a free attempt that reported, a paid one that timed out."""
    run_id = started(store, run_id="g42")
    ledger.close(store, _sent(store, run_id, "local-rules", "", "none", 0, "no-model", "a1"), NOW, "settled",
                 usage=ledger.counts({"prompt_tokens": 0, "completion_tokens": 0}), cash=0, charge_source="no model")
    usage = {"prompt_tokens": 5200, "completion_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 800}}
    ledger.close(store, _sent(store, run_id, "opencode", "fixture-free", "free", 0, "verified-zero", "a2"), NOW, "settled",
                 usage=ledger.counts(usage), cash=0, charge_source="listed zero")
    ledger.close(store, _sent(store, run_id, "fixture-paid", "paid-model", "paid", 40000, "listed", "a3"), NOW, "unknown",
                 retry="timeout-after-send")
    return run_id


def _sent(store, run_id, runner, model, quota, held, price, attempt_id):
    made = ledger.attempt(store, NOW, run_id, "code_review", "Fixture account", model, runner, attempt_id=attempt_id,
                          quota=quota, held=held, price=price)
    assert ledger.sent(store, made, NOW)
    return made


def test_the_packets_fixture_adds_up_by_hand(store):
    run_id = fixture_of_the_packet(store)
    total = ledger.receipt(store, run_id)["cost"]
    assert total == {"attempts": 2, "reported": 1, "tokens": 6200, "cash_microusd": 0, "unresolved_microusd": 40000,
                     "held_microusd": 0, "local_checks": 1}, "the cached 800 are inside the 5,200 and counted once"
    usage = {"prompt_tokens": 5200, "completion_tokens": 1000}
    assert not ledger.close(store, "a2", NOW, "settled", usage=ledger.counts(usage), cash=0), "a replay changes nothing"
    assert ledger.receipt(store, run_id)["cost"] == total


def test_the_csv_and_the_room_agree_to_the_millionth(store):
    fixture_of_the_packet(store)
    rows = list(csv.DictReader(io.StringIO(ledger.export_csv(store))))
    models = [row for row in rows if row["runner"] != "local-rules"]
    total = ledger.report(store, NOW, "today")["total"]
    assert sum(int(row["cash_microusd"]) for row in models if row["cash_microusd"]) == total["cash_microusd"]
    assert sum(int(row["held_microusd"]) for row in models if row["state"] == "unknown") == total["unresolved_microusd"]
    assert sum(int(row["known_tokens"]) for row in models if row["token_source"] == "reported") == total["tokens"]
    timed_out = next(row for row in rows if row["attempt_id"] == "a3")
    assert timed_out["input"] == timed_out["output"] == timed_out["cash_microusd"] == "", "empty, never a zero"


def test_events_are_numbered_and_a_repeat_returns_the_first(store):
    run_id = started(store)
    first = ledger.append(store, run_id, "source_finished", NOW + 1, {"source": "code"}, operation="op-1", add={"files_inspected": 4})
    again = ledger.append(store, run_id, "source_finished", NOW + 2, {"source": "code"}, operation="op-1", add={"files_inspected": 4})
    assert again == {"seq": first["seq"], "repeat": True}
    ledger.append(store, run_id, "done", NOW + 3, add={"active_ms": 1830})
    assert ledger.append(store, run_id, "done", NOW + 9)["repeat"], "a second end is the first one"
    made = ledger.run(store, run_id)
    assert (made["state"], made["files_inspected"], made["active_ms"], made["seq"]) == ("done", 4, 1830, 5)
    assert ledger.rebuild(store, run_id)["files_inspected"] == 4 and ledger.receipt(store, run_id)["missing_ranges"] == []


def test_an_event_that_cant_follow_is_refused_and_writes_nothing(store):
    run_id = ledger.open_run(store, NOW, "review")
    with pytest.raises(ledger.Invalid):
        ledger.append(store, run_id, "verified", NOW)
    ledger.append(store, run_id, "cancelled", NOW)
    with pytest.raises(ledger.Invalid):
        ledger.append(store, run_id, "claimed", NOW)
    with pytest.raises(ledger.Invalid):
        ledger.append(store, run_id, "read", NOW)
    assert ledger.append(store, run_id, "late_result", NOW)["seq"] == 3, "a late answer is noted, and changes nothing"
    assert ledger.run(store, run_id)["state"] == "cancelled"


def test_nothing_private_is_kept_in_an_event(store):
    run_id = started(store)
    ledger.append(store, run_id, "note", NOW, {"prompt": "the whole request", "headers": {"Authorization": "x"},
                                               "where": "C:\\Users\\someone\\notes.txt", "key": "sk-abcdefghijklmnop1234"})
    payload = ledger.receipt(store, run_id)["events"][-1]["payload"]
    assert "prompt" not in payload and "headers" not in payload
    assert "someone" not in str(payload) and "sk-abcdef" not in str(payload)


def test_two_workers_for_a_minute_are_two_worker_minutes_and_one_elapsed(store):
    run_id = started(store)
    for name in ("code", "ui"):
        ledger.append(store, run_id, "source_finished", NOW + 60, {"source": name}, add={"worker_ms": 60000})
    ledger.append(store, run_id, "done", NOW + 60, add={"active_ms": 60000})
    made = ledger.run(store, run_id)
    assert (made["worker_ms"], made["active_ms"], made["elapsed_ms"]) == (120000, 60000, 60000)


def test_a_run_cut_off_by_a_restart_says_the_gap_is_unknown(store):
    run_id = started(store)
    ledger.beat(store, run_id, NOW + 30)
    assert ledger.cut_off(store, NOW + 100) == 0, "it may still be working"
    assert ledger.cut_off(store, NOW + 30 + 3600) == 1
    made = ledger.run(store, run_id)
    assert made["outcome"] == "interrupted" and made["unknown_ms"] == 3600000 and made["active_ms"] == 0
    waiting = ledger.open_run(store, NOW, "candidate")
    assert ledger.cut_off(store, NOW + 9999) == 0 and ledger.run(store, waiting)["state"] == "queued"


def test_counts_that_are_not_counts_are_not_reported():
    assert ledger.counts({"prompt_tokens": -5, "completion_tokens": 10})["token_source"] == "partial"
    assert ledger.counts({"prompt_tokens": "12", "completion_tokens": True})["token_source"] == "missing"
    partial = ledger.counts({"prompt_tokens": 900})
    assert partial["input"] == 900 and partial["output"] is None and partial["token_source"] == "partial"
    assert ledger.counts(None)["input"] is None


def test_reasoning_and_cache_are_never_added_twice():
    row = ledger.counts({"prompt_tokens": 100, "completion_tokens": 50, "prompt_tokens_details": {"cached_tokens": 40},
                         "completion_tokens_details": {"reasoning_tokens": 30}})
    assert ledger.known_tokens(row) == 150
    apart = row | {"cache_in_input": 0, "reasoning_in_output": 0}
    assert ledger.known_tokens(apart) == 220


def test_an_unknown_cost_stays_through_the_month_and_is_settled_once_by_the_owner(store):
    run_id = fixture_of_the_packet(store)
    january = datetime(2027, 1, 3, 9, 0, tzinfo=BUCHAREST).timestamp()
    assert ledger.report(store, january, "today")["total"]["unresolved_microusd"] == 40000, "it survives midnight and the month"
    assert ledger.report(store, january, "last_month")["total"]["tokens"] == 6200
    assert ledger.reconcile(store, january, "a3", 12000) and not ledger.reconcile(store, january, "a3", 5)
    total = ledger.report(store, january, "all")["total"]
    assert (total["cash_microusd"], total["unresolved_microusd"]) == (12000, 0)
    assert store.execute("SELECT about, after, who FROM audit").fetchall() == [("a3", "12000", "owner")]
    assert ledger.receipt(store, run_id)["events"][-1]["kind"] == "attempt_settled"


def test_groups_and_periods(store):
    fixture_of_the_packet(store)
    by_model = {one["name"]: one for one in ledger.report(store, NOW, "week", "model")["groups"]}
    assert by_model["fixture-free"]["tokens"] == 6200 and by_model["paid-model"]["unresolved_microusd"] == 40000
    assert [one["name"] for one in ledger.report(store, NOW, "month", "role")["groups"]] == ["code_review"]
    assert ledger.report(store, NOW, "yesterday")["total"]["attempts"] == 1, "only the one still unknown"
    with pytest.raises(ValueError):
        ledger.report(store, NOW, "decade")


def test_pages_have_a_stable_cursor(store):
    ids = [ledger.open_run(store, NOW + number, "review", run_id=f"g{number:02d}") for number in range(7)]
    first = ledger.runs_page(store, limit=3)
    ledger.open_run(store, NOW + 99, "review", run_id="late")
    second = ledger.runs_page(store, first["next_cursor"], limit=3)
    assert [one["run_id"] for one in first["items"]] == ids[:3:-1] and [one["run_id"] for one in second["items"]] == ids[3:0:-1]
    assert ledger.runs_page(store, second["next_cursor"], limit=3)["next_cursor"] == ""


def test_seen_moves_only_when_acknowledged(store):
    run_id = started(store)
    ledger.append(store, run_id, "failed", NOW, {"why": "A check broke."})
    news = ledger.since_seen(store)
    assert [one["words"] for one in news["items"]] == ["A check broke."] and ledger.since_seen(store) == news
    ledger.acknowledge(store, news["items"][0]["id"] + 50)
    assert ledger.since_seen(store)["items"] == []


def test_the_same_model_at_the_same_moment_is_two_usage_rows_and_a_replay_adds_none(tmp_path):
    db, store = connect(tmp_path / "main.db"), open_shared(tmp_path / "growth.db")
    store.execute("CREATE TABLE controls (id INTEGER PRIMARY KEY, enabled INTEGER, daily INTEGER, monthly INTEGER)")
    store.execute("INSERT INTO controls VALUES (1, 1, 100, 1000)")
    purse.create(store)
    hold = purse.reserve(db, store, NOW, "job", "code_review", 40000, 40000, "Service", "one-model")
    first, second = purse.attempts(store, hold, 2)
    for part in (first, second):
        purse.mark_sent(store, part)
        assert purse.settle(db, store, NOW, part, 0.01, tokens=(900, 100, None, None))
    rows = db.execute("SELECT ts, model, tokens_in, tokens_out, dollars, event FROM usage WHERE source='growth'").fetchall()
    assert len(rows) == 2 and rows[0][:5] == rows[1][:5] == (NOW, "one-model", 900, 100, 0.01)
    store.execute("UPDATE holds SET logged=0")  # Jarvis closed between the usage row and the mark
    assert purse.after_restart(db, store)["written"] == 2
    assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 2


def test_a_timeout_stays_unknown_whatever_the_second_try_says(tmp_path):
    db, store = connect(tmp_path / "main.db"), open_shared(tmp_path / "growth.db")
    store.execute("CREATE TABLE controls (id INTEGER PRIMARY KEY, enabled INTEGER, daily INTEGER, monthly INTEGER)")
    store.execute("INSERT INTO controls VALUES (1, 1, 100, 1000)")
    purse.create(store)
    first, second = purse.attempts(store, purse.reserve(db, store, NOW, "job", "code_review", 40000, 40000, "S", "m"), 2)
    purse.mark_sent(store, first)
    assert purse.unknown(store, first, "timeout")
    purse.mark_sent(store, second)
    assert purse.settle(db, store, NOW, second, 0.0)
    assert [one["id"] for one in purse.open_holds(store)] == [first] and purse.balance(db, store, NOW)["unknown"]
    with pytest.raises(purse.Refused):
        purse.reserve(db, store, NOW, "next", "code_review", 1, 1)


def test_a_charge_above_its_hold_is_written_whole_and_freezes_paid_work(tmp_path):
    db, store = connect(tmp_path / "main.db"), open_shared(tmp_path / "growth.db")
    store.execute("CREATE TABLE controls (id INTEGER PRIMARY KEY, enabled INTEGER, daily INTEGER, monthly INTEGER)")
    store.execute("INSERT INTO controls VALUES (1, 1, 100, 1000)")
    purse.create(store)
    hold = purse.reserve(db, store, NOW, "job", "code_review", 1000, 1000, "S", "m")
    purse.mark_sent(store, hold)
    assert purse.settle(db, store, NOW, hold, 0.02)
    assert db.execute("SELECT dollars FROM usage").fetchone()[0] == 0.02, "never clamped to what was held"
    with pytest.raises(purse.Refused, match="more than was held"):
        purse.reserve(db, store, NOW, "next", "code_review", 1, 1)
    purse.unfreeze(store)
    assert purse.reserve(db, store, NOW, "next", "code_review", 1, 1)

"""Growth counts the wait for the useful answer, not for the acknowledgement before it
(round 3, brief 07). Every time here is invented."""
import time

import pytest

from core import latency, mistakes, turns
from core.db import connect
from plugins.growth import watcher as watching
from tests.test_growth import room  # noqa: F401
from ui.growth import growth

SLOW_TOOL = {"endpoint_ms": 260, "stt_ms": 100, "request_ms": 150, "llm_ms": 300, "tool_ms": 400,
             "filler_ms": 500, "audio_ms": 500, "output_ms": 550, "tool_done_ms": 4750,
             "answer_text_ms": 4800, "answer_synthesis_ms": 4900, "answer_ms": 6100,
             "answer_output_ms": 6200}


def add(db, age=600, how="voice", route="model+tools", text="what is on today", reply="Two things.",
        answered_by="Claude", **times):
    names = ("ts", "how", "text", "reply", "answered_by", "route", "build", *times)
    values = (time.time() - age, how, text, reply, answered_by, route, "latest", *times.values())
    return db.execute(f"INSERT INTO turns ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
                      values).lastrowid


def turn(**values):
    return dict.fromkeys(turns.COLUMNS) | {"how": "voice", "answered_by": "Claude", "route": "model",
                                           "text": "hi", "reply": "Hello.", "ts": 0, "actions": []} | values


def test_three_slow_answers_behind_a_quick_acknowledgement(room):  # noqa: F811
    for age in (900, 800, 700):
        add(room.db, age, **SLOW_TOOL)
    view = growth(room.app, "view")
    week = view["week"]
    print("Weekly Growth first sound median", week["timings"]["median"])
    print("Slow flags", dict(mistakes.counts(room.db)).get("Slow", 0))
    print("Clean turns", week["clean"], "of", week["total"])
    print("Useful", week.get("useful"))
    print("Ideas", [(one["title"], one["count"]) for one in view["ideas"]])
    assert week["timings"]["median"] == 810
    assert dict(mistakes.counts(room.db)) == {"Slow": 3}
    assert week["clean"] == 0 and week["total"] == 3
    useful = week["useful"]
    assert (useful["p50"], useful["p90"], useful["n"], useful["missing"]) == (6460, 6460, 3, 0)
    assert useful["written"] == 3 and useful["ready"] == 0 and useful["legacy"] == 0
    assert useful["route"] == "model+tools"
    assert [(one["title"], one["count"], one["category"]) for one in view["ideas"]] == [
        ("Reduce time spent using tools", 3, "Slow reply")]
    speed = {row["route"]: row for row in latency.why_slow(room.db)}["model+tools"]
    assert speed["median"] == useful["p50"]
    assert speed["largest"] == {"label": "using tools", "ms": 4350, "n": 3}


@pytest.mark.parametrize(("times", "ms", "end", "outcome"), [
    ({"audio_ms": 2000, "answer_ms": 2000, "output_ms": 2100, "endpoint_ms": 400}, 2500, "written", "timed"),
    ({"audio_ms": 2000, "answer_ms": 2000, "output_ms": 2101, "endpoint_ms": 400}, 2501, "written", "timed"),
    ({"audio_ms": 300, "filler_ms": 300, "output_ms": 350}, None, None, "missing"),
    ({"audio_ms": 300, "answer_ms": 300, "output_ms": 310, "route": "instant"}, 310, "written", "timed"),
    ({"audio_ms": 0, "answer_ms": 0, "output_ms": 0, "endpoint_ms": 0}, 0, "written", "timed"),
    ({"audio_ms": 300, "filler_ms": 300, "answer_ms": 900}, 900, "ready", "timed"),
    ({"audio_ms": 300, "filler_ms": 300, "answer_ms": 900, "answer_output_ms": 800}, None, None, "invalid"),
    ({"audio_ms": 300, "answer_ms": 300, "output_ms": 310, "endpoint_ms": -5}, None, None, "invalid"),
    ({"audio_ms": 700}, 700, "first sound", "legacy"),
    ({"audio_ms": 300, "filler_ms": 300, "interrupt_ms": 90}, None, None, "cancelled"),
    ({"audio_ms": 300, "filler_ms": 300, "tool_ms": 200, "error": "boom"}, None, None, "failed"),
    ({}, None, None, "missing"),
])
def test_one_definition_of_the_useful_wait(times, ms, end, outcome):
    found = latency.useful_result(turn(**times))
    assert (found["ms"], found["end"], found["outcome"]) == (ms, end, outcome)


def test_the_start_is_named_and_the_endpoint_is_added_once():
    spoken = latency.useful_result(turn(**SLOW_TOOL))
    assert spoken["ms"] == 6460 and spoken["start"] == "speech_end" and spoken["route"] == "model"
    assert latency.useful_result(turn(**SLOW_TOOL | {"endpoint_ms": None}))["start"] == "turn_end"
    assert latency.useful_result(turn(**SLOW_TOOL | {"endpoint_ms": None, "how": "key"}))["start"] == "key"
    typed = latency.useful_result(turn(**SLOW_TOOL | {"endpoint_ms": None, "how": "typed"}))
    assert typed["start"] == "sent" and typed["ms"] == 6200
    assert latency.useful_result(turn(**SLOW_TOOL))["first_sound"] == 810


def test_slow_is_strictly_more_than_the_limit_and_never_formats_nothing():
    at = turn(audio_ms=2000, answer_ms=2000, output_ms=2100, endpoint_ms=400)
    over = turn(audio_ms=2000, answer_ms=2000, output_ms=2101, endpoint_ms=400)
    assert not turns.is_slow(at) and turns.is_slow(over)
    no_first_sound = turn(answer_ms=3000, answer_output_ms=3100, route="other")
    assert turns.is_slow(no_first_sound)
    assert "None" not in turns.slow_reason(no_first_sound)
    kinds = [problem["kind"] for problem in turns.find_problems(over | {"ts": 0}, None, 1000)]
    assert kinds == ["Slow"]
    filler_only = turn(audio_ms=300, filler_ms=300, output_ms=350)
    assert not turns.is_slow(filler_only)
    old = turn(audio_ms=2600)
    assert turns.is_slow(old) and "first sound" in turns.slow_reason(old | {"route": "other"})
    hidden = turn(text_kept=0, text=None, reply=None, **SLOW_TOOL)
    assert [problem["kind"] for problem in turns.find_problems(hidden, None, 1000)] == ["Slow"]


def test_the_week_counts_what_was_not_timed_and_keeps_the_phone_apart(room):  # noqa: F811
    add(room.db, 900, **SLOW_TOOL)
    add(room.db, 850, audio_ms=300, filler_ms=300, output_ms=350)
    add(room.db, 800, audio_ms=300, filler_ms=300, interrupt_ms=80)
    add(room.db, 750, audio_ms=700, route=None)
    add(room.db, 700, how="key", audio_ms=200, answer_ms=200, route="instant", answered_by="instant:clock")
    add(room.db, 650, how="phone", audio_ms=100, answer_ms=100, output_ms=120)
    add(room.db, 600, how="typed", audio_ms=100, answer_ms=100, output_ms=120)
    add(room.db, 20, **SLOW_TOOL)
    week = growth(room.app, "view")["week"]
    useful = week["useful"]
    assert (useful["n"], useful["written"], useful["ready"]) == (2, 1, 1)
    assert (useful["legacy"], useful["missing"], useful["cancelled"]) == (1, 1, 1)
    assert useful["starts"] == {"speech_end": 1, "key": 1}
    assert (week["phone"]["turns"], week["phone"]["timed"], week["phone"]["p50"]) == (1, 0, None)
    assert week["timings"]["n"] == 5


def test_older_turns_are_checked_again_once_and_reviews_stay(room):  # noqa: F811
    old = add(room.db, 5 * 86400, **SLOW_TOOL)
    reviewed = add(room.db, 4 * 86400, **SLOW_TOOL)
    ancient = add(room.db, 20 * 86400, **SLOW_TOOL)
    words_gone = add(room.db, 3 * 86400, **SLOW_TOOL)
    room.db.execute("UPDATE turns SET reviewed = 5 WHERE id = ?", (reviewed,))
    room.db.execute("UPDATE turns SET text_kept = 0, text = NULL, reply = NULL WHERE id = ?", (words_gone,))
    room.db.execute("INSERT INTO mistakes_seen VALUES (?)", (words_gone,))
    assert mistakes.recheck_slow(room.db, time.time()) == 2
    rows = dict(room.db.execute("SELECT turn_id, reviewed FROM mistakes WHERE kind = 'Slow'"))
    assert rows == {old: None, reviewed: 5} and ancient not in rows
    assert mistakes.recheck_slow(room.db, time.time()) == 0
    first = growth(room.app, "view")
    assert room.store.execute("SELECT version FROM metric").fetchone()[0] == watching.METRIC
    assert first["week"]["metric"] == watching.METRIC and first["week"]["clean"] == 0
    mistakes.review(room.db)
    assert growth(room.app, "view")["week"] == first["week"]


def test_an_interrupted_recheck_runs_again_and_changes_nothing_twice(room, monkeypatch):  # noqa: F811
    add(room.db, 5 * 86400, **SLOW_TOOL)
    room.db.execute("INSERT INTO mistakes_seen VALUES (1)")
    real = mistakes.recheck_slow

    def breaks(db, now):
        real(db, now)
        raise RuntimeError("closed in the middle")

    monkeypatch.setattr(mistakes, "recheck_slow", breaks)
    with pytest.raises(RuntimeError):
        room.watcher.check()
    assert room.store.execute("SELECT version FROM metric").fetchone()[0] < watching.METRIC
    monkeypatch.setattr(mistakes, "recheck_slow", real)
    room.watcher.check()
    assert room.store.execute("SELECT version FROM metric").fetchone()[0] == watching.METRIC
    assert room.db.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 1


def test_a_database_from_before_the_answer_markers_still_reads(tmp_path):
    db = connect(tmp_path / "old.db")
    db.execute("INSERT INTO turns (ts, how, text, reply, answered_by, audio_ms) "
               "VALUES (?, 'voice', 'hi', 'Hello.', 'Claude', 2600)", (time.time() - 600,))
    (found,) = turns.recent_turns(db, folder=tmp_path)
    assert latency.useful_result(found)["outcome"] == "legacy"
    assert [problem["kind"] for problem in found["problems"]] == ["Slow"]
    db.close()


def test_the_room_leads_with_the_useful_answer_and_opens_speed(room):  # noqa: F811
    from playwright.sync_api import sync_playwright

    from tests.desktop_page import chromium, open_page, press

    for age in (900, 800, 700):
        add(room.db, age, **SLOW_TOOL)
    data = growth(room.app, "view")
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=1024, height=768,
                                 answers={"growth": data, "why_slow": ["AI replies with a tool: 3 timed."]})
        page.set_default_timeout(4000)
        press(page, "#growth-button")
        page.wait_for_selector("#growth-speed")
        words = page.inner_text("#growth-sample")
        assert "Useful answer 6.46 s · 3 measured." in words
        assert "First sound 0.81 s · 3 voice timings, acknowledgements included" in words
        assert "Most of the wait: using tools, 4.35 s" in words
        assert "0 of 3 turns problem-free" in words and "None" not in words and "null" not in words
        assert page.inner_text("#growth-stats").count("6.46 s") == 2
        assert page.inner_text("#growth h4") == "Reduce time spent using tools"
        page.click("#growth-speed")
        page.wait_for_selector("#why-slow-answer p")
        assert page.inner_text("#why-slow-answer") == "AI replies with a tool: 3 timed."
        assert errors == []
        browser.close()

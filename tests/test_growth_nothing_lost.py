"""What the Growth room promises comes true: a review that was cut runs again, a restart leaves nothing hanging,
the voice trial and its suggestions say only what was measured, and nothing is told or offered twice."""
import json
import time
from types import SimpleNamespace

import pytest
from playwright.sync_api import expect, sync_playwright

from core import build
from core.settings import Settings
from plugins.growth import (
    code_review,
    learn,
    ledger,
    modes,
    ranking,
    reviews,
    screens,
    voice_health,
    watchlist,
)
from plugins.growth.watcher import Watcher
from tests.desktop_page import chromium, open_page, press
from tests.test_growth_center import desk, timed_edge  # noqa: F401
from tests.test_growth_reviews import DAY, room, runs, view  # noqa: F401


def cut_once(room, busy="you are talking"):  # noqa: F811
    """The next review is cut by speech after its first source, and what comes after it isn't."""
    def talks(scope):
        room.watcher.busy = lambda manual=False: busy
        room.code.wait = None
    room.code.wait = talks
    room.watcher.review()
    room.watcher.busy = lambda manual=False: ""
    room.clock.now += 60


def test_review_now_runs_after_the_talk_that_cut_it(room):  # noqa: F811
    view(room, "review_now")
    cut_once(room)
    assert runs(room) == [("now", "interrupted", "all")]
    assert view(room)["review"]["status"] == "Waiting for a quiet moment"
    room.watcher.review()
    assert [one[:2] for one in runs(room)] == [("now", "interrupted"), ("now", "done")]
    room.clock.now += 60
    room.watcher.review()
    assert len(runs(room)) == 2


def test_a_changed_source_is_still_reviewed_after_a_cut(desk):  # noqa: F811
    desk.watcher.review()
    reviews.change(desk.store, nudge=1)
    desk.code.version += 1
    desk.clock.now += 60
    cut_once(desk)
    assert runs(desk)[-1][:2] == ("changed", "interrupted")
    desk.clock.now += reviews.RETRY_SECS
    desk.watcher.review()
    assert runs(desk)[-1][:2] == ("changed", "done")


@pytest.mark.parametrize("how", ["stop", "off", "broken"])
def test_what_the_owner_ended_or_what_broke_is_not_asked_again(room, monkeypatch, how):  # noqa: F811
    view(room, "review_now")
    if how == "broken":
        monkeypatch.setattr(reviews, "work", lambda scope, checks: 1 / 0)
    else:
        room.code.wait = lambda scope: view(room, *(("review_stop",) if how == "stop" else ("toggle", False)))
    room.watcher.review()
    if how == "off":
        view(room, "toggle", True)
    for _ in range(3):
        room.clock.now += 60
        room.watcher.review()
    assert len(runs(room)) == 1


@pytest.mark.parametrize("after", [5, 400])  # the start's own look finds the dead run only in the second case
def test_a_quick_restart_does_not_leave_the_room_reviewing(room, monkeypatch, after):  # noqa: F811
    def dies(scope):
        raise SystemExit("Jarvis was closed")

    view(room, "review_now")
    room.code.wait = dies
    with pytest.raises(SystemExit):
        room.watcher.review()
    room.code.wait = None
    begun = room.clock.now
    room.clock.now += after
    monkeypatch.setattr("plugins.growth.watcher.time", SimpleNamespace(time=lambda: room.clock.now, monotonic=time.monotonic))
    again = Watcher(room.ctx)
    again.clock, again.source_root = room.watcher.clock, room.watcher.source_root
    for _ in range(7):  # the minute timer, well within the old lease
        room.clock.now += 60
        again.beat()
        again.review()
    assert reviews.state(room.store)["done"] < begun + reviews.LEASE_SECS
    assert [one[:2] for one in runs(room)] == [("now", "interrupted"), ("now", "done")]
    states = [one["outcome"] for one in ledger.runs_page(room.store, "", 0, room.clock.now + 1, None, 20)["items"]]
    assert sorted(states) == ["interrupted", "no_change"]


def apply(desk, kind):  # noqa: F811
    rule = next(one for one in view(desk, "overview")["proposals"] if one["kind"] == kind)
    view(desk, "apply_learning", {"rule": rule})
    return rule


def test_a_trial_ends_honestly_when_jarvis_was_updated(desk, monkeypatch):  # noqa: F811
    prefs = Settings(desk.db)
    prefs.set("edge_rate", "+0%")
    timed_edge(desk, 350)
    apply(desk, "voice_speed")
    monkeypatch.setattr(build, "build_id", lambda: "b2")
    desk.clock.now += 60
    desk.watcher.check_voice()
    trial = view(desk, "voice_status")["voice_trial"]
    assert trial["status"] == voice_health.UPDATED and prefs.get("edge_rate") == "+10%"


def test_a_baseline_never_comes_from_an_older_version(desk, monkeypatch):  # noqa: F811
    prefs = Settings(desk.db)
    prefs.set("edge_rate", "+0%")
    timed_edge(desk, 350)
    monkeypatch.setattr(build, "build_id", lambda: "b2")
    apply(desk, "voice_speed")
    assert view(desk, "voice_status")["voice_trial"]["status"].startswith("Insufficient history")


def test_replies_that_are_there_count_although_the_week_is_over(desk):  # noqa: F811
    prefs = Settings(desk.db)
    prefs.set("edge_rate", "+0%")
    timed_edge(desk, 350)
    rule = apply(desk, "voice_speed")
    desk.clock.now += 6 * DAY
    timed_edge(desk, 1500)
    desk.clock.now += 1.5 * DAY  # the PC was off when the week ended
    assert desk.watcher.check_voice() == "edge_rate" and prefs.get("edge_rate") == "+0%"
    prefs.set(voice_health.TRIAL, None)  # as after another trial: the slower one still isn't offered again
    assert not any(one["id"] == rule["id"] for one in view(desk, "overview")["proposals"])


def test_the_voice_check_tells_the_same_replies_once(desk):  # noqa: F811
    timed_edge(desk, 1100, 4)
    desk.watcher.check_voice()
    for day in range(1, 5):
        desk.clock.now += DAY + 60
        timed_edge(desk, 0, 1)  # one good reply a day
        desk.watcher.check_voice()
    checks = [one for one in view(desk, "runs")["items"] if one["kind"] == "voice check"]
    assert len(checks) == 1
    timed_edge(desk, 1100, 3)
    desk.clock.now += 60
    desk.watcher.check_voice()
    checks = [one for one in view(desk, "runs")["items"] if one["kind"] == "voice check"]
    assert len(checks) == 2 and checks[0]["why"].startswith("3 model replies")


def test_only_names_are_suggested_as_names():
    said = ["Are there emails from Ana?", "Are you there?", "Because I said so", "Because it rains. Because it is late",
            "What did Ana say on Thursday?", "Call me Thursday", "Is Rain nice", "I like rain in Rain", "Maria", "Maria", "Ask Maria"]
    assert learn.frequent_names(said) == ["Maria", "Ana"]


def test_what_a_plugin_asked_by_itself_is_no_reply_speed(desk):  # noqa: F811
    timed_edge(desk, 100, 3)
    before = learn.pulse_metrics(desk.db, now=desk.clock.now)
    desk.db.execute("INSERT INTO turns (ts, how, route, text_kept, answer_ms, answered_by) VALUES (?, 'jarvis', 'model', 1, 90000, 'model')",
                    (desk.clock.now,))
    assert learn.pulse_metrics(desk.db, now=desk.clock.now) == before


def test_never_suggest_is_kept_for_a_name_and_for_a_setting(desk):  # noqa: F811
    Settings(desk.db).set("edge_rate", "+0%")
    desk.db.executemany("INSERT INTO turns (text, how, text_kept) VALUES (?, ?, 1)",
                        [("ask Pavel", "voice")] * 2 + [("tell Irina", "jarvis")] * 3)
    offered = {one["kind"]: one for one in view(desk, "overview")["proposals"]}
    assert offered["vocabulary"]["payload"]["words"] == ["Pavel"], "what a plugin asked isn't what the owner said"
    for rule in offered.values():
        assert view(desk, "refuse_learning", {"id": rule["id"]})["refused"] == rule["id"]
    assert view(desk, "overview")["proposals"] == []
    desk.db.executemany("INSERT INTO turns (text, how, text_kept) VALUES (?, 'voice', 1)", [("ask Pavel and Ilinca",)] * 2)
    assert [one["payload"]["words"] for one in view(desk, "overview")["proposals"]] == [["Ilinca"]]


def test_next_names_only_work_that_really_runs(desk):  # noqa: F811
    desk.watcher.pc_facts = lambda now: {"idle_secs": 7200, "on_ac": True, "online": True, "free_memory_mb": 9000,
                                         "free_disk_mb": 90000, "new_evidence": True, "coverage": {"voice": 0}}
    desk.watcher.review()
    asked = view(desk, "schedule")
    assert asked["next"]["type"] == "review" and asked["next"]["at"] == desk.clock.now + DAY
    assert {one["type"] for one in asked["day"] + asked["held"]} == {"idle"}
    watchlist.set_enabled(desk.store, True, desk.clock.now)
    assert "watchlist" in {one["type"] for one in view(desk, "schedule")["day"]}
    view(desk, "stop")
    assert view(desk, "overview")["next_job"]["at"] is None


def test_the_morning_words_count_files_once_and_say_when_nothing_was_due(desk):  # noqa: F811
    assert modes.morning(desk.store, desk.clock.now - DAY, desk.clock.now)["words"] == (
        "While you were away nothing was due. Nothing was changed and nothing was spent.")
    for number in range(2):
        run = ledger.open_run(desk.store, desk.clock.now + number, "review", "all", "b1")
        for kind in ("claimed", "inspecting", "done"):
            ledger.append(desk.store, run, kind, desk.clock.now + number, add={"files_inspected": 737, "journeys": 1} if kind == "done" else None)
    words = modes.morning(desk.store, desk.clock.now - DAY, desk.clock.now + 5)["words"]
    assert words.startswith("While you were away I ran 2 reviews, made 2 screen walks and looked at 737 files.")


def test_a_picture_that_is_asked_about_first_is_no_finding(tmp_path):
    jobs = 'JOBS = {"ui_review": {"title": "Review the screens", "needs": "Text and pictures"}}\n'
    gate = 'image = shot if known["images"] in ("advertised", "observed") else None\n'
    source = {"plugins/growth/models.py": jobs, "core/providers.py": "", "plugins/growth/reviewer.py": ""}
    assert [one["rule"] for one in code_review.model_capabilities(source.get, "b1")] == ["models.capability.not_declared"]
    assert code_review.model_capabilities((source | {"plugins/growth/reviewer.py": gate}).get, "b1") == []


def test_skipped_checks_are_not_counted_as_done_and_a_long_title_ends_in_a_word():
    skipped = [{"check": "settings.search", "what": "not read", "reused": False, "state": "skipped"}]
    assert screens.tested(skipped)["words"].startswith("0 code checks")
    title = ranking.title({"proposal": "Keep what a model takes " * 9})
    assert len(title) <= 120 and title.endswith("…") and " …" not in title.replace(" …", "…", 1)


def test_the_room_offers_never_and_keeps_its_fields_small(desk):  # noqa: F811
    Settings(desk.db).set("edge_rate", "+0%")
    desk.watcher.review()
    answers = {"growth": view(desk), **{f"growth.{name}": view(desk, name) for name in ("overview", "versions")},
               "growth.refuse_learning": {"refused": "voice_speed_10"}}
    answers = json.loads(json.dumps(answers, default=str))
    answers["growth"]["review"]["last"]["coverage"][0] |= {"skipped": 1, "checked": 0, "complete": False, "reasons": ["no source folder"]}
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=1024, height=768, answers=answers)
        press(page, "#growth-button")
        expect(page.locator("#growth-gaps summary")).to_have_text("What couldn’t be checked here")
        expect(page.locator("#growth-next-title")).to_have_text("Review complete")
        page.click("#growth-learned button:has-text('Never suggest')")
        expect(page.locator("#growth-said")).to_contain_text("Won’t be suggested again")
        sent = [call for call in page.evaluate("window.calls") if call[:2] == ["growth", "refuse_learning"]]
        assert len(sent) == 1 and sent[0][2]["id"] == "voice_speed_10"
        page.click("[data-growth-tab='versions']")
        assert page.locator("#growth-px").bounding_box()["height"] < 60
        assert not errors
        browser.close()

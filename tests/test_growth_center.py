"""The Growth room's four places on the real watcher (packets 01 to 04, 10, 11, 13): receipts for every review,
coverage that says what it could not look at, the mode, the schedule, a spacing change with its undo, and the
real page in a browser. A temporary profile, a pretend clock, no model and no network."""
import json
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from plugins.growth import (
    center,
    code_review,
    handoff,
    ledger,
    modes,
    planner,
    reviews,
    versions,
    watchlist,
)
from tests.desktop_page import chromium, open_page, press
from tests.test_growth_reviews import FOUND, room, view  # noqa: F401

PICTURES = Path(__file__).parent.parent / "documentation" / "phases" / "growth-packet"


@pytest.fixture
def desk(room, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(center, "FOLDER", tmp_path / "growth")
    (tmp_path / "growth" / "versions").mkdir(parents=True)
    view(room, "review_auto", True)
    return room


def last_receipt(desk):
    run_id = view(desk, "runs")["items"][0]["run_id"]
    return view(desk, "receipt", {"run_id": run_id})


def test_every_review_leaves_a_numbered_receipt_with_time_and_no_model(desk):
    desk.code.findings = [FOUND]
    desk.watcher.review()
    receipt = last_receipt(desk)
    kinds = [event["kind"] for event in receipt["events"]]
    assert kinds[:3] == ["queued", "claimed", "inspecting"] and kinds[-1] == "done" and kinds.count("source_finished") == 3
    assert [event["seq"] for event in receipt["events"]] == list(range(1, len(kinds) + 1)) and receipt["missing_ranges"] == []
    assert receipt["cost"] == {"attempts": 0, "reported": 0, "tokens": 0, "cash_microusd": 0, "unresolved_microusd": 0,
                               "held_microusd": 0, "local_checks": 1}, "the local checks are no model"
    assert receipt["snapshot"]["outcome"] == "done" and receipt["snapshot"]["active_ms"] >= 0
    desk.clock.now += 8 * 86400
    desk.watcher.review()
    assert last_receipt(desk)["snapshot"]["outcome"] == "no_change", "a review that found nothing new says so, and still has a receipt"


def test_a_review_the_owner_stopped_and_one_that_waited_have_receipts_too(desk):
    desk.watcher.busy = lambda manual=False: "you are talking"
    desk.watcher.review()
    assert view(desk, "runs")["items"] == [], "nothing started, nothing to receipt yet"
    desk.watcher.busy, desk.clock.now = (lambda manual=False: ""), desk.clock.now + 600
    desk.code.wait = lambda scope: view(desk, "review_stop")
    desk.watcher.review()
    snapshot = last_receipt(desk)["snapshot"]
    assert snapshot["outcome"] == "cancelled" and snapshot["queued_ms"] == 600_000, "the ten minutes it waited are waiting, not work"


def test_a_broken_check_a_missing_browser_and_a_deadline_are_each_said(desk, monkeypatch):
    def broken(scope):
        raise ImportError("no module")

    monkeypatch.setattr(reviews, "sources", lambda: [("code", broken), ("ui", lambda scope: {
        "findings": [], "evidence": "runtime",
        "checked": [{"check": "journey.x", "what": "not walked: this app has no browser to drive", "reused": False, "state": "skipped"}]})])
    desk.watcher.review()
    seen = view(desk)["review"]
    by_source = {part["source"]: part for part in seen["last"]["coverage"]}
    assert seen["last"]["outcome"] == "incomplete" and by_source["code"]["failed"] == 1 and by_source["ui"]["skipped"] == 1
    assert seen["status"] == "No new issues in what could be checked" and "1 skipped" in seen["covered"] and "1 failed" in seen["covered"]
    over = view(desk, "overview")
    assert not over["coverage"]["whole"] and [one["kind"] for one in over["since_seen"]["items"]] == ["incomplete"]


def test_a_skipped_walk_never_resolves_yesterdays_defect(desk, monkeypatch):
    desk.ui.findings = [FOUND]
    desk.watcher.review()
    assert [one["rule"] for one in view(desk)["review"]["findings"]] == [FOUND["rule"]]
    monkeypatch.setattr(reviews, "sources", lambda: [("code", desk.code), ("ui", lambda scope: {
        "findings": [], "evidence": "runtime",
        "checked": [{"check": "journey.x", "what": "not walked: no browser", "reused": False, "state": "skipped"}]})])
    desk.clock.now += 8 * 86400
    desk.watcher.review()
    [kept] = view(desk)["review"]["findings"]
    assert kept["rule"] == FOUND["rule"] and kept["stale"], "still there, marked as not looked at again"


def test_a_deadline_halfway_through_the_code_check_is_not_finished_and_removes_nothing(tmp_path):
    (tmp_path / "core").mkdir()
    (tmp_path / "core" / "providers.py").write_text("def remove():\n    pass\n", encoding="utf-8")
    answer = code_review.review({"root": tmp_path, "build": "b1", "cache": {}, "area": "all", "stop": lambda: False,
                                 "deadline": time.monotonic() - 1})
    assert {one["state"] for one in answer["checked"]} == {"incomplete"}
    assert not reviews.covered("code", answer["checked"])["complete"]


def test_a_command_with_the_same_id_runs_once_and_an_old_page_changes_nothing(desk):
    first = view(desk, "watch_add", {"repo": "anomalyco/opencode", "feature": "activity timeline", "operation_id": "op-1"})
    again = view(desk, "watch_add", {"repo": "anomalyco/opencode", "feature": "activity timeline", "operation_id": "op-1"})
    assert again["repeat"] and len(again["watchlist"]["entries"]) == len(first["watchlist"]["entries"]) == 1
    revision = view(desk, "overview")["policy_revision"]
    view(desk, "stop", {"expected_revision": revision})
    stale = view(desk, "go_on", {"expected_revision": revision})
    assert stale["conflict"] and stale["policy_revision"] == revision + 1 and view(desk, "overview")["stopped"]


def test_stop_prevents_the_very_next_dispatch(desk):
    view(desk, "watch_toggle", {"on": True})
    view(desk, "stop")
    assert center.tick(desk.watcher, desk.clock.now) == [] and modes.may_go(desk.store) == "You stopped Growth."
    view(desk, "go_on")
    assert modes.may_go(desk.store) == ""


def test_the_old_switch_is_observe_and_higher_modes_say_what_they_wait_for(desk):
    over = view(desk, "overview")
    assert over["lane"] == "observe", "“Review Jarvis automatically” is Observe and nothing more"
    by_name = {mode["name"]: mode for mode in over["modes"]}
    assert not by_name["observe"]["missing"] and all(by_name[name]["missing"] for name in ("prepare", "review", "auto"))
    with pytest.raises(ValueError, match="not available yet"):
        desk.watcher.page("mode", {"name": "prepare"})
    with pytest.raises(ValueError, match="not available yet"):
        desk.watcher.page("mode", {"name": "auto", "confirmed": True})
    assert view(desk, "mode", {"name": "off"})["lane"] == "off" and not desk.watcher.enabled()
    assert view(desk, "mode", {"name": "observe"})["lane"] == "observe" and desk.watcher.enabled()


def test_the_first_auto_rule_lets_one_spacing_value_through_and_nothing_else(desk):
    store, now = desk.store, desk.clock.now
    pack = {"schema": 1, "parent": "b1", "tokens": {"growth-card-pad": 16}, "strings": {}}
    fine = {"running_build": "b1", "verdict": {"outcome": "Improved", "blocked": False}, "checks": {"ok": True, "blocks_auto": False},
            "policy_ok": True, "unknown_cost": False, "rollback_tested": True, "idle": True, "busy": []}
    change = {"kind": "pack", "pack": pack, "parent": "b1", "evaluated_at": now}
    assert "Auto is not switched on." in modes.eligible(store, now, change, fine)
    store.execute("UPDATE mode SET name='auto', auto_confirmed=1, shadow_since=?, rehearsals=3, rollback_shown=1", (now - 8 * 86400,))
    assert modes.eligible(store, now, change | {"revision": modes.state(store)["revision"]}, fine) == []
    assert modes.eligible(store, now, change, fine | {"verdict": {"outcome": "Worse", "blocked": True}})
    assert modes.eligible(store, now, change, fine | {"checks": {"ok": True, "blocks_auto": True}})
    assert modes.eligible(store, now, change, fine | {"unknown_cost": True})
    assert modes.eligible(store, now, change | {"parent": "b0"}, fine)
    assert modes.eligible(store, now, change | {"revision": 0}, fine), "planned under an older decision"
    two = change | {"pack": pack | {"tokens": {"growth-card-pad": 16, "growth-card-gap": 8}}}
    assert modes.eligible(store, now, two, fine) and modes.forbidden({"kind": "patch"})
    assert modes.forbidden(change | {"pack": pack | {"strings": {"growth.empty.title": "Hello"}}})
    modes.activated(store, now)
    assert any("24 hours" in why for why in modes.eligible(store, now + 3600, change, fine))
    modes.candidate_failed(store, now)
    modes.candidate_failed(store, now)
    assert modes.state(store)["frozen"] and modes.eligible(store, now + 2 * 86400, change | {"evaluated_at": now + 2 * 86400}, fine)


def test_a_spacing_change_is_switched_on_verified_and_undone(desk):
    made = view(desk, "pack_try", {"token": "growth-card-pad", "px": 18})
    assert made["pack"]["css"] == {"--growth-card-pad": "18px"} and made["pack"]["pending"]
    assert view(desk, "pack_running", {"digest": made["pack"]["digest"], "rendered": True, "health": True, "recovery": True})["verified"]
    page = view(desk, "versions")
    assert page["tokens"]["growth-card-pad"]["now"] == 18 and not page["active"]["pending"] and page["undo"]
    back = view(desk, "pack_undo")
    assert back["active"] is None and back["records"][0]["kind"] == "rollback"
    with pytest.raises(ValueError):
        desk.watcher.page("pack_try", {"token": "growth-card-pad", "px": 900})
    with pytest.raises(ValueError):
        desk.watcher.page("pack_try", {"token": "font-size", "px": 12})


def test_a_change_that_never_showed_it_is_healthy_is_undone_at_the_next_start_and_freezes_auto(desk):
    made = view(desk, "pack_try", {"token": "growth-card-gap", "px": 10})
    assert made["pack"]["pending"]
    center.start(desk.store, desk.clock.now + 1)
    back = center.start(desk.store, desk.clock.now + 2)  # a second start without the page saying it is fine
    assert back["reverted"] and versions.active(center.FOLDER / "versions", "b1") is None
    assert "undone at start" in modes.state(desk.store)["frozen"]


def test_the_schedule_can_be_tried_without_starting_anything(desk):
    before = desk.store.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    day = view(desk, "schedule")
    assert day["day"] and day["day"][-1]["type"] == "idle" and day["rules"]["job_mins"] == 10
    assert desk.store.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == before
    paused = view(desk, "pause_until_tomorrow")
    assert planner.blocked(desk.store, desk.clock.now, {}, "watchlist")
    assert paused["day"][-1]["type"] == "idle"


def test_the_watchlist_is_off_and_asks_nobody_until_switched_on(desk, monkeypatch):
    asked = []
    monkeypatch.setattr(watchlist, "fetch", lambda *a, **k: asked.append(a) or {"status": 500, "headers": {}, "body": b""})
    view(desk, "watch_add", {"repo": "anomalyco/opencode", "feature": "activity timeline"})
    center.tick(desk.watcher, desk.clock.now)
    with pytest.raises(ValueError, match="off"):
        desk.watcher.page("watch_check", {"id": 1})
    assert asked == []


def test_the_month_adds_up_and_old_rows_say_their_tokens_were_never_recorded(desk):
    desk.db.execute("INSERT INTO usage (ts, source, model, tokens_in, tokens_out, cache_read, cache_write, provider, dollars) "
                    "VALUES (?, 'growth', 'old-model', 0, 0, 0, 0, 'Growth · Old', 0.02)", (desk.clock.now - 60,))
    run_id = ledger.open_run(desk.store, desk.clock.now, "review")
    made = ledger.attempt(desk.store, desk.clock.now, run_id, "code_review", "Service", "m", "api", held=40000)
    ledger.sent(desk.store, made, desk.clock.now)
    ledger.close(desk.store, made, desk.clock.now, "settled", usage=ledger.counts({"prompt_tokens": 900, "completion_tokens": 100}), cash=390)
    spend = desk.watcher.page("spend", {"range": "all"})
    assert spend["total"]["cash_microusd"] == 390 and spend["total"]["tokens"] == 1000 and spend["total"]["reported"] == 1
    assert spend["legacy"] == {"rows": 1, "dollars": 0.02, "tokens": "not recorded"}
    assert "390" in desk.watcher.page("export", {"range": "all"})["csv"]


def test_the_four_places_on_the_real_page(desk):
    desk.code.findings = [FOUND]
    desk.watcher.review()
    view(desk, "watch_add", {"repo": "anomalyco/opencode", "feature": "activity timeline"})
    run_id = view(desk, "runs")["items"][0]["run_id"]
    answers = {"growth": view(desk), "copy_text": True, "growth.receipt": view(desk, "receipt", {"run_id": run_id}),
               "growth.pack_active": {"pack": None},
               **{f"growth.{name}": view(desk, name) for name in ("overview", "runs", "versions", "connections", "schedule")}}
    with sync_playwright() as pw:
        browser = chromium(pw)
        for width, height in ((800, 720), (1440, 900)):
            page, errors = open_page(browser, width=width, height=height, answers=answers)
            page.set_default_timeout(4000)
            press(page, "#growth-button")
            expect(page.locator("#growth-modes [aria-checked='true']")).to_have_text("Observe")
            # A review finished and found something since the owner last said "seen": that is told, with its numbers
            expect(page.locator("#growth-since")).to_contain_text("Checked 2 of 2 checks in 1 review.")
            expect(page.locator("#growth-since")).to_contain_text("1 new finding.")
            expect(page.locator("#growth-since")).to_contain_text("No model was asked.")
            expect(page.locator("#growth-since-actions button").first).to_have_text("Look at the new finding")
            expect(page.locator("#growth-seen")).to_be_visible()
            assert "Nothing new" not in page.inner_text("#growth-over")
            expect(page.locator("#growth-line-text")).to_contain_text("no request to a model")
            assert page.locator("#growth-cards > .growth-card").count() == 1, "what was here before is still on Overview"
            page.hover("#growth-modes button:has-text('Auto')")
            expect(page.locator("#growth-mode-why")).to_contain_text("Not available yet")
            page.click("#growth-modes button:has-text('Auto')", force=True)
            expect(page.locator("#growth-said")).to_contain_text("Auto is not available yet")
            assert not any(call[1] == "mode" for call in page.evaluate("window.calls") if call[0] == "growth"), "a mode that can't be used asks nothing"

            page.click("#growth-tabs [data-growth-tab='activity']")
            expect(page.locator("#growth-content")).to_be_hidden()
            rows = page.locator("#growth-runs .growth-row")
            expect(rows).to_have_count(1)
            expect(rows.first).to_contain_text("no model")
            page.click("#growth-runs .growth-open")
            expect(page.locator("#growth-runs .growth-receipt li").first).to_have_text("Asked for · +0 ms")
            expect(page.locator("#growth-runs .growth-receipt")).to_contain_text("Local checks · no model · $0")
            page.screenshot(path=str(PICTURES / f"activity-{width}.png"), full_page=True)

            page.click("#growth-tabs [data-growth-tab='versions']")
            expect(page.locator("#growth-running")).to_contain_text("Running now: build b1")
            expect(page.locator("#growth-candidates")).to_contain_text("No candidates")
            assert page.locator("#growth-token option").count() == len(versions.TOKENS)
            page.screenshot(path=str(PICTURES / f"versions-{width}.png"), full_page=True)

            page.click("#growth-tabs [data-growth-tab='connections']")
            expect(page.locator("#growth-who .growth-row")).to_have_count(7)
            expect(page.locator("#growth-profile")).to_contain_text("at most $0.00 a run")
            expect(page.locator("#growth-watched")).to_contain_text("anomalyco/opencode")
            page.click("#growth-watched button:has-text('Check now')", force=True)
            expect(page.locator("#growth-said")).to_contain_text("The watchlist is off")
            page.keyboard.press("Tab")
            page.screenshot(path=str(PICTURES / f"connections-{width}.png"), full_page=True)

            page.click("#growth-tabs [data-growth-tab='overview']")
            expect(page.locator("#growth-content")).to_be_visible()
            page.screenshot(path=str(PICTURES / f"overview-{width}.png"), full_page=True)
            wide = page.evaluate("document.querySelector('#growth').scrollWidth - document.querySelector('#growth').clientWidth")
            assert wide <= 1, f"nothing sticks out sideways at {width}"
            assert errors == [], errors
            page.close()
        browser.close()


# Could a coding tool review by itself? (ticket 06)

def tools_found(store, now, state, backend=None, **more):
    """What Detect would have noted: one tool in this state, and the place to run code."""
    row = {"name": "opencode", "title": "OpenCode", "state": state, "version": more.get("version"), "blockers": more.get("blockers", [])}
    store.execute("UPDATE detected SET at=?, tools=?, backend=?",
                  (now, json.dumps([row]), json.dumps(backend or {"verified": False, "kind": "", "why": "Docker isn't running."})))


def gate(answer, name):
    return next(one for one in answer["gates"] if one["gate"] == name)


def test_a_tool_that_is_not_there_is_named_as_missing_and_never_called_connected(room):  # noqa: F811
    store, now = room.store, room.clock.now
    answer = center.agent_check(store, now, "opencode")
    assert answer["would_start"] is False and "choose Detect first" in gate(answer, "The tool")["why"]
    tools_found(store, now, "missing")
    answer = center.agent_check(store, now, "opencode")
    assert gate(answer, "The tool") == {"gate": "The tool", "ok": False,
                                       "why": "OpenCode isn't installed on this PC (no program named opencode was found)."}
    assert gate(answer, "A closed-off place to run it")["why"] == "Docker isn't running."
    assert answer["would_start"] is False and all(isinstance(one["why"], str) and one["why"] for one in answer["gates"])


@pytest.mark.parametrize("state, more, said", [
    ("needs_sign_in", {"version": "1.4.2"}, "nobody is signed in"),
    ("policy_blocked", {"version": "1.4.2", "blockers": ["This version shows no --agent option."]}, "no --agent option"),
    ("installed", {}, "its version is unknown"),
])
def test_each_reason_a_tool_cannot_be_used_has_its_own_sentence(room, state, more, said):  # noqa: F811
    tools_found(room.store, room.clock.now, state, **more)
    answer = center.agent_check(room.store, room.clock.now, "opencode")
    assert said in gate(answer, "The tool")["why"] and answer["would_start"] is False


def test_a_found_tool_with_a_closed_off_place_still_does_not_start_without_a_launcher_and_a_held_cost(room):  # noqa: F811
    store, now = room.store, room.clock.now
    tools_found(store, now, "untested", {"verified": True, "kind": "docker", "why": ""}, version="1.4.2")
    answer = center.agent_check(store, now, "opencode")
    assert gate(answer, "The tool")["ok"] and "never given a job" in gate(answer, "The tool")["why"]
    assert gate(answer, "A closed-off place to run it") == {"gate": "A closed-off place to run it", "ok": True, "why": "Found (docker)."}
    assert gate(answer, "A cost Jarvis can hold at $0")["ok"] is False
    assert gate(answer, "A confined launcher in this build")["ok"] is False
    assert answer["would_start"] is False, "found and sandboxed is not the same as allowed to run"
    assert center.mode_facts(store)["connector"] is False and center.mode_facts(store)["launcher"] is False
    assert store.execute("SELECT COUNT(*) FROM runtime_permits").fetchone()[0] == 0, "asking issues no permit"
    assert store.execute("SELECT COUNT(*) FROM model_attempts").fetchone()[0] == 0, "and sends nothing"

    tools_found(store, now - center.DETECT_SECS - 1, "untested", {"verified": True, "kind": "docker", "why": ""}, version="1.4.2")
    stale = center.agent_check(store, now, "opencode")  # an old look is not trusted
    assert not gate(stale, "The tool")["ok"] and not gate(stale, "A closed-off place to run it")["ok"]


def test_the_brief_can_be_pasted_by_hand_and_holds_nothing_of_the_owner(room):  # noqa: F811
    answer = center.agent_check(room.store, room.clock.now, "opencode")
    brief = answer["handoff"]
    assert brief.startswith("Brief for OpenCode (review)") and "Jarvis did not run this" in brief
    assert "def average(numbers):" in brief and "Change nothing, run nothing" in brief
    assert not handoff.SECRET.search(brief) and not handoff.MACHINE_PATH.search(brief)
    with pytest.raises(ValueError):
        center.agent_check(room.store, room.clock.now, "some-other-tool")


def test_the_room_answers_could_it_review_through_its_own_action(room):  # noqa: F811
    tools_found(room.store, room.clock.now, "missing")
    page = room.watcher.page("agent_check", {"name": "opencode", "operation_id": "op-agent-1"})
    assert page["agent"]["title"] == "OpenCode" and page["agent"]["would_start"] is False
    assert [tool["name"] for tool in page["tools"]] == ["opencode"], "the Connections place is drawn along"
    assert "agent_check" in center.COMMANDS

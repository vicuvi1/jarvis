"""The Growth room's four places on the real watcher (packets 01 to 04, 10, 11, 13): receipts for every review,
coverage that says what it could not look at, the mode, the schedule, a spacing change with its undo, and the
real page in a browser. A temporary profile, a pretend clock, no model and no network."""
import base64
import io
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from plugins.growth import center, code_review, ledger, modes, planner, reviews, versions, watchlist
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
            expect(page.locator("#growth-news")).to_contain_text("Nothing new since you last looked")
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
            expect(page.locator("#growth-candidates")).to_have_text(answers["growth.versions"]["prepare_why"])
            assert page.locator("#growth-token option").count() == len(versions.TOKENS)
            page.screenshot(path=str(PICTURES / f"versions-{width}.png"), full_page=True)

            page.click("#growth-tabs [data-growth-tab='connections']")
            expect(page.locator("#growth-who .growth-row")).to_have_count(7)
            expect(page.locator("#growth-profile")).to_contain_text("at most $0.00 a run")
            expect(page.locator("#growth-watched")).to_contain_text("anomalyco/opencode")
            page.click("#growth-watched button:has-text('Check now')", force=True)
            expect(page.locator("#growth-said")).to_contain_text("The watchlist is off")
            page.keyboard.press("Tab")
            if width != 800:  # at 800 the picture is the fuller one of the test below
                page.screenshot(path=str(PICTURES / f"connections-{width}.png"), full_page=True)

            page.click("#growth-tabs [data-growth-tab='overview']")
            expect(page.locator("#growth-content")).to_be_visible()
            if width != 800:
                page.screenshot(path=str(PICTURES / f"overview-{width}.png"), full_page=True)
            wide = page.evaluate("document.querySelector('#growth').scrollWidth - document.querySelector('#growth').clientWidth")
            assert wide <= 1, f"nothing sticks out sideways at {width}"
            assert errors == [], errors
            page.close()
        browser.close()


def picture(colour, sticks_out):
    """A made-up screen as a PNG data URL: a card, and a block that sticks out of it or not."""
    from PIL import Image, ImageDraw

    made = Image.new("RGB", (480, 270), (24, 26, 32))
    draw = ImageDraw.Draw(made)
    draw.rectangle((40, 40, 440, 230), outline=(120, 124, 135), width=2)
    draw.rectangle((60, 110, 470 if sticks_out else 420, 160), fill=colour)
    kept = io.BytesIO()
    made.save(kept, "PNG")
    return "data:image/png;base64," + base64.b64encode(kept.getvalue()).decode()


CANDIDATE = {"id": 1, "kind": "screen", "candidate": "c-7f3a", "fingerprint": "ui.sticks_out|growth|800", "rule": "ui.sticks_out",
             "title": "The model chooser sticks out of its card at 800 pixels", "where": "ui/web/growth.css", "stage": "ready", "outcome": "improved",
             "why": "The problem is gone on the screens.", "files": ["ui/web/growth.css"], "added": 2, "removed": 1, "tests": {"checked": 4, "problems": 0},
             "asked": 1, "made": 1, "changed": 1, "exported": None, "declined": None}
CARD = {"candidate": "c-7f3a", "stage": "ready", "title": CANDIDATE["title"], "where": "ui/web/growth.css",
        "what": ["ui/web/growth.css: 2 lines added, 1 removed.", "The chooser may shrink to the width of its card."],
        "why": CANDIDATE["title"] + ". It is 38 pixels wider than the card.",
        "evidence": ["Ready for you to read: the problem is gone on the screens.", "On the unchanged screens: 4 checks done, 1 problems seen.",
                     "With the change: 4 checks done, 0 problems seen."],
        "risks": ["A model wrote this change. Read it before you use it."], "undo": "Nothing was changed, so there is nothing to undo.",
        "diff": "--- a/ui/web/growth.css\n+++ b/ui/web/growth.css\n@@ -1,2 +1,3 @@\n-#growth select { width: 420px; }\n"
                "+#growth select { max-width: 100%; }\n+#growth label { min-width: 0; }\n",
        "kind": "screen", "pictures": {"base": ["journey-01.png", "journey-02.png"], "candidate": ["journey-01.png"]}, "run_id": "g0123456789ab"}
# The stand-in answers the same for every value, so the two pictures of a walk are told apart here.
TWO_PICTURES = """([before, after]) => {
  const real = window.pywebview.api;
  window.pywebview = {api: new Proxy({}, {get: (_, name) => name !== "growth" ? real[name] : (action, value) => {
    if (action !== "evidence") return real.growth(action, value);
    window.calls.push(["growth", action, value]);
    return Promise.resolve({image: value.side === "base" ? before : after});
  }})};
}"""


def sent(page, action):
    """What the page sent for one action, without the command's own id and revision."""
    found = [call[2] for call in page.evaluate("window.calls") if call[0] == "growth" and call[1] == action]
    return [{key: value for key, value in (one or {}).items() if key not in ("operation_id", "expected_revision")} for one in found]


def sideways(page):
    return page.evaluate("document.querySelector('#growth').scrollWidth - document.querySelector('#growth').clientWidth")


def widest(page):
    """For the message of a failed check: what reaches furthest past the room's right edge."""
    return page.evaluate("""() => {
        const edge = document.querySelector('#growth').getBoundingClientRect().right;
        return [...document.querySelectorAll('#growth *')].filter(one => one.getBoundingClientRect().right > edge + 1).slice(0, 6)
            .map(one => one.tagName + '#' + one.id + '.' + one.className + ' ' + Math.round(one.getBoundingClientRect().right - edge));
    }""")


def test_what_was_tested_a_candidate_and_the_routes_on_the_real_page(desk):
    """The made-up parts: the candidate (none can be made in a test), the two pack records' walk pictures, and
    `mark` on accounts and on a role's saved route, which plugins/growth/center.py does not send yet."""
    desk.code.findings = [FOUND]
    desk.watcher.review()
    now = desk.clock.now
    marks = {one["id"]: one["mark"] for one in center.route_list(desk.store, desk.watcher.settings(), now)}
    haiku, sonnet, opus = list(marks)[:3]
    view(desk, "assign", {"role": "code_review", "value": {"routes": ["rules", haiku], "marks": {haiku: marks[haiku]}}})
    for token, px in (("growth-card-pad", 18), ("growth-card-gap", 10)):
        made = view(desk, "pack_try", {"token": token, "px": px})
        view(desk, "pack_running", {"digest": made["pack"]["digest"], "rendered": True, "health": True, "recovery": True})
        desk.clock.now += 3600
    overview = view(desk, "overview")
    overview |= {"tested": {"code": 5, "screens": 0, "screens_all": 4, "from_build": False, "why": "No browser for the screens was found on this PC.",
                            "words": "5 code checks · 0 of 4 screens tested"}, "heartbeat": now, "next_job": {"at": None, "type": "", "why": "Nothing is due"},
                 "source": {"observed": "3fa9c2d17b4e", "since": now - 600, "files": 681, "looked": now, "unknown": False, "reviewed": "77aa01bc93de",
                            "reviewed_at": now - 86400, "waiting": True}}
    overview["matrix"]["rows"][1] |= {"state": "skipped", "skipped_why": "no browser", "words": "Could not be checked: no browser", "last_run": now}
    overview["matrix"]["noisy"] = [{"rule": "ui.contrast.low", "shown": 9, "adopted": 0, "dismissed": 7, "fixed": 0, "noisy": True,
                                    "why": "Turned down 7 of 9 times.", "last": now}]
    pages = view(desk, "versions")
    packs = {one["artifact_digest"]: one["summary"] for one in pages["records"] if one["kind"] == "pack"}
    assert len(packs) == 2 and all(packs.values())
    pages |= {"prepared": [CANDIDATE, CANDIDATE | {"id": 2, "candidate": None, "stage": "stopped", "title": "A second one", "why": "Stopped by you."}]}
    links = view(desk, "connections")
    for one in links["accounts"]:
        one["mark"] = marks[one["id"]] if one["id"] != opus else ""
    code_review = next(role for role in links["assignments"]["roles"] if role["role"] == "code_review")
    assert [one["id"] for one in code_review["routes"]] == ["rules", haiku]
    code_review["routes"][1]["mark"] = marks[haiku]
    links |= {"backend": {"verified": True, "kind": "browser", "why": "", "only": "stylesheets"},
              "worker": {"ready": False, "model": "", "why": "No model on this PC is chosen as the reviewer."}}
    answers = {"growth": view(desk), "growth.pack_active": {"pack": None}, "growth.overview": overview, "growth.versions": pages,
               "growth.connections": links, "growth.candidate": CARD, "growth.runs": view(desk, "runs"),
               "growth.candidate_export": pages | {"prepared": [CANDIDATE | {"exported": now}],
                                                   "decided": {"folder": "Documents › Jarvis › Growth patches", "patch": "c-7f3a.patch", "notes": "c-7f3a.txt"}},
               **{f"growth.{name}": links for name in ("assign", "workshop_image", "profile")}}
    image = "python@sha256:" + "a" * 64
    with sync_playwright() as pw:
        browser = chromium(pw)
        for width, height in ((800, 720), (520, 600)):
            page, errors = open_page(browser, width=width, height=height, answers=answers)
            page.set_default_timeout(4000)
            page.evaluate(TWO_PICTURES, [picture((200, 70, 70), True), picture((70, 170, 110), False)])
            press(page, "#growth-button")
            expect(page.locator("#growth-tested")).to_have_text("5 code checks · 0 of 4 screens tested.")
            expect(page.locator("#growth-tested-why")).to_contain_text("No browser for the screens was found")
            expect(page.locator("#growth-mode-waits p").first).to_have_text("Prepare waits for:")
            assert page.locator("#growth-mode-waits p").count() == 1 + len(overview["modes"][2]["missing"])
            expect(page.locator("#growth-areas-words")).to_contain_text("areas checked in the last week")
            expect(page.locator("#growth-areas-rows")).to_be_hidden()
            page.focus("#growth-areas summary")
            page.keyboard.press("Enter")
            expect(page.locator("#growth-areas-rows .growth-row")).to_have_count(len(overview["matrix"]["rows"]))
            expect(page.locator("#growth-areas-rows .growth-row").nth(1)).to_contain_text("Could not be checked: no browser")
            expect(page.locator("#growth-noisy")).to_have_text("Noisy rule ui.contrast.low: Turned down 7 of 9 times.")
            expect(page.locator("#growth-alive")).to_contain_text("681 files, fingerprint 3fa9c2d17b4e…; changed since")
            expect(page.locator("#growth-alive")).to_contain_text("waiting to be reviewed")
            expect(page.locator("#growth-alive")).to_contain_text("Nothing is planned to start. Reason: " + overview["next_job"]["why"])
            assert sideways(page) <= 1, f"Overview sticks out sideways at {width}: {widest(page)}"
            if width == 800:
                page.screenshot(path=str(PICTURES / "overview-800.png"), full_page=True)

            page.click("#growth-tabs [data-growth-tab='versions']")
            expect(page.locator("#growth-diff-sides .growth-row")).to_have_count(2)
            expect(page.locator("#growth-diff-sides .growth-row").first).to_contain_text("Earlier")
            expect(page.locator("#growth-diff-sides .growth-row").first).to_contain_text("growth-card-pad")
            expect(page.locator("#growth-diff-sides .growth-row").last).to_contain_text("growth-card-gap")
            rows = page.locator("#growth-candidates > .growth-row")
            expect(rows).to_have_count(2)
            expect(rows.first).to_contain_text("Ready for you to read")
            expect(rows.first).to_contain_text("+2 −1 in ui/web/growth.css")
            page.click("#growth-candidates button[aria-label='Open: A second one']", force=True)
            expect(page.locator("#growth-said")).to_contain_text("Nothing was made for this one")
            assert sent(page, "candidate") == [], "a row without a candidate asks nothing"
            page.focus("#growth-candidates button[data-candidate='c-7f3a']")
            page.keyboard.press("Enter")
            inspect = page.locator("#growth-candidates .growth-inspect")
            expect(inspect).to_be_focused()
            assert inspect.locator("[role='heading']").all_text_contents() == ["What changes", "Why", "Evidence", "Risks", "Undo", "Before and after", "The change"]
            expect(inspect).to_contain_text("Jarvis never applies a candidate")
            expect(inspect.locator(".growth-added")).to_have_count(2)
            expect(inspect.locator(".growth-removed")).to_have_count(1)
            assert inspect.locator("button", has_text="Apply").count() == 0
            expect(inspect.locator(".growth-compare")).to_have_count(1)  # only the screen with a picture on both sides
            expect(inspect.locator(".growth-wipe img")).to_have_count(2)
            assert [one["side"] for one in sent(page, "evidence")] == ["base", "candidate"]
            slider = inspect.locator("input[type='range']")
            wipe = "getComputedStyle(document.querySelector('#growth .growth-wipe')).getPropertyValue('--growth-wipe')"
            slider.focus()
            page.keyboard.press("ArrowLeft")
            assert slider.input_value() == "99" and page.evaluate(wipe) == "99%"
            page.keyboard.press("Home")
            expect(inspect.locator("button", has_text="Before")).to_have_attribute("aria-pressed", "true")
            assert page.evaluate("getComputedStyle(document.querySelector('#growth .growth-after')).clipPath") == "inset(0px 100% 0px 0px)"
            inspect.locator("button", has_text="After").focus()
            page.keyboard.press("Enter")
            assert slider.input_value() == "100" and page.evaluate(wipe) == "100%"
            expect(inspect.locator("button", has_text="After")).to_have_attribute("aria-pressed", "true")
            assert sideways(page) <= 1, f"the open candidate sticks out sideways at {width}: {widest(page)}"
            if width == 800:
                slider.fill("55")
                page.screenshot(path=str(PICTURES / "versions-candidate-800.png"), full_page=True)
            page.keyboard.press("Escape")
            expect(inspect).to_have_count(0)
            expect(page.locator("#growth-candidates button[data-candidate='c-7f3a']")).to_be_focused()
            page.keyboard.press("Enter")
            inspect.locator("button", has_text="Export as a patch").click()
            expect(page.locator("#growth-said")).to_have_text("Saved as c-7f3a.patch in Documents › Jarvis › Growth patches. Nothing in Jarvis was changed.")
            assert sent(page, "candidate_export") == [{"id": "c-7f3a"}]
            expect(page.locator("#growth-candidates > .growth-row").first).to_contain_text("exported")
            page.keyboard.press("Enter")  # the focus is back on its Open button
            inspect.locator("button", has_text="Export as a patch").click(force=True)
            expect(page.locator("#growth-said")).to_have_text("It was already exported.")
            assert len(sent(page, "candidate_export")) == 1

            page.click("#growth-tabs [data-growth-tab='connections']")
            expect(page.locator("#growth-needs")).to_contain_text("A browser on this PC, for stylesheets only.")
            expect(page.locator("#growth-needs")).to_contain_text("No model on this PC is chosen as the reviewer.")
            page.fill("#growth-image-name", image)
            page.keyboard.press("Enter")
            expect(page.locator("#growth-said")).to_have_text("The image is saved. Nothing was downloaded.")
            page.focus("#growth-who button[aria-label='Move up: Claude · claude-haiku-5-5, Code review']")
            page.keyboard.press("Enter")
            expect(page.locator("#growth-said")).to_contain_text("is tried earlier for Code review")
            page.click("#growth-who button[aria-label='Remove: Claude · claude-haiku-5-5, Code review']")
            expect(page.locator("#growth-said")).to_contain_text("is no longer used for Code review")
            page.click("#growth-who button[aria-label='Remove: Local rules, Triage']", force=True)
            expect(page.locator("#growth-said")).to_contain_text("The local checks are what is used")
            page.select_option("#growth-who select[aria-label='A model to add to Triage']", opus)
            page.click("#growth-who button[aria-label='Add to Triage']")
            expect(page.locator("#growth-said")).to_contain_text("the PC did not send its mark")
            page.select_option("#growth-who select[aria-label='A model to add to Triage']", sonnet)
            page.click("#growth-who button[aria-label='Add to Triage']")
            expect(page.locator("#growth-said")).to_contain_text("was added to Triage")
            page.click("#growth-limits-box summary")
            page.select_option("#growth-profile-name", "economy")
            page.click("#growth-profile-form button")
            expect(page.locator("#growth-said")).to_contain_text("Fill in every limit first")
            for name, typed in (("run", "0.05"), ("day", "0.5"), ("month", "5"), ("tokens_day", "50000"), ("requests_day", "10"), ("busy_secs", "600"), ("retries", "1")):
                page.fill(f"#growth-limit-{name}", typed)
            page.click("#growth-profile-form button")
            expect(page.locator("#growth-said")).to_have_text("The profile is saved.")
            assert sideways(page) <= 1, f"Connections sticks out sideways at {width}: {widest(page)}"
            if width == 800:
                page.screenshot(path=str(PICTURES / "connections-800.png"), full_page=True)

            page.evaluate("document.dispatchEvent(new CustomEvent('growth-place', {detail: 'activity'}))")
            expect(page.locator("#growth-activity")).to_be_visible()
            asked = len(sent(page, "runs"))
            page.evaluate("document.dispatchEvent(new Event('growth-changed'))")
            page.wait_for_function(f"window.calls.filter(call => call[0] === 'growth' && call[1] === 'runs').length > {asked}")
            assert len(sent(page, "pack_active")) == 2, "at the start and when the tray said something changed"
            assert errors == [], errors
            assigned, images, profiles = sent(page, "assign"), sent(page, "workshop_image"), sent(page, "profile")
            page.close()
        browser.close()
    kept = {"max_context": 9000, "data_classes": [], "budget": {"run": 0, "day": 0, "month": 0},
            "quotas": {"attempts_day": 0, "tokens_day": 0, "tokens_in": 8000, "tokens_out": 1000, "retries": 1, "active_runs": 1}}
    assert assigned == [{"role": "code_review", "value": {"routes": [haiku, "rules"], "marks": {haiku: marks[haiku]}} | kept},
                        {"role": "code_review", "value": {"routes": ["rules"], "marks": {}} | kept},
                        {"role": "triage", "value": {"routes": ["rules", sonnet], "marks": {sonnet: marks[sonnet]}} | kept}]
    assert images == [{"image": image}]
    assert profiles == [{"name": "economy", "limits": {"subscription": False, "zero_price": False, "run": 0.05, "day": 0.5, "month": 5,
                                                       "tokens_day": 50000, "requests_day": 10, "busy_secs": 600, "retries": 1}}]
    for one in assigned:  # the PC takes exactly what the page sent
        view(desk, "assign", one)
    assert center.coordinator.image(desk.watcher) == "" and view(desk, "workshop_image", images[0])["workshop_image"] == image
    assert view(desk, "profile", profiles[0])["assignments"]["profile"]["limits"] == {"run": 50000, "day": 500000, "month": 5000000}


def timed_edge(desk, delay, n=20):
    desk.db.executemany(
        """INSERT INTO turns (ts,how,route,build,language,tts_engine,text_kept,endpoint_ms,answer_synthesis_ms,
           answer_ms,answer_output_ms,answered_by) VALUES (?, 'voice','model','b1','ro','edge',1,250,500,?,?,'model')""",
        [(desk.clock.now, 480 + delay, 500 + delay)] * n)


def test_room_writes_learning_and_rolls_back_only_after_matching_slow_replies(desk):
    from core.settings import Settings

    prefs = Settings(desk.db)
    prefs.set("edge_rate", "+0%")
    timed_edge(desk, 350)
    data = view(desk, "overview")
    assert data["voice_health"]["median"] == 1100
    assert data["voice_health"]["findings"]
    rule = next(r for r in data["proposals"] if r["kind"] == "voice_speed")
    with pytest.raises(ValueError):
        view(desk, "apply_learning", {"rule": rule | {"payload": {"value": "+50%"}}})
    assert view(desk, "apply_learning", {"rule": rule})["changed"] == "edge_rate"
    assert prefs.get("edge_rate") == "+10%"
    assert view(desk, "overview")["learned"][0]["id"] == rule["id"]
    desk.clock.now += 60
    timed_edge(desk, 900, 19)
    assert not desk.watcher.check_voice()
    assert view(desk, "voice_status")["voice_trial"]["n"] == 19
    timed_edge(desk, 900, 1)
    desk.app.private = True
    assert not desk.watcher.check_voice()
    desk.app.private = False
    assert desk.watcher.check_voice()
    assert prefs.get("edge_rate") == "+0%"
    assert view(desk, "voice_status")["voice_trial"]["status"] == "rolled back"
    assert not desk.watcher.check_voice()


def test_undo_keeps_later_edits_and_ignores_hidden_words(desk):
    from core.settings import Settings

    prefs = Settings(desk.db)
    prefs.set("custom_words", "Pavel")
    desk.db.executemany("INSERT INTO turns(text,text_kept) VALUES (?,?)",
                        [("Deschide Ștefan", 1), ("Ștefan", 1), ("Hidden", 0), ("Hidden", 0), ("Once Once", 1)])
    rule = next(r for r in view(desk, "overview")["proposals"] if r["kind"] == "vocabulary")
    assert rule["payload"]["words"] == ["Ștefan"]
    view(desk, "apply_learning", {"rule": rule})
    assert prefs.get("custom_words") == "Pavel, Ștefan"
    prefs.set("custom_words", "Pavel, Ștefan, Mihai")
    view(desk, "undo_learning", {"id": rule["id"]})
    assert prefs.get("custom_words") == "Pavel, Mihai"


def test_local_voice_review_deduplicates_and_never_uses_a_model(desk):
    timed_edge(desk, 1100, 4)
    desk.watcher.check_voice()
    desk.watcher.check_voice()
    runs = view(desk, "runs")["items"]
    assert len(runs) == 1 and runs[0]["kind"] == "voice check"
    assert "4 model replies" in runs[0]["why"] and runs[0]["cost"]["attempts"] == 0
    desk.clock.now += 86401
    desk.watcher.check_voice()
    assert len(view(desk, "runs")["items"]) == 1
    timed_edge(desk, 1100, 1)
    view(desk, "review_auto", False)
    desk.watcher.check_voice()
    assert len(view(desk, "runs")["items"]) == 1


def test_voice_trial_preserves_manual_rate_and_ignores_different_routes(desk):
    from core.settings import Settings

    prefs = Settings(desk.db)
    prefs.set("edge_rate", "+6%")
    timed_edge(desk, 250)
    rule = next(r for r in view(desk, "overview")["proposals"] if r["kind"] == "voice_speed")
    view(desk, "apply_learning", {"rule": rule})
    desk.clock.now += 10
    timed_edge(desk, 1300)
    desk.db.execute("UPDATE turns SET route='instant' WHERE ts=?", (desk.clock.now,))
    assert not desk.watcher.check_voice()
    assert view(desk, "voice_status")["voice_trial"]["n"] == 0
    prefs.set("edge_rate", "+15%")
    timed_edge(desk, 1500)
    assert not desk.watcher.check_voice()
    assert prefs.get("edge_rate") == "+15%"
    view(desk, "undo_learning", {"id": rule["id"]})
    assert prefs.get("edge_rate") == "+15%"


def test_voice_insights_and_running_receipt_update_without_reopening(desk):
    timed_edge(desk, 600, 20)
    desk.db.execute("UPDATE turns SET text='never-copy-my-words', reply='private-reply'")
    now = desk.clock.now
    run_id = ledger.open_run(desk.store, now, "review", "voice", "b1")
    ledger.append(desk.store, run_id, "claimed", now)
    ledger.append(desk.store, run_id, "inspecting", now)
    answers = {"growth": view(desk), "growth.overview": view(desk, "overview"), "copy_text": True,
               "growth.runs": view(desk, "runs"), "growth.receipt": view(desk, "receipt", {"run_id": run_id})}
    ledger.append(desk.store, run_id, "done", now + 1, {"why": "Voice check complete"})
    done = view(desk, "receipt", {"run_id": run_id})
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=1080, height=800, answers=answers)
        press(page, "#growth-button")
        page.click("#growth-voice-insights summary")
        expect(page.locator("#growth-voice-health")).to_contain_text("1.35 s median")
        expect(page.locator("#growth-voice-health")).to_contain_text("20 model replies")
        page.click("#growth-voice-copy")
        expect(page.locator("#growth-voice-copied")).to_contain_text("Copied timings")
        report = page.evaluate("window.calls.find(call => call[0] === 'copy_text')[1]")
        assert "1350 ms" in report and "never-copy-my-words" not in report and "private-reply" not in report
        page.click("#growth-tabs [data-growth-tab='activity']")
        expect(page.locator("#growth-live")).to_contain_text("inspecting")
        page.click("#growth-runs .growth-open")
        expect(page.locator("#growth-runs .growth-receipt")).to_be_visible()
        page.evaluate("data => window.sampleAnswers['growth.receipt'] = data", done)
        expect(page.locator("#growth-runs .growth-receipt")).to_contain_text("Voice check complete", timeout=11000)
        expect(page.locator("#growth-runs .growth-open")).to_have_attribute("aria-expanded", "true")
        assert not errors
        browser.close()


@pytest.mark.parametrize("delay, outcome", [(450, "kept"), (1500, "rolled back")])
def test_first_clause_trial_measures_actual_buffering_and_never_mixes_providers(desk, delay, outcome):
    from core.settings import Settings

    prefs = Settings(desk.db)
    prefs.set("speech_chunking", "current")
    prefs.set("edge_rate", "+0%")

    def replies(mode, duration, engine="edge", n=20):
        desk.clock.now += 1
        desk.db.executemany(
            """INSERT INTO turns (ts,how,route,build,language,tts_engine,text_kept,answer_text_ms,
               answer_synthesis_ms,answer_output_ms,speech_chunking)
               VALUES (?, 'voice','model','b1','ro',?,1,100,?,?,?)""",
            [(desk.clock.now, engine, duration - 100, duration + 100, mode)] * n)

    replies("current", 900, n=19)
    assert not any(r["kind"] == "first_clause" for r in view(desk, "overview")["proposals"])
    replies("current", 900, n=1)
    rule = next(r for r in view(desk, "overview")["proposals"] if r["kind"] == "first_clause")
    assert view(desk, "apply_learning", {"rule": rule})["changed"] == "speech_chunking"
    assert prefs.get("speech_chunking") == "first_clause"
    assert not any(r["kind"] == "voice_speed" for r in view(desk, "overview")["proposals"])
    replies("first_clause", 2000, "cartesia")
    replies("current", 1000)
    assert not desk.watcher.check_voice()
    replies("first_clause", delay)
    assert desk.watcher.check_voice() == ("speech_chunking" if outcome == "rolled back" else False)
    trial = view(desk, "voice_status")["voice_trial"]
    assert trial["status"] == outcome and trial["before"] == 900 and trial["after"] == delay
    assert prefs.get("speech_chunking") == ("current" if outcome == "rolled back" else "first_clause")
    assert prefs.get("edge_rate") == "+0%"
    if outcome == "rolled back":
        assert "restored 1 voice setting" in view(desk, "overview")["morning"]["words"]
        assert rule not in view(desk, "overview")["proposals"]

"""Round 3, brief 09: issues by code and source, decisions that survive new wording, feedback from the
phone that is counted with what Jarvis noticed itself, and two builds compared only when they can be.
Invented turns in a temporary database; no model, no network."""
import hashlib
import time

from core import retention
from plugins.growth import compare, ideas, issues, report
from tests.test_growth import room, sample  # noqa: F401
from ui.growth import growth

DAY = 86400
A, B = 1, 2  # two phones


def phone_turn(db, ts, build="latest", how="phone", **more):
    columns = {"ts": ts, "how": how, "text": "invented " + hashlib.sha256(str(ts).encode()).hexdigest(), "reply": "OK", "answered_by": "Claude", "build": build, **more}
    marks = ", ".join("?" * len(columns))
    return db.execute(f"INSERT INTO turns ({', '.join(columns)}) VALUES ({marks})", tuple(columns.values())).lastrowid


def answered(r, ts, name, device=A, source="phone_turns", tags=(), **turn):
    """One completed phone answer in the talk log and told to Growth, with the user's tags."""
    number = phone_turn(r.db, ts, **turn)
    event = {"do": "answered", "device": device, "answer": name, "source": source, "asked": ts}
    issues.take(r.db, r.store, event, ts + 1)
    assert event["ok"]
    for tag in tags:
        tagged = {"do": "add", "device": device, "answer": name, "tag": tag}
        issues.take(r.db, r.store, tagged, ts + 2)
        assert tagged["ok"] and tag in tagged["given"]
    return number


def on(r):
    assert growth(r.app, "feedback", True)["feedback"] == {"on": True, "tags": 0}


def view(r):
    r.watcher.checked = None
    return growth(r.app, "view")


def test_a_decision_made_under_the_old_words_holds_and_new_words_change_nothing(room, monkeypatch):  # noqa: F811
    sample(room.db)
    first = view(room)
    noise = next(one for one in first["ideas"] if one["code"] == "not_understood")
    assert noise["title"] == "Check the microphone and background noise" and noise["source"] == "desk_wake"
    old = hashlib.sha256(b"Nothing understood:check the microphone and background noise").hexdigest()
    setup = hashlib.sha256(b"Setup:check setup for google").hexdigest()
    for key in (old, setup, "a-decision-nobody-knows-any-more"):
        room.store.execute("INSERT INTO ideas VALUES (?, NULL)", (key,))
    codes = [one["code"] for one in view(room)["ideas"]]
    assert "not_understood" not in codes and "setup" not in codes and len(codes) == len(first["ideas"]) - 2

    slow = next(one for one in view(room)["ideas"] if one["code"] == "slow")
    assert growth(room.app, "never", slow["key"])["ideas"] != []
    monkeypatch.setitem(ideas.SUGGEST, "Nothing understood", "Look at the room's noise")
    monkeypatch.setitem(ideas.TITLES, "slow", "Spend less time {}")
    monkeypatch.setitem(ideas.TITLES, "setup", "Set up {}")
    monkeypatch.setattr(ideas, "MEASURE", "Find the slow step")
    after = [one["code"] for one in view(room)["ideas"]]
    assert not {"not_understood", "setup", "slow"} & set(after), "renamed, and still hidden"
    kept = {key for key, in room.store.execute("SELECT key FROM ideas")}
    assert {old, setup, "a-decision-nobody-knows-any-more", slow["key"]} <= kept
    assert not any("slow" in key or "microphone" in key for key in kept), "only opaque keys are saved"


def test_remind_me_next_week_brings_it_back_once(room, monkeypatch):  # noqa: F811
    now = time.time()
    on(room)
    for i in range(24):
        answered(room, now - 3 * DAY + i * 60, f"a{i}", tags=("too_slow",) if i < 6 else ())
    issue = view(room)["ideas"][0]
    assert issue["finding"] == "Taking turns was slow on 6 of 24 replies."
    assert growth(room.app, "later", issue["key"])["ideas"] == []
    assert view(room)["ideas"] == []
    later = now + 3 * DAY  # the week of hiding is not over, the turns are still in the window
    monkeypatch.setattr(time, "time", lambda: later)
    assert view(room)["ideas"] == []
    room.store.execute("UPDATE ideas SET until=?", (later - 1,))  # the week is over
    back = view(room)["ideas"]
    assert [one["key"] for one in back] == [issue["key"]], "once, not twice"


def test_feedback_is_off_until_switched_on_and_refused_where_it_must_be(room):  # noqa: F811
    now = time.time()
    number = phone_turn(room.db, now - 5)
    asked = {"do": "answered", "device": A, "answer": "one", "source": "phone_turns", "asked": now - 5}
    room.watcher.phone_feedback(asked)
    assert asked == asked | {"ok": False, "error": issues.OFF}, "nothing is collected before the user says so"
    assert room.store.execute("SELECT COUNT(*) FROM answers").fetchone()[0] == 0
    on(room)
    room.watcher.phone_feedback(asked)
    assert asked["ok"]

    def tag(do="add", device=A, answer="one", tag="too_slow"):
        event = {"do": do, "device": device, "answer": answer, "tag": tag}
        room.watcher.phone_feedback(event)
        return event

    assert tag()["given"] == ["too_slow"]
    assert tag()["given"] == ["too_slow"], "the same tag again changes nothing"
    assert tag(tag="misheard")["given"] == ["too_slow", "misheard"]
    assert room.store.execute("SELECT COUNT(*) FROM feedback").fetchone()[0] == 2
    assert tag("undo")["given"] == ["misheard"], "undo takes back only that tag"
    assert tag("state")["given"] == ["misheard"]
    assert not tag(device=B)["ok"], "another phone can't tag this phone's answer"
    assert not tag(answer="nobody-asked-this")["ok"]
    assert not tag(tag="rm -rf")["ok"] and not tag("approve")["ok"]
    room.app.manager.private = True
    assert tag()["error"] == "Private chat is on." and growth(room.app, "view") == {"private": True}
    room.app.manager.private = False
    growth(room.app, "toggle", False)
    assert tag()["error"] == issues.OFF, "Growth off: nothing is taken"
    growth(room.app, "toggle", True)

    room.db.execute("UPDATE turns SET text_kept=0 WHERE id=?", (number,))  # its words are no longer kept
    assert not tag()["ok"]
    hidden = phone_turn(room.db, now - 2, text_kept=0)
    late = {"do": "answered", "device": A, "answer": "two", "source": "phone_turns", "asked": now - 2}
    room.watcher.phone_feedback(late)
    assert not late["ok"] and hidden, "a turn without kept words is no history to give feedback on"
    room.watcher.checked = None
    room.watcher.check()
    assert room.store.execute("SELECT COUNT(*) FROM answers").fetchone()[0] == 0
    assert room.store.execute("SELECT COUNT(*) FROM feedback").fetchone()[0] == 0


def test_what_is_forgotten_with_the_talk_log_a_phone_and_the_switch(room):  # noqa: F811
    now = time.time()
    on(room)
    for i, device in enumerate((A, A, B)):
        answered(room, now - 600 + i, f"n{i}", device=device, tags=("cut_off",))
    old = answered(room, now - 95 * DAY, "old", tags=("misheard",))
    assert view(room)["feedback"]["tags"] == 3 and old, "older than the talk log keeps words: gone at the next check"
    room.watcher.phone_feedback({"do": "forget", "device": A})
    assert [d for d, in room.store.execute("SELECT device FROM feedback")] == [B], "an unpaired phone takes its tags along"
    retention.clear_talk_log_text(room.db)  # "Delete talk log text…" while the room is open
    data = view(room)
    assert data["feedback"]["tags"] == 0 and data["ideas"] == []
    answered(room, now - 60, "new", tags=("cut_off",))
    assert growth(room.app, "feedback", False)["feedback"] == {"on": False, "tags": 0}, "off forgets what was collected"
    assert room.store.execute("SELECT COUNT(*) FROM answers").fetchone()[0] == 0


def test_a_slow_answer_the_user_also_tagged_is_one_affected_turn(room):  # noqa: F811
    now = time.time()
    on(room)
    for i in range(10):
        number = answered(room, now - DAY + i * 60, f"s{i}", tags=("too_slow",) if i in (0, 1, 5) else ())
        if i < 3:
            room.db.execute("INSERT INTO mistakes (ts, turn_id, kind, detail) VALUES (?, ?, 'Slow', 'slow')",
                            (now - DAY + i * 60, number))
    room.db.execute("INSERT INTO mistakes_seen VALUES (?)", (number,))
    issue = view(room)["ideas"][0]
    assert (issue["code"], issue["source"], issue["count"], issue["eligible"]) == ("slow", "phone_turns", 4, 10)
    assert (issue["noticed"], issue["reported"]) == (3, 3), "two turns have both kinds of evidence"
    assert issue["finding"] == "Taking turns was slow on 4 of 10 replies."
    assert issue["title"] == ideas.MEASURE and issue["stage"] == "", "unknown: the next step is to measure"
    assert "invented" not in str(room.store.execute("SELECT * FROM feedback").fetchall() +
                                 room.store.execute("SELECT * FROM answers").fetchall())


def test_each_way_in_is_its_own_issue_and_a_phone_never_borrows_the_desks_numbers(room):  # noqa: F811
    now = time.time()
    on(room)
    for i in range(6):
        answered(room, now - DAY + i * 60, f"live{i}", source="phone_live", tags=("wrong_voice",) if i < 3 else ())
        answered(room, now - DAY + i * 60 + 30, f"note{i}", device=B, source="phone_note", tags=("misheard",) if i < 4 else ())
    phone_turn(room.db, now - DAY, how="key")
    found = {(one["code"], one["source"]): one["finding"] for one in view(room)["ideas"]}
    assert found == {("wrong_voice", "phone_live"): "A live call used the wrong voice on 3 of 6 replies.",
                     ("misheard", "phone_note"): "A voice message misheard you on 4 of 6 replies."}


def weeks_of_taking_turns(r, now, first, second):
    """(affected, eligible) on build "before" eleven days ago and on build "after" this week."""
    for (affected, eligible), age, build in ((first, 11, "before"), (second, 3, "after")):
        for i in range(eligible):
            answered(r, now - age * DAY + i * 60, f"{build}{i}", build=build, tags=("too_slow",) if i < affected else ())


def test_fewer_cases_on_fewer_replies_is_not_progress(room):  # noqa: F811
    now = time.time()
    on(room)
    weeks_of_taking_turns(room, now, (6, 24), (3, 8))
    issue = view(room)["ideas"][0]
    assert issue["finding"] == "Taking turns was slow on 3 of 8 replies."
    assert issue["before"] == {"affected": 6, "eligible": 24}, "the count fell, the share rose: both are shown"
    assert [one["build"] for one in issue["builds"]] == ["after", "before"]
    assert "error" in growth(room.app, "track", {"key": issue["key"], "baseline": "after", "candidate": "after"})
    assert "error" in growth(room.app, "track", {"key": issue["key"], "baseline": "before", "candidate": "nowhere"})
    assert "error" in growth(room.app, "track", {"key": "no-such-issue", "baseline": "before", "candidate": "after"})
    one = growth(room.app, "track", {"key": issue["key"], "baseline": "before", "candidate": "after"})["compare"][0]
    assert one["state"] == "collecting" and one["words"].startswith("Collecting evidence: 24 and 8 replies")
    assert (one["baseline"]["affected"], one["candidate"]["affected"], one["candidate"]["p50"]) == (6, 3, None)
    assert not any(word in one["words"].lower() for word in ("fixed", "improved", "better", "solved"))
    assert growth(room.app, "untrack", issue["key"])["compare"] == []


def test_enough_replies_counted_alike_show_what_was_measured(room):  # noqa: F811
    now = time.time()
    on(room)
    weeks_of_taking_turns(room, now, (12, 60), (4, 60))
    issue = view(room)["ideas"][0]
    one = growth(room.app, "track", {"key": issue["key"], "baseline": "before", "candidate": "after"})["compare"][0]
    assert one["state"] == "measured" and one["title"] == "Taking turns was slow" and one["phone"]
    assert one["words"] == "12 of 60 (20%) before, 4 of 60 (7%) after. This is what was measured, not why."

    growth(room.app, "never", issue["key"])  # dismissed: never called solved
    dismissed = view(room)["compare"][0]
    assert dismissed["state"] == "dismissed" and "not counted as solved" in dismissed["words"]
    room.store.execute("DELETE FROM ideas")
    room.store.execute("UPDATE metric SET since=?", (now - 5 * DAY,))  # "slow" got another meaning in between
    assert view(room)["compare"][0]["words"] == "Cannot compare: the two builds were measured in different ways."


def test_two_builds_with_unequal_timing_are_not_compared(room):  # noqa: F811
    now = time.time()
    for build, timed in (("before", True), ("after", False)):
        for i in range(30):
            phone_turn(room.db, now - 2 * DAY + i * 60 + (0 if timed else 3000), build=build, how="key",
                       **({"answer_ms": 900, "answer_output_ms": 950, "endpoint_ms": 200} if timed else {}))
    base, cand = (compare.side(room.db, room.store, "slow", "desk_key", build) for build in ("before", "after"))
    assert (base["timed"], base["p50"], base["missing"], cand["timed"], cand["missing"]) == (30, 1150, 0, 0, 30)
    assert compare.verdict("slow", base, cand) == ("cannot", "Cannot compare: one build has far more answers without a measured time.")
    assert compare.verdict("cut_off", base, cand)[0] == "measured", "an issue that needs no timing can be compared"
    assert compare.builds(room.db, room.store, "desk_key") == [{"build": "after", "replies": 30}, {"build": "before", "replies": 30}]
    assert report.METRIC == 2


def test_the_room_leads_with_one_finding_and_keeps_details_closed(room):  # noqa: F811
    from playwright.sync_api import sync_playwright

    from tests.desktop_page import chromium, open_page, press

    now = time.time()
    on(room)
    weeks_of_taking_turns(room, now, (12, 60), (4, 60))
    for i in range(4):
        answered(room, now - DAY + i * 60, f"v{i}", source="phone_live", tags=("wrong_voice",))
    growth(room.app, "add", "Read my calendar in the morning")
    issue = next(one for one in view(room)["ideas"] if one["source"] == "phone_turns")
    data = growth(room.app, "track", {"key": issue["key"], "baseline": "before", "candidate": "after"})
    lead = next(one for one in data["ideas"] if one.get("finding"))
    assert lead["finding"] in ("Taking turns was slow on 4 of 60 replies.", "A live call used the wrong voice on 4 of 4 replies.")
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=800, height=720, answers={"growth": data})
        page.set_default_timeout(4000)
        press(page, "#growth-button")
        page.wait_for_selector("#growth-list article")
        first = page.locator("#growth-list article").first
        assert first.locator(".growth-finding").inner_text() == lead["finding"]
        assert first.locator(".growth-choices button").all_inner_texts() == ["Inspect", "Remind me next week", "Never suggest"]
        assert page.locator("#growth-list details[open]").count() == 0, "details stay closed"
        assert "reported by you" in first.inner_text() and "The week before" in page.inner_text("#growth-list")
        first.locator("button", has_text="Inspect").focus()
        page.keyboard.press("Enter")
        assert first.locator("details").get_attribute("open") is not None
        assert page.evaluate("document.activeElement.tagName") == "SUMMARY", "the keyboard follows"
        assert page.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none"
        first.locator("button", has_text="Remind me next week").click()
        assert ["growth", "later", lead["key"]] in page.evaluate("window.calls")
        verdict = page.inner_text("#growth-compare .growth-verdict")
        assert verdict == "12 of 60 (20%) before, 4 of 60 (7%) after. This is what was measured, not why."
        assert "not measured on the phone" in page.inner_text("#growth-compare")
        assert page.get_attribute("#growth-phone [role=switch]", "aria-checked") == "true"
        page.click("#growth-phone [role=switch]")
        assert ["growth", "feedback", False] in page.evaluate("window.calls")
        page.evaluate("document.documentElement.style.fontSize = '200%'")
        page.set_viewport_size({"width": 520, "height": 600})
        assert page.evaluate("document.querySelector('#growth').scrollWidth <= document.querySelector('#growth').clientWidth + 1")
        page.evaluate("window.sampleAnswers.growth = {enabled: true, checked: 1, ideas: [], week: window.sampleAnswers.growth.week,"
                      " previous: window.sampleAnswers.growth.previous, exam: null, budget: window.sampleAnswers.growth.budget}")
        page.keyboard.press("Control+h")
        page.keyboard.press("Control+g")
        page.wait_for_selector("#growth-list p")
        assert "No recurring problems to review yet" in page.inner_text("#growth-list") and not errors
        browser.close()

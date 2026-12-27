"""A Growth room that can be checked in a minute (round 4, brief 05): the real watcher's data on the real page.
Seeded findings are fixtures, never results about Jarvis itself."""
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from plugins.growth import findings
from tests.desktop_page import chromium, open_page, press
from tests.test_growth_reviews import room, view  # noqa: F401

PICTURES = Path(__file__).parent.parent / "documentation" / "phases" / "round4-05"


def picture(page, name):
    page.wait_for_timeout(900)  # the room's opening animation
    page.screenshot(path=str(PICTURES / f"{name}.png"), full_page=True)


def seeded(rule, kind, sure, where, proposal, scenario=""):
    return findings.make(rule, "Settings search" if kind == "ui" else "AI services", "b1", kind, where,
                         "Searching for OpenRouter returned no result." if kind == "ui" else "Removing a service changes who answers.",
                         "The owner can't find where to connect a service." if kind == "ui" else "The next question goes somewhere else.",
                         sure, proposal, "Type OpenRouter and press Enter: Model has the keyboard.", scenario,
                         ["search at 800x720"] if sure == "verified" else [])


UI = seeded("settings.search.misses_action", "ui", "verified", "ui/web/prefs.js settingTargets", "Make OpenRouter easy to find. Add a direct result.")
CODE = seeded("providers.remove.changes_destination", "code", "needs_verification", "core/providers.py:98", "Show the affected roles before removal.")
IDEA = seeded("growth.models.far_from_status", "design", "opinion", "Growth", "Try moving the model choice next to the Growth status.")


def reviewed(room, ui=(UI, IDEA), code=(CODE,)):  # noqa: F811
    room.ui.findings, room.code.findings = list(ui), list(code)
    view(room, "review_auto", True)
    room.watcher.review()
    return view(room)


def test_the_room_shows_what_was_found_and_hands_it_over(room):  # noqa: F811
    data = reviewed(room)
    assert len(data["top"]) == 2 and data["opinions"] == [IDEA["fingerprint"]] and data["week"]["total"] == 0
    brief = view(room, "handoff", [UI["fingerprint"]])["handoff"]
    assert "Make OpenRouter easy to find" in brief and "build b1" in brief
    later = view(room, "later", UI["fingerprint"])
    assert UI["fingerprint"] not in later["cards"]
    back = view(room, "restore", UI["fingerprint"])
    assert UI["fingerprint"] in back["cards"]
    with sync_playwright() as pw:
        browser = chromium(pw)
        for width, height in ((800, 720), (1440, 900)):
            page, errors = open_page(browser, width=width, height=height, answers={"growth": data, "copy_text": True})
            page.set_default_timeout(4000)
            press(page, "#growth-button")
            cards = page.locator("#growth-cards > .growth-card")
            expect(cards).to_have_count(2)
            expect(page.locator("#growth-status")).to_have_text("2 new issues")
            assert "Last review finished" in page.inner_text("#growth-last-scan") and "build b1" in page.inner_text("#growth-last-scan")
            assert "Local checks active · Connect a reviewer" in page.inner_text("#growth-local")
            assert "Verified interface issue" in cards.first.inner_text() and "Success: Type OpenRouter" in cards.first.inner_text()
            assert page.inner_text("#growth-cards .growth-card >> nth=1").count("Needs verification") == 1
            assert page.locator("#growth-cards details .growth-card").count() == 1, "the opinion is apart, folded"
            page.click('.growth-card [data-act="evidence"]')
            expect(page.locator(".growth-card .growth-evidence").first).to_contain_text("settings.search.misses_action")
            picture(page, f"found-{width}")
            page.click("#growth-filters button:has-text('Code')")
            expect(cards).to_have_count(1)
            expect(cards.first).to_contain_text("Show the affected roles before removal")
            page.click("#growth-filters button:has-text('Phone')")
            expect(page.locator("#growth-empty")).to_have_text("Nothing about this in the last review.")
            page.click("#growth-filters button:has-text('All')")

            page.evaluate("data => window.sampleAnswers.growth = data", data | {"handoff": brief})
            page.click('.growth-card [data-act="copy"]')
            expect(page.locator("#growth-said")).to_contain_text("Copied. Paste it to Fable")
            expect(page.locator("#growth-brief-text")).to_contain_text("Done when: Type OpenRouter")
            picture(page, f"copy-for-fable-{width}")
            assert ["copy_text", brief] in page.evaluate("window.calls"), "only to this PC's clipboard"
            page.click("#growth-brief-close")

            page.evaluate("data => window.sampleAnswers.growth = data", later)
            page.click('.growth-card [data-act="later"]')
            expect(cards).to_have_count(1)
            expect(page.locator("#growth-said")).to_contain_text("Put off for a week")
            page.evaluate("data => window.sampleAnswers.growth = data", back)
            page.click("#growth-undo")
            expect(cards).to_have_count(2)
            assert ["growth", "restore", UI["fingerprint"]] in page.evaluate("window.calls")
            page.click("#growth-review-now")
            page.click("#growth-pause")
            calls = page.evaluate("window.calls")
            assert ["growth", "review_now", None] in calls and ["growth", "review_auto", False] in calls
            wide = page.evaluate("document.documentElement.scrollWidth > innerWidth")
            assert not wide and not errors, (width, errors)
            page.close()
        browser.close()


def test_with_nothing_found_and_with_reviews_off_the_room_still_says_what_is_so(room):  # noqa: F811
    off = view(room)
    clean = reviewed(room, ui=(), code=())
    with sync_playwright() as pw:
        browser = chromium(pw)
        page, errors = open_page(browser, width=800, height=720, answers={"growth": off})
        press(page, "#growth-button")
        expect(page.locator("#growth-setup")).to_be_visible()
        expect(page.locator("#growth-status")).to_have_text("Reviews are off")
        expect(page.locator("#growth-empty")).to_contain_text("Local checks need no key and no model")
        picture(page, "reviews-off")
        page.evaluate("data => window.sampleAnswers.growth = data", clean)
        page.click("#growth-auto")
        expect(page.locator("#growth-status")).to_have_text("No new issues")
        expect(page.locator("#growth-empty")).to_contain_text("No new issues. Checked: The code checks; The ui checks.")
        assert page.is_hidden("#growth-setup") and page.locator(".growth-card").count() == 0 and not errors
        picture(page, "no-new-issues")
        assert ["growth", "review_auto", True] in page.evaluate("window.calls")
        browser.close()

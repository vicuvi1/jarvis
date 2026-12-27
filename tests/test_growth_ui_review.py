"""Walking through Jarvis's own screens for things worth a look (round 4, brief 03). The real
pages in a browser with a pretend bridge behind them; every state is invented and nothing goes to a
PC or the internet. A journey reports what an interaction showed, and notices a defect that is put
into the page on purpose."""
from pathlib import Path

import pytest

from plugins.growth import code_review, findings, ui_review
from scripts import review_journeys

FIXTURES = Path(__file__).parent / "fixtures" / "review"
ROOT = Path(__file__).parent.parent


def rules(result) -> set:
    return {one["rule"] for one in result["findings"]}


@pytest.fixture(scope="module")
def walked():
    """Every journey once, on the pages as they are."""
    return review_journeys.walk()


def test_every_journey_is_walked_at_its_sizes_and_says_only_what_it_tried(walked):
    assert [one["check"] for one in walked["checked"]] == [journey["id"] for journey in ui_review.JOURNEYS]
    said = {one["check"]: one["what"] for one in walked["checked"]}
    for name in ("journey.find_openrouter", "journey.voice_and_microphone"):
        assert "800×720, 800×720 with reduced motion, 1440×900" in said[name]
    assert "320×568, 320×568 with reduced motion, 390×844" in said["journey.dropped_call"]
    for one in walked["findings"]:
        assert findings.problems(one) == [], one
        assert (one["kind"], one["confidence"]) in (("ui", "verified"), ("design", "opinion"))
        assert one["evidence"], "what was tried is said"
    assert len({one["fingerprint"] for one in walked["findings"]}) == len(walked["findings"]), "one cause, one finding"


def test_the_call_and_the_voice_settings_pass_on_this_build(walked):
    """A dropped call on a narrow phone comes back, the labels follow the pretend line, End call is
    reached with 200 % text and long Romanian words; the microphone and where a spoken answer goes
    read as the settings mean them."""
    assert not [one for one in walked["findings"] if one["rule"].startswith(("phone.", "voice."))]
    assert not [one for one in walked["findings"] if one["rule"].startswith("screen.") and one["component"] in ("Phone call", "Voice settings")]


def test_the_look_at_the_source_and_the_walk_agree_about_the_settings_search(walked):
    read = code_review.review({"root": ROOT, "build": "here", "area": "setup", "cache": {}})
    by_source = "settings.search.misses_action" in rules(read)
    by_walk = "settings.search.misses_action" in rules(walked)
    assert by_source == by_walk, "a search that misses the form is seen both ways, and one that finds it by neither"
    if by_walk:
        one = next(one for one in walked["findings"] if one["rule"] == "settings.search.misses_action")
        assert "OpenRouter" in one["observed"] and len(one["evidence"]) >= 2, "both window sizes are in the evidence"


def test_a_design_idea_is_an_opinion_with_a_way_to_measure_it(walked):
    ideas = [one for one in walked["findings"] if one["kind"] == "design"]
    for one in ideas:
        assert one["confidence"] == "opinion" and "defect" not in (one["observed"] + one["consequence"]).lower()
        assert "before and after" in one["test"] and "not a measurement" in one["evidence"][0]


def test_a_call_whose_buttons_are_pushed_off_the_screen_is_noticed():
    """Red: the fixture's stylesheet puts the call's buttons below the screen. Green: the same walk
    on the page as it is (the module's walk above) finds nothing."""
    pushed = review_journeys.walk("phone calls", inject={"phone": (FIXTURES / "call_end_pushed_off.css").read_text(encoding="utf-8")})
    found = {one["rule"]: one for one in pushed["findings"]}
    assert "phone.call.end_unreachable" in found
    one = found["phone.call.end_unreachable"]
    assert one["confidence"] == "verified" and "End call" in one["observed"]
    assert any("320×568" in line for line in one["evidence"]) and any("390×844" in line for line in one["evidence"])
    assert [check["check"] for check in pushed["checked"]] == ["journey.dropped_call"]


def test_a_search_that_shows_no_result_is_noticed():
    nothing = review_journeys.walk("setup", inject={"desktop": (FIXTURES / "search_results_hidden.js").read_text(encoding="utf-8")})
    one = next(one for one in nothing["findings"] if one["rule"] == "settings.search.misses_action")
    assert (one["kind"], one["confidence"]) == ("ui", "verified") and "“OpenRouter”" in one["observed"]
    assert one["fingerprint"] == findings.fingerprint("settings.search.misses_action", "Settings search", "provider-new")


def test_the_growth_journey_walks_a_room_with_its_ids_and_notices_a_missing_undo():
    stand_in = (FIXTURES / "growth_room_stand_in.js").read_text(encoding="utf-8")
    whole = review_journeys.walk("growth", inject={"desktop": stand_in})
    assert "not walked" not in whole["checked"][0]["what"]
    assert not [one for one in whole["findings"] if one["rule"] == "growth.room.step_fails"], whole["findings"]
    broken = review_journeys.walk("growth", inject={"desktop": "window.roomWithoutUndo = true;" + stand_in})
    failed = [one["observed"] for one in broken["findings"] if one["rule"] == "growth.room.step_fails"]
    assert len(failed) == 1 and "there is no Undo" in failed[0]


def test_without_a_browser_nothing_is_claimed_and_a_builds_walk_is_handed_on(walked):
    source = (ROOT / "plugins" / "growth" / "ui_review.py").read_text(encoding="utf-8")
    assert "import playwright" not in source and "from playwright" not in source and "from tests" not in source
    alone = ui_review.review({"root": None, "build": "installed", "area": "all", "cache": {}})
    assert alone["findings"] == [] and alone["evidence"] == "runtime"
    assert all("no browser to drive" in one["what"] for one in alone["checked"]) and len(alone["checked"]) == 4
    made_up = dict(walked["findings"][0], where=r"C:\Users\somebody\Desktop") if walked["findings"] else None
    handed = {"findings": [*walked["findings"], *([made_up] if made_up else []), {"rule": "not.a.finding"}], "checked": walked["checked"]}
    from_build = ui_review.review({"root": None, "build": "installed", "area": "phone calls", "cache": {}, "journeys": handed})
    assert from_build["evidence"] == "build" and from_build["findings"] == walked["findings"]
    assert [one["check"] for one in from_build["checked"]] == ["journey.dropped_call"] and from_build["checked"][0]["reused"]

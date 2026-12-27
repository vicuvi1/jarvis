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
    assert all("no browser to drive" in one["what"] for one in alone["checked"]) and len(alone["checked"]) == len(ui_review.JOURNEYS)
    made_up = dict(walked["findings"][0], where=r"C:\Users\somebody\Desktop") if walked["findings"] else None
    handed = {"findings": [*walked["findings"], *([made_up] if made_up else []), {"rule": "not.a.finding"}], "checked": walked["checked"]}
    from_build = ui_review.review({"root": None, "build": "installed", "area": "phone calls", "cache": {}, "journeys": handed})
    assert from_build["evidence"] == "build" and from_build["findings"] == walked["findings"]
    assert [one["check"] for one in from_build["checked"]] == ["journey.dropped_call"] and from_build["checked"][0]["reused"]


# Dot, and the walk a review makes by itself

def test_dot_answers_a_press_on_the_page_as_it_is(walked):
    said = {one["check"]: one for one in walked["checked"]}
    assert said["journey.ink_dot"]["state"] == "checked"
    assert "800×800, 800×800 with reduced motion, 1154×800, 1440×800" in said["journey.ink_dot"]["what"]
    assert not {"ink.dot.no_reaction", "ink.dot.blocks_talk"} & rules(walked)


def test_a_dot_that_ignores_its_owner_is_noticed():
    """Red: the fixture makes Dot ignore a press, as it did in 0.12.2. Green: the walk above."""
    ignored = review_journeys.walk("voice", inject={"desktop": (FIXTURES / "dot_ignores_the_owner.js").read_text(encoding="utf-8")})
    found = {one["rule"]: one for one in ignored["findings"]}
    assert "ink.dot.no_reaction" in found and "ink.dot.blocks_talk" not in found
    one = found["ink.dot.no_reaction"]
    assert one["confidence"] == "verified" and "under the pointer: talk" in one["observed"]
    assert {line for line in one["evidence"]} >= {"pressed at 800×800", "pressed at 1154×800", "pressed at 1440×800"}


ANSWER = """import json, os, sys, pathlib
out = pathlib.Path(sys.argv[sys.argv.index("--out") + 1])
here = pathlib.Path(__file__).parent
(here / "ran.txt").open("a").write("x")
(here / "environment.json").write_text(json.dumps(dict(os.environ)))
"""


def checkout_with(tmp_path, monkeypatch, body: str):
    """A made-up checkout whose walking script is `body` (after the lines that find --out)."""
    from plugins.growth import manifest

    root = tmp_path / "checkout"
    for folder in ("scripts", "ui/web", "plugins/companion/web", "plugins/growth", "tests"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "ui" / "web" / "index.html").write_text("<p>one</p>", encoding="utf-8")
    (root / "scripts" / "review_journeys.py").write_text(ANSWER + body, encoding="utf-8")
    monkeypatch.setattr(manifest, "RUNNING_FROM", root)
    return root


def walked_answer(findings_made=()) -> str:
    checked = [{"check": journey["id"], "what": "walked by the stand-in", "reused": False, "state": "checked"}
               for journey in ui_review.JOURNEYS]
    return f"out.write_text(json.dumps({{'findings': {list(findings_made)!r}, 'checked': {checked!r}, 'journeys': 5}}))\n"


def test_a_review_from_source_walks_in_a_process_of_its_own_and_not_twice_for_the_same_pages(tmp_path, monkeypatch):
    good = findings.make("ink.dot.no_reaction", "Ink start", "b1", "ui", "ui/web/focus.js", "o", "c", "verified", "p", "t", evidence=["pressed at 800×800"])
    bad = dict(good, where="C:\\Users\\someone\\secret.js")
    root = checkout_with(tmp_path, monkeypatch, walked_answer([good, bad, "nonsense"]))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-a-real-key")
    monkeypatch.setenv("SOME_SERVICE_TOKEN", "not-a-real-token")
    cache, scope = {}, {"root": root, "build": "b1", "area": "all"}
    first = ui_review.review(scope | {"cache": cache})
    assert [one["rule"] for one in first["findings"]] == ["ink.dot.no_reaction"], "only findings of the promised shape"
    assert all(one["state"] == "checked" and not one["reused"] for one in first["checked"]) and first["journeys"] == 5

    given = __import__("json").loads((root / "scripts" / "environment.json").read_text(encoding="utf-8"))
    assert not [name for name in given if "KEY" in name.upper() or "TOKEN" in name.upper()], "no key reaches the walk"
    assert given["HOME"] == given["LOCALAPPDATA"] == given["APPDATA"] and "jarvis-walk-" in given["HOME"]
    assert not Path(given["HOME"]).exists(), "the invented profile is gone afterwards"

    again = ui_review.review(scope | {"cache": cache})
    assert (root / "scripts" / "ran.txt").read_text() == "x", "the same pages are not walked again"
    assert all(one["state"] == "reused" and "the pages are the same" in one["what"] for one in again["checked"])
    assert [one["rule"] for one in again["findings"]] == ["ink.dot.no_reaction"] and again["journeys"] == 0

    (root / "ui" / "web" / "index.html").write_text("<p>two</p>", encoding="utf-8")  # a page changed
    assert all(one["state"] == "checked" for one in ui_review.review(scope | {"cache": cache})["checked"])
    assert (root / "scripts" / "ran.txt").read_text() == "xx"


@pytest.mark.parametrize("body, said", [
    ("sys.exit(1)\n", "no browser could be started here"),
    ("out.write_text('not json')\n", "gave no answer that can be read"),
    ("out.write_text(json.dumps({'findings': [], 'checked': []}))\n", "doesn't cover the journeys"),
])
def test_a_walk_that_fails_says_which_journeys_were_skipped_and_claims_nothing(tmp_path, monkeypatch, body, said):
    root = checkout_with(tmp_path, monkeypatch, body)
    cache = {"journeys:last": {"at": 1798370000, "mark": "older"}}
    result = ui_review.review({"root": root, "build": "b1", "area": "all", "cache": cache})
    assert result["findings"] == [] and [one["check"] for one in result["checked"]] == [j["id"] for j in ui_review.JOURNEYS]
    assert all(one["state"] == "skipped" and said in one["what"] for one in result["checked"])
    assert all("never walked as they are now; the last walk was 2026-12-2" in one["what"] for one in result["checked"])
    assert set(cache) == {"journeys:last"}, "a walk that failed is not kept"


def test_a_walk_ends_with_its_browsers_when_the_review_has_to_stop(tmp_path, monkeypatch):
    import psutil

    body = ("import subprocess, time\n"
            "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
            "(here / 'pids.txt').write_text(f'{os.getpid()} {child.pid}')\n"
            "time.sleep(600)\n")
    root = checkout_with(tmp_path, monkeypatch, body)
    pids = root / "scripts" / "pids.txt"
    result = ui_review.review({"root": root, "build": "b1", "area": "all", "stop": pids.exists})
    assert all(one["state"] == "skipped" and "the review had to stop" in one["what"] for one in result["checked"])
    for pid in map(int, pids.read_text().split()):
        assert not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE, "nothing goes on after Stop"

    monkeypatch.setattr(ui_review, "WALK_SECS", 0.5)
    pids.unlink()
    slow = ui_review.review({"root": root, "build": "b1", "area": "all"})
    assert all("the walk took too long" in one["what"] for one in slow["checked"])


def test_a_folder_the_owner_chose_is_never_run(tmp_path, monkeypatch):
    from plugins.growth import manifest

    root = checkout_with(tmp_path, monkeypatch, walked_answer())
    monkeypatch.setattr(manifest, "RUNNING_FROM", tmp_path / "another")
    result = ui_review.review({"root": root, "build": "b1", "area": "all", "cache": {}})
    assert all(one["state"] == "skipped" and "never run" in one["what"] for one in result["checked"])
    assert not (root / "scripts" / "ran.txt").exists()
    monkeypatch.setattr(manifest, "RUNNING_FROM", None)  # the installed app
    assert all("no browser to drive" in one["what"] for one in ui_review.review({"build": "b1", "area": "all"})["checked"])

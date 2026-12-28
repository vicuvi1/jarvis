"""Growth's eyes (handoff 02): the screens are walked in a browser process of its own, on a copy of the source,
and a walk that could not run is said, never counted as a pass. The slow tests drive a real browser."""
import json
import os
import sys
from pathlib import Path

import pytest

from plugins.growth import screens, ui_review

REPO = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures" / "review"
PHONE_CSS = "plugins/companion/web/app.css"
JOURNEY = {"check": "journey.find_openrouter", "what": "walked (800×720)", "state": "checked"}


def source(tmp_path) -> Path:
    """A small made-up checkout: the script's place, a page folder and a few files that must never be copied."""
    root = tmp_path / "checkout"
    for name, text in {"scripts/review_journeys.py": "print('{}')\n", "ui/web/app.css": "a { color: red }\n", "ui/web/fonts/one.woff2": "font",
                       "core/one.py": "ONE = 1\n", "core/.env": "KEY=1\n", "core/my_token.py": "T = 1\n", "data/growth.db": "x",
                       "ui/web/app.js": "let one = 1;\n"}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def test_the_copy_holds_source_and_pages_and_nothing_private(tmp_path):
    made = screens.copy(source(tmp_path), tmp_path / "copy")
    names = {path.relative_to(tmp_path / "copy").as_posix() for path in (tmp_path / "copy").rglob("*") if path.is_file()}
    assert names == {"scripts/review_journeys.py", "ui/web/app.css", "ui/web/fonts/one.woff2", "core/one.py", "ui/web/app.js"}
    assert made["files"] == 5 and made["laid_over"] == []


def test_a_candidate_lays_only_stylesheets_of_the_pages_over_the_copy(tmp_path):
    candidate = tmp_path / "candidate"
    for name, text in {"ui/web/app.css": "a { color: blue }\n", "ui/web/app.js": "fetch('http://example.com')\n", "core/one.py": "import os\n"}.items():
        (candidate / name).parent.mkdir(parents=True, exist_ok=True)
        (candidate / name).write_text(text, encoding="utf-8")
    made = screens.copy(source(tmp_path), tmp_path / "copy", candidate)
    assert made["laid_over"] == ["ui/web/app.css"]
    assert (tmp_path / "copy" / "ui/web/app.css").read_text(encoding="utf-8") == "a { color: blue }\n"
    assert (tmp_path / "copy" / "ui/web/app.js").read_text(encoding="utf-8") == "let one = 1;\n", "a candidate's script never runs"
    assert (tmp_path / "copy" / "core/one.py").read_text(encoding="utf-8") == "ONE = 1\n", "nor its Python"


def test_the_walking_process_gets_no_key_and_folders_of_its_own(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key-000000")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-not-a-real-key-0000000000000")
    env = screens.environment(tmp_path)
    assert not any("KEY" in name or "TOKEN" in name for name in env) and "sk-" not in json.dumps(env)
    assert env["APPDATA"] == env["LOCALAPPDATA"] == str(tmp_path / "home") and env["TEMP"] == str(tmp_path / "temp")


def test_what_is_missing_is_said_and_nothing_is_started(tmp_path, monkeypatch):
    started = []
    assert "none is chosen" in screens.walk(None, run=lambda *a: started.append(a))["why"]
    assert "none is chosen" in screens.available(tmp_path)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    told = screens.walk(source(tmp_path), run=lambda *a: started.append(a))
    assert told["state"] == "unavailable" and "installed app" in told["why"] and started == []


def test_a_walk_that_broke_or_ran_out_of_time_claims_nothing(tmp_path):
    root = source(tmp_path)
    for code, words in ((1, "could not finish"), ("timeout", "longer than"), ("stopped", "stopped")):
        told = screens.walk(root, "setup", run=lambda *a, code=code: (code, ""))
        assert told["state"] == "failed" and words in told["why"] and told["findings"] == [] and told["checked"] == []
    half = json.dumps({"findings": [], "checked": []})  # it says nothing about the journey it was asked for
    assert screens.walk(root, "setup", run=lambda *a: (0, half))["state"] == "failed"
    assert screens.walk(root, "setup", run=lambda *a: (0, "<html>not json"))["state"] == "failed"


def test_only_what_a_walk_can_say_is_taken_from_its_answer(tmp_path):
    answer = json.dumps({"findings": [{"rule": "made.up", "path": "C:\\Users\\someone\\secret.txt"}], "checked": [JOURNEY | {"extra": "x"}],
                         "run": "format C:"})
    told = screens.walk(source(tmp_path), "setup", "b9", run=lambda *a: (0, answer))
    assert told["state"] == "walked" and told["findings"] == [] and told["rejected"] == 1
    assert told["checked"] == [{"check": "journey.find_openrouter", "what": "walked (800×720)", "reused": False, "state": "checked"}]
    assert len(told["snapshot"]) == 12 and told["files"] > 5  # includes the trusted harness


def test_the_command_runs_the_copy_isolated_and_offline(tmp_path):
    seen = {}

    def run(command, tree, env, timeout, stop):
        seen.update(command=command, tree=tree, script=(Path(command[4])).is_file())
        return 0, json.dumps({"findings": [], "checked": [JOURNEY]})

    root = source(tmp_path)
    screens.walk(root, "setup", run=run)
    assert seen["command"][1:4] == ["-I", "-X", "utf8"] and seen["command"][-3:] == ["--area", "setup", "--offline"]
    assert seen["script"] and root not in Path(seen["command"][4]).parents, "the copy's script, never the checkout's"
    assert not seen["tree"].exists(), "and the copy is gone afterwards"


def test_the_room_line_counts_screens_apart_from_code_checks():
    code = [{"check": f"rule.{n}", "what": "", "reused": False} for n in range(5)]
    skipped = [{"check": journey["id"], "what": "not walked: no browser", "reused": False, "state": "skipped"} for journey in ui_review.JOURNEYS]
    none = screens.tested(code + skipped)
    assert none["words"] == "5 code checks · 0 of 4 screens tested" and none["why"] == "not walked: no browser"
    one = screens.tested(code + [dict(skipped[0], state="checked"), *skipped[1:]])
    assert one["words"] == "5 code checks · 1 of 4 screens tested"
    built = screens.tested([dict(entry, state="build", reused=True) for entry in skipped])
    assert built["from_build"] and built["words"].endswith("(by the build, not on this PC)")


def test_a_failed_walk_reaches_the_review_as_failed_checks():
    failed = ui_review.review({"area": "setup", "walk": lambda area: {"state": "failed", "why": "The browser could not finish the walk."}})
    assert [one["state"] for one in failed["checked"]] == ["failed"] and failed["findings"] == []
    missing = ui_review.review({"area": "setup", "walk": lambda area: {"state": "unavailable", "why": "Playwright is not installed."}})
    assert missing["checked"][0]["state"] == "skipped" and "Playwright is not installed." in missing["checked"][0]["what"]


needs_browser = pytest.mark.skipif(bool(screens.available(REPO)), reason="needs Playwright and Jarvis's source")


@needs_browser
@pytest.mark.slow
def test_the_real_setup_journey_is_walked_on_a_copy_and_finds_nothing_on_a_clean_build():
    told = screens.walk(REPO, "setup", "test")
    assert told["state"] == "walked", told["why"]
    assert [(one["check"], one["state"]) for one in told["checked"]] == [("journey.find_openrouter", "checked")]
    assert "800×720" in told["checked"][0]["what"] and told["findings"] == [], "no issue is made up for a clean build"


@needs_browser
@pytest.mark.slow
def test_a_seeded_defect_is_seen_before_a_stylesheet_fix_and_gone_after_it(tmp_path):
    """The proof: a checkout whose phone stylesheet pushes End call off the screen. Before the candidate the
    journey sees it at both phone sizes; with the candidate's stylesheet laid over, it is gone and nothing new
    appeared. Pictures of both sides are kept."""
    broken, fixed = tmp_path / "broken", tmp_path / "fixed"
    screens.copy(REPO, broken)
    (broken / "scripts").mkdir(exist_ok=True)
    clean = (REPO / PHONE_CSS).read_text(encoding="utf-8")
    (broken / PHONE_CSS).write_text(clean + (FIXTURES / "call_end_pushed_off.css").read_text(encoding="utf-8"), encoding="utf-8")
    (fixed / PHONE_CSS).parent.mkdir(parents=True)
    (fixed / PHONE_CSS).write_text(clean, encoding="utf-8")

    before = screens.walk(broken, "phone calls", "test")
    assert before["state"] == "walked", before["why"]
    seen = next(one for one in before["findings"] if one["rule"] == "phone.call.end_unreachable")
    told = screens.compare(broken, fixed, seen, build="test", pictures=tmp_path / "pictures")
    assert told["state"] == "walked", told["why"]
    assert seen["fingerprint"] in told["base"]["findings"] and seen["fingerprint"] not in told["candidate"]["findings"]
    assert set(told["candidate"]["findings"]) <= set(told["base"]["findings"]), "the fix brought nothing new"
    assert all(one["state"] == "checked" for one in told["base"]["checked"] + told["candidate"]["checked"])
    assert told["pictures"]["base"] and told["pictures"]["candidate"]
    assert os.listdir(tmp_path / "pictures" / "base") and os.listdir(tmp_path / "pictures" / "candidate")


def test_untrusted_checkout_cannot_supply_the_runner_or_vault(tmp_path):
    root = source(tmp_path)
    (root / screens.SCRIPT).write_text("raise AssertionError('untrusted')", encoding="utf-8")

    def inspect(command, tree, env, timeout, stop):
        assert (tree / screens.SCRIPT).read_bytes() == (REPO / screens.SCRIPT).read_bytes()
        assert not (tree / "core/one.py").exists()
        assert "keyring" not in (tree / "core/secrets.py").read_text(encoding="utf-8")
        return 0, json.dumps({"findings": [], "checked": [JOURNEY]})

    assert screens.walk(root, "setup", run=inspect)["state"] == "walked"

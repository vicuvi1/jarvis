"""Reading Jarvis's own source for things worth a look (round 4, brief 03): every finding has a
rule, a place and how sure it is; the defects of the reviewed revision are found in small copies
of them and no longer in copies put right; nothing of a checkout is run; and what was read is
not read again until it changes."""
import shutil
import time
from pathlib import Path

import pytest

from plugins.growth import code_review, findings

FIXTURES = Path(__file__).parent / "fixtures" / "review"
ROOT = Path(__file__).parent.parent
ALL = {"settings.search.misses_action", "providers.remove.changes_destination", "calls.callback.without_owner",
       "timing.first_sound_as_answer", "models.capability.not_declared"}


def scope(root, cache=None, **more):
    return {"root": root, "build": "invented", "area": "all", "cache": {} if cache is None else cache, **more}


def rules(result) -> set:
    return {one["rule"] for one in result["findings"]}


def test_a_finding_has_its_rule_its_place_and_how_sure_it_is():
    one = findings.make("settings.search.misses_action", "Settings search", "abc1234", "code", "ui/web/index.html:682 (#provider-new)",
                        "It can't be found.", "It is reached only by knowing its tab.", "needs_verification",
                        "List it.", "Type its words: it is found.", scenario="provider-new")
    assert set(one) == set(findings.KEYS) and findings.problems(one) == []
    again = findings.fingerprint("settings.search.misses_action", "Settings search", "provider-new")
    assert one["fingerprint"] == again != findings.fingerprint("settings.search.misses_action", "Settings search", "other")
    for change, why in (({"where": r"C:\Users\somebody\jarvis\ui\web\index.html"}, "place on this PC"),
                        ({"where": "/home/somebody/jarvis/ui"}, "place on this PC"),
                        ({"confidence": "certain"}, "confidence"), ({"kind": "bug"}, "kind"), ({"rule": "Search Is Bad"}, "rule is an id"),
                        ({"confidence": "verified"}, "says what was run"), ({"kind": "design"}, "opinion"),
                        ({"observed": "x" * 601}, "longer"), ({"test": ""}, "empty"), ({"evidence": ["a"] * 13}, "evidence")):
        assert why in " ".join(findings.problems(one | change)), change
    assert findings.problems(dict(one, extra=1)) and findings.problems("a sentence")
    with pytest.raises(ValueError, match="confidence"):
        findings.make("a.b", "c", "d", "ui", "e", "f", "g", "sure", "h", "i")


def test_the_defects_of_the_reviewed_revision_are_found_and_the_same_places_put_right_are_clean():
    before = code_review.review(scope(FIXTURES / "before"))
    assert rules(before) == ALL
    for one in before["findings"]:
        assert findings.problems(one) == [] and one["confidence"] == "needs_verification" and one["kind"] == "code"
        assert one["build"] == "invented" and "rewrite" not in one["proposal"].lower().replace("no rewrite", "")
    where = {one["rule"]: one["where"] for one in before["findings"]}
    assert where["providers.remove.changes_destination"] == "core/providers.py:5 (remove)"
    assert where["calls.callback.without_owner"] == "plugins/companion/web/call.js:2 (openCallSocket)"
    assert where["settings.search.misses_action"] == "ui/web/index.html:7 (#provider-new)"
    assert [one["check"] for one in before["checked"]] == [rule["id"] for rule in code_review.RULES]

    after = code_review.review(scope(FIXTURES / "after"))
    assert after["findings"] == [] and len(after["checked"]) == 5, "the same places, put right: nothing to say"


def test_only_the_asked_area_is_read_and_without_a_checkout_nothing_is_claimed():
    setup = code_review.review(scope(FIXTURES / "before", area="setup"))
    assert rules(setup) == {"settings.search.misses_action", "providers.remove.changes_destination"}
    assert rules(code_review.review(scope(FIXTURES / "before", area="phone calls"))) == {"calls.callback.without_owner"}
    for nowhere in (None, FIXTURES / "not there"):
        nothing = code_review.review(scope(nowhere))
        assert nothing["findings"] == [] and all("no source checkout" in one["what"] for one in nothing["checked"])


def test_what_was_read_is_kept_until_it_changes_moves_or_goes(tmp_path):
    root = tmp_path / "checkout"
    shutil.copytree(FIXTURES / "before", root)
    cache = {}
    first = code_review.review(scope(root, cache))
    assert not any(one["reused"] for one in first["checked"])
    files = code_review.index(root, cache)
    assert (files["read"], files["reused"]) == (0, len(files["files"])) and files["complete"]
    again = code_review.review(scope(root, cache))
    assert all(one["reused"] for one in again["checked"]) and again["findings"] == first["findings"]

    shutil.copy(FIXTURES / "after" / "core" / "providers.py", root / "core" / "providers.py")  # one file is put right
    changed = code_review.review(scope(root, cache))
    reused = {one["check"]: one["reused"] for one in changed["checked"]}
    assert reused == {"settings.search.misses_action": True, "providers.remove.changes_destination": False,
                      "calls.callback.without_owner": True, "timing.first_sound_as_answer": True,
                      "models.capability.not_declared": False}, "only the rules that read that file run again"
    assert "providers.remove.changes_destination" not in rules(changed)

    (root / "core" / "turns.py").rename(root / "core" / "turn_rules.py")  # moved: its facts go along, the rule looks again
    (root / "plugins" / "growth" / "models.py").unlink()
    files = code_review.index(root, cache)
    assert files["moved"] == 1 and files["read"] == 0 and files["gone"] == ["core/turns.py", "plugins/growth/models.py"]
    assert "plugins/growth/models.py" not in cache["index"]["files"] and "core/turn_rules.py" in cache["index"]["files"]
    assert "models.capability.not_declared" not in rules(code_review.review(scope(root, cache)))


def test_keys_data_build_products_and_links_out_are_never_read_and_nothing_is_run(tmp_path):
    root = tmp_path / "checkout"
    shutil.copytree(FIXTURES / "after", root)
    ran = tmp_path / "ran.txt"
    (root / "core" / "runs.py").write_text(f"open({str(ran)!r}, 'w').write('it ran')\nraise SystemExit\n", encoding="utf-8")
    (root / "core" / "broken.py").write_text("def (:\n", encoding="utf-8")
    for name in (".env", "core/.env.local", "core/credentials.json", "core/api_secret.py", "data/jarvis.json",
                 "build/stamp/out.py", "ui/web/vendor.min.js", "plugins/x/__pycache__/x.py", "core/picture.png", "notes.py"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("SECRET = 'sk-invented'\n", encoding="utf-8")
    (root / "core" / "huge.py").write_text("x = 1\n" * 200_000, encoding="utf-8")
    outside = tmp_path / "outside.py"
    outside.write_text("OUTSIDE = 1\n", encoding="utf-8")
    try:
        (root / "core" / "link.py").symlink_to(outside)
    except OSError:
        pass  # Windows without the right to make links
    cache = {}
    result = code_review.review(scope(root, cache))
    read = set(cache["index"]["files"])
    assert result["findings"] == [] and not ran.exists()
    assert {"core/runs.py", "core/broken.py", "core/providers.py"} <= read and cache["index"]["files"]["core/broken.py"]["broken"]
    assert not read & {".env", "core/.env.local", "core/credentials.json", "core/api_secret.py", "data/jarvis.json", "build/stamp/out.py",
                       "ui/web/vendor.min.js", "plugins/x/__pycache__/x.py", "core/picture.png", "notes.py", "core/huge.py", "core/link.py"}
    assert "sk-invented" not in str(cache) and "SECRET" not in str(cache), "facts are names and places, never text"


def test_a_review_that_must_stop_says_so_and_keeps_nothing_half_done():
    stopped = code_review.review(scope(FIXTURES / "before", stop=lambda: True))
    assert stopped["findings"] == [] and all("had to stop" in one["what"] for one in stopped["checked"])
    late = code_review.review(scope(FIXTURES / "before", deadline=time.monotonic() - 1))
    assert late["findings"] == [] and all("had to stop" in one["what"] for one in late["checked"])
    cache = {}
    code_review.review(scope(FIXTURES / "before", cache, stop=lambda: True))
    assert not any(key.startswith("rule:") for key in cache)
    assert rules(code_review.review(scope(FIXTURES / "before", cache))) == ALL


def test_example_a_removing_the_service_that_answers_was_tried_on_disposable_data(tmp_path, monkeypatch):
    """On 7f1579a remove() set both roles to Claude. The check runs the project's own remove() with a
    throwaway settings database and a pretend keyring; what it finds decides whether the advice stands."""
    from core import providers

    real_keyring = providers.Secrets
    showed = code_review.removal_resets_roles(tmp_path)
    assert providers.Secrets is real_keyring and code_review.PretendKeyring.kept == {}, "the pretend keyring is gone again"
    assert showed in (False, None), "this branch no longer hands the roles to Claude unasked: the old advice is retired"

    def as_on_7f1579a(settings, provider_id):
        settings.set("providers", [p for p in settings.get("providers") if p["id"] != provider_id])
        for key in ("brain", "jobs_brain"):
            if settings.get(key) == provider_id:
                settings.set(key, providers.CLAUDE)

    monkeypatch.setattr(providers, "remove", as_on_7f1579a)
    (tmp_path / "old").mkdir()
    assert code_review.removal_resets_roles(tmp_path / "old") is True
    (tmp_path / "confirm").mkdir()
    old = code_review.review(scope(FIXTURES / "before", area="setup", confirm=tmp_path / "confirm"))
    one = next(one for one in old["findings"] if one["rule"] == "providers.remove.changes_destination")
    assert one["confidence"] == "verified" and "pretend keyring" in one["evidence"][-1] and old["evidence"] == "build"
    assert "No request was observed" in one["consequence"] and findings.problems(one) == []


def test_example_b_one_invented_answer_shows_whether_growth_counts_the_real_wait(tmp_path, monkeypatch):
    """260 ms end of speech, an acknowledgement written at 550 ms, the answer at 6,200 ms: 6,460 ms.
    810 ms is only the first sound. With zero real turns a mismatch is one finding; on this branch
    the week has the 6,460, so the advice from the source's look is dropped."""
    from plugins.growth import report

    assert code_review.ACKNOWLEDGED["answer_output_ms"] + code_review.ACKNOWLEDGED["endpoint_ms"] == code_review.USEFUL_MS == 6460
    assert code_review.ACKNOWLEDGED["output_ms"] + code_review.ACKNOWLEDGED["endpoint_ms"] == code_review.FIRST_SOUND_MS == 810
    (tmp_path / "now").mkdir()
    assert code_review.week_shows_first_sound(tmp_path / "now") is False
    fixed = code_review.review(scope(FIXTURES / "before", area="voice", confirm=tmp_path / "now"))
    assert fixed["findings"] == [], "the copy looks like the old code, the running code counts right: no advice"

    real = report.week

    def as_on_7f1579a(db, end):
        week = real(db, end)
        week = week[0] if isinstance(week, tuple) else week
        return {"timings": week["timings"], "total": week["total"]}, set()

    monkeypatch.setattr(report, "week", as_on_7f1579a)
    (tmp_path / "old").mkdir()
    assert code_review.week_shows_first_sound(tmp_path / "old") is True
    old = code_review.review(scope(FIXTURES / "before", area="voice", confirm=tmp_path / "old"))
    assert [(one["rule"], one["confidence"]) for one in old["findings"]] == [("timing.first_sound_as_answer", "verified")]
    assert "6,460" in old["findings"][0]["consequence"] and "810" in old["findings"][0]["consequence"]


def test_what_the_rules_say_about_this_checkout():
    """The checkout the tests run in. Each finding is a possible mismatch the source alone can't settle."""
    result = code_review.review(scope(ROOT))
    assert all(findings.problems(one) == [] and one["confidence"] == "needs_verification" for one in result["findings"])
    assert not rules(result) & {"providers.remove.changes_destination", "timing.first_sound_as_answer"}, "examples A and B are put right here"
    assert len(result["checked"]) == 5 and not any(one["reused"] for one in result["checked"])
    owners = [one["where"] for one in result["findings"] if one["rule"] == "calls.callback.without_owner"]
    assert all("openCallSocket" not in where for where in owners), "the late ticket of brief 01 is not among them"

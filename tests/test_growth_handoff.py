"""Copy for Fable (round 4, brief 05): a finding becomes a brief with everything needed to build it, and
nothing personal."""
from plugins.growth import handoff

FOUND = {"rule": "settings.search.misses_action", "component": "Settings search", "build": "7f1579a", "kind": "ui",
         "where": "ui/web/prefs.js settingTargets", "observed": "Searching for OpenRouter returned no result.",
         "consequence": "The owner can't find where to connect a service.", "confidence": "verified",
         "proposal": "Add a direct result that opens the right preset.",
         "test": "Type OpenRouter and press Enter: the service is selected and Model has the keyboard.",
         "fingerprint": "f1", "evidence": ["search at 800x720", "search at 1440x900"], "title": "Make OpenRouter easy to find"}


def test_one_finding_is_a_brief_somebody_can_build_from():
    text = handoff.brief([FOUND], "7f1579a")
    for needed in ("build 7f1579a", "Make OpenRouter easy to find", "Interface, verified by a check", "settings.search.misses_action",
                   "Where: ui/web/prefs.js settingTargets", "Seen: Searching for OpenRouter", "Change: Add a direct result",
                   "Done when: Type OpenRouter", "made-up data", "Going back", "nothing has been changed yet"):
        assert needed in text, needed
    assert "1. " not in text and handoff.brief([], "7f1579a") == ""


def test_the_top_three_are_numbered_and_a_fourth_stays_out():
    more = [FOUND | {"title": f"Idea {at}", "kind": "design", "confidence": "opinion"} for at in range(4)]
    text = handoff.brief(more, "abc1234")
    assert [f"{at}. Idea {at - 1}" in text for at in (1, 2, 3)] == [True] * 3 and "Idea 3" not in text
    assert "an opinion, not a defect" in text and "improvements found" in text


def test_nothing_shaped_like_a_key_or_a_path_of_this_pc_gets_into_a_brief():
    bad = FOUND | {"observed": "The key sk-or-v1-abcdef0123456789abcdef0123456789 was in C:\\Users\\someone\\jarvis\\data\\x.db\nand more",
                   "evidence": ["/home/someone/secret.txt", "a" * 64], "title": "x" * 2000}
    text = handoff.brief([bad], "b")
    assert "sk-or-v1" not in text and "someone" not in text and "a" * 40 not in text
    assert "[left out]" in text and "[a path on this PC]" in text
    assert all(len(line) <= handoff.LONGEST_LINE + 40 for line in text.splitlines())

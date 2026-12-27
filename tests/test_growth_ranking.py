"""What the Growth room shows first (round 4, brief 05)."""
from plugins.growth import findings, ranking


def found(rule, kind="code", sure="needs_verification", where="core/x.py:1", new=False, scenario=""):
    evidence = ["ran it"] if sure == "verified" else []
    return findings.make(rule, "Part", "b1", kind, where, "Seen.", "Matters.", sure, "Do this. And more words.", "It works.",
                         scenario, evidence) | {"key": findings.fingerprint(rule, "Part", scenario), "new": new}


def test_what_was_run_comes_first_and_the_three_are_spread_out():
    made = ranking.cards([found("settings.a.b", "ui", "verified"), found("settings.a.c", "ui", "verified", where="ui/y.js:2"),
                          found("providers.x.y"), found("calls.cb.owner", where="plugins/companion/web/call.js:9"),
                          found("growth.models.far", "design", "opinion")],
                         [{"key": "slow|desk", "finding": "Slow on 6 of 24 replies.", "source": "desktop_key", "current": 3, "score": 9},
                          {"key": "wish", "source": "", "current": 0, "score": 1}])
    first, rest, opinions = ranking.top(made)
    assert [card["places"][0] for card in first] == ["voice", "interface", "code"], "one of each before a second of any"
    assert first[0]["type"] == "idea", "what really happened to the user, counted, leads"
    assert first[1]["title"] == "Do this" and first[1]["label"] == "Verified interface issue"
    assert {card["key"] for card in opinions} == {"wish", findings.fingerprint("growth.models.far", "Part")}
    assert len(rest) == 2 and all(card["sure"] for card in rest)
    assert ranking.places(made[-2 if made[-1]["type"] == "idea" else -1]) and "phone" in next(
        card["places"] for card in made if card.get("rule") == "calls.cb.owner")


def test_one_cause_is_shown_once_and_new_before_old():
    twice = [found("settings.a.b", "ui", "verified", scenario="800"), found("settings.a.b", "ui", "verified", scenario="1440"),
             found("voice.route.words_differ", "ui", "verified", where="settings", new=True)]
    first, rest, _ = ranking.top(ranking.cards(twice, []))
    assert [card["rule"] for card in first] == ["voice.route.words_differ", "settings.a.b"] and len(rest) == 1
    assert ranking.top([]) == ([], [], [])


def test_what_a_model_suggested_says_so():
    made = ranking.cards([found("ai.code_review.suggestion"), found("ai.ui_review.suggestion", "design", "opinion")], [])
    assert [card["label"] for card in made] == ["Suggested by a model · not run", "Suggested by a model · an opinion"]

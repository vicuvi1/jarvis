"""Which three things the Growth room shows first (round 4, brief 05).

Two kinds of things can be shown: a finding of a review (plugins/growth/findings.py) and a group from
the talk log (ideas.ranked). What was measured or run comes before what a rule only read; what is new
comes before what was seen before; one cause is shown once; and the three are spread over interface,
code, voice and phone where there is something in each. A design idea and a saved wish are opinions:
they are listed apart and never among the three.
"""
from textwrap import shorten

PLACES = ("interface", "code", "voice", "phone")
VOICE_RULES = ("voice.", "timing.")
PHONE_RULES = ("phone.", "calls.")
LABELS = {("ui", "verified"): "Verified interface issue", ("code", "verified"): "Verified code issue",
          ("ui", "needs_verification"): "Needs verification · Interface", ("code", "needs_verification"): "Needs verification · Code"}
SURE = {"verified": 2, "needs_verification": 1, "opinion": 0}


def places(card: dict) -> list[str]:
    """The filters a card is found under."""
    if card["type"] == "idea":
        return ["phone" if str(card.get("source", "")).startswith("phone") else "voice"]
    found = ["interface" if card["kind"] in ("ui", "design") else "code"]
    if card["rule"].startswith(VOICE_RULES):
        found.append("voice")
    if card["rule"].startswith(PHONE_RULES):
        found.append("phone")
    return found


def label(finding: dict) -> str:
    """How sure a card is, in words. What a model suggested says so: nothing ran it."""
    if finding["rule"].startswith("ai."):
        return "Suggested by a model · " + ("an opinion" if finding["kind"] == "design" else "not run")
    return LABELS.get((finding["kind"], finding["confidence"]), "Design opportunity")


def title(finding: dict) -> str:
    """The proposal's first sentence: what to do, in a line."""
    words = finding["proposal"].strip()
    end = min((at for at in (words.find(". "), words.find(": ")) if at > 0), default=len(words))
    return shorten(words[:end].rstrip("."), 120, placeholder="…")


def cards(findings: list[dict], groups: list[dict]) -> list[dict]:
    """Everything the room can show, each with its key, where it belongs and how sure it is."""
    made = []
    for group in groups:
        counted = bool(group.get("finding"))
        made.append({"type": "idea", "key": group["key"], "source": group.get("source", ""), "sure": 2 if counted else 0,
                     "new": bool(group.get("current")), "cause": group["key"], "weight": group.get("score", 0)})
    for finding in findings:
        made.append(finding | {"type": "finding", "title": title(finding), "sure": SURE[finding["confidence"]],
                               "label": label(finding),
                               "cause": f"{finding['rule']}|{finding['where'].split(':')[0]}", "weight": 0})
    for card in made:
        card["places"] = places(card)
    return made


def top(made: list[dict], most: int = 3) -> tuple[list[dict], list[dict], list[dict]]:
    """(the first ones, the rest of what is a problem, the opinions)."""
    problems = sorted((card for card in made if card["sure"]), key=lambda card: (card.get("penalty", 0), -card["sure"], not card["new"], -card["weight"]))
    seen, single = set(), []
    for card in problems:  # one cause once: the surest one of it
        if card["cause"] not in seen:
            seen.add(card["cause"])
            single.append(card)
    first = []
    while len(first) < most and len(first) < len(single):
        taken = {card["places"][0] for card in first}
        fresh = [card for card in single if card not in first and card["places"][0] not in taken]
        first.append((fresh or [card for card in single if card not in first])[0])
    rest = [card for card in problems if card not in first]
    return first, rest, [card for card in made if not card["sure"]]

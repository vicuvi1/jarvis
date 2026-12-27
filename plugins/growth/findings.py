"""What a review of Jarvis itself hands on (round 4, brief 03): one finding is one plain dict.

Every finding names where it was seen and how sure it is. A rule that only read the source can
say "needs_verification"; "verified" needs something that was run (a journey on the real page, a
check on disposable data); "opinion" is a design idea and never a defect. Nothing here asks a
language model.
"""
import hashlib
import re

KEYS = ("rule", "component", "build", "kind", "where", "observed", "consequence", "confidence",
        "proposal", "test", "fingerprint", "evidence")
KINDS = ("code", "ui", "design", "conversation")
CONFIDENCE = ("verified", "needs_verification", "opinion")
LONGEST = 600  # characters of one sentence field
MOST_EVIDENCE = 12
# A drive letter, a home folder or a network share: where the PC keeps things is nobody's business
MACHINE_PATH = re.compile(r"(?i)\b[a-z]:[\\/]|\\\\|/(?:home|users)/|~/")


def fingerprint(rule: str, component: str, scenario: str = "") -> str:
    """The same for the same rule, component and scenario, whatever the words around it say:
    Later and Never are saved under it."""
    return hashlib.sha256(f"{rule}|{component}|{scenario}".encode()).hexdigest()[:16]


def digest(text: str) -> str:
    """A short mark of some evidence (a file's content, a page's state) that isn't the evidence itself."""
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:12]


def make(rule: str, component: str, build: str, kind: str, where: str, observed: str,
         consequence: str, confidence: str, proposal: str, test: str, scenario: str = "",
         evidence: tuple | list = ()) -> dict:
    """One finding. Raises ValueError when it doesn't fit (problems)."""
    finding = {"rule": rule, "component": component, "build": build, "kind": kind, "where": where,
               "observed": observed, "consequence": consequence, "confidence": confidence,
               "proposal": proposal, "test": test,
               "fingerprint": fingerprint(rule, component, scenario),
               "evidence": [str(one) for one in evidence]}
    wrong = problems(finding)
    if wrong:
        raise ValueError(f"{rule}: {wrong[0]}")
    return finding


def problems(finding) -> list[str]:
    """Why this is no finding; empty when it is one."""
    if not isinstance(finding, dict) or set(finding) != set(KEYS):
        return ["a finding has exactly these keys: " + ", ".join(KEYS)]
    wrong = []
    for key in KEYS[:-1]:
        value = finding[key]
        if not isinstance(value, str) or not value.strip():
            wrong.append(f"{key} is empty")
        elif len(value) > LONGEST:
            wrong.append(f"{key} is longer than {LONGEST} characters")
        elif MACHINE_PATH.search(value):
            wrong.append(f"{key} names a place on this PC")
    if wrong:
        return wrong
    if not re.fullmatch(r"[a-z0-9_]+(\.[a-z0-9_]+)+", finding["rule"]):
        wrong.append("rule is an id like settings.search.misses_action")
    if finding["kind"] not in KINDS:
        wrong.append("kind is one of " + ", ".join(KINDS))
    if finding["confidence"] not in CONFIDENCE:
        wrong.append("confidence is one of " + ", ".join(CONFIDENCE))
    if (finding["kind"] == "design") != (finding["confidence"] == "opinion"):
        wrong.append("a design idea is an opinion, and nothing else is")
    evidence = finding["evidence"]
    if not isinstance(evidence, list) or len(evidence) > MOST_EVIDENCE or not all(
            isinstance(one, str) and 0 < len(one) <= 200 and not MACHINE_PATH.search(one) for one in evidence):
        wrong.append(f"evidence is at most {MOST_EVIDENCE} short lines without places on this PC")
    if finding["confidence"] == "verified" and not evidence:
        wrong.append("a verified finding says what was run")
    return wrong

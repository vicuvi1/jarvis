"""Copy for Fable: one finding, or the top three, as a plain-text brief somebody can build from.

Only what a finding already holds goes in: its rule, where it is, what was seen, what to change and how
to tell it worked. Never keys, the user's words, whole source files or pictures; the room shows the
text before it is copied, and nothing here sends it anywhere. Copying a brief changes no code and
gives nobody leave to.
"""
import re

LONGEST_LINE = 600
PARTS = (("Where", "where"), ("Seen", "observed"), ("Why it matters", "consequence"), ("Change", "proposal"),
         ("Done when", "test"))
KINDS = {"code": "Code", "ui": "Interface", "design": "Design idea (an opinion, not a defect)", "conversation": "Conversations"}
SURE = {"verified": "verified by a check", "needs_verification": "needs verification", "opinion": "an opinion"}
# What must never leave in a brief, whatever a finding's text holds: something shaped like a key, or a path on this PC
SECRET = re.compile(r"\b(?:sk|pk|rk|key|ghp|gho|xox[abp])[-_][A-Za-z0-9_\-]{12,}\b|\b[A-Za-z0-9_\-]{40,}\b")
MACHINE_PATH = re.compile(r"\b[A-Za-z]:\\[^\s\"']+|/(?:home|Users)/[^\s\"']+")


def clean(text) -> str:
    """One line of plain text without anything shaped like a secret or a path of this PC."""
    line = " ".join(str(text or "").split())
    line = MACHINE_PATH.sub("[a path on this PC]", SECRET.sub("[left out]", line))
    return line[:LONGEST_LINE]


def one(finding: dict, number: int | None = None) -> str:
    head = f"{number}. " if number else ""
    lines = [f"{head}{clean(finding.get('title') or finding.get('proposal'))}",
             f"Kind: {KINDS.get(finding.get('kind'), 'Other')}, {SURE.get(finding.get('confidence'), 'needs verification')}",
             f"Rule: {clean(finding.get('rule'))} · Part: {clean(finding.get('component'))}"]
    lines += [f"{name}: {clean(finding.get(key))}" for name, key in PARTS if finding.get(key)]
    if finding.get("evidence"):
        lines.append("Evidence: " + "; ".join(clean(piece) for piece in finding["evidence"][:6]))
    return "\n".join(lines)


def brief(findings: list[dict], build: str) -> str:
    """The text for the clipboard. Up to three findings; steps use made-up data only."""
    chosen = findings[:3]
    if not chosen:
        return ""
    several = len(chosen) > 1
    body = "\n\n".join(one(finding, at + 1 if several else None) for at, finding in enumerate(chosen))
    return "\n".join([
        f"Jarvis, build {clean(build) or 'unknown'}: {'improvements' if several else 'an improvement'} found by Growth's own review.",
        "Work on the newest checkout. Reproduce with made-up data in a temporary profile before changing anything.",
        "",
        body,
        "",
        "Scope: the smallest change that makes \"Done when\" true. Add a test that fails before and passes after.",
        "Going back: revert that change alone; saved settings, decisions and cost history stay.",
        "This brief came from a check, not from a decision: nothing has been changed yet.",
    ])

"""Choose one response model after local commands. No model or web text can opt in."""
import re
from datetime import datetime

from core.usage import spend_since
from voice.speech import LLM_MODEL

FAST = (LLM_MODEL, "low")
COMPARE = ("claude-sonnet-5-5", "medium")
DEEP = ("claude-opus-5-5", "high")
MAXIMUM = re.compile(r"^(?:use )?(?:maximum intelligence|deep reasoning)\b[:, ]*(.*)", re.IGNORECASE)
RESEARCH = re.compile(r"^(?:please )?(?:research|investigate|fact.check|cross.check) (.{6,})", re.IGNORECASE)
CODE = re.compile(r"^(?:please )?(?:build|implement|fix|create|refactor|debug) .*\b"
                  r"(?:app|application|program|function|code|bug|script|website|api)\b", re.IGNORECASE)
ANALYSIS = re.compile(r"\b(?:business (?:opportunity|plan|idea|case)|root cause|"
                      r"trade.offs|feasibility|risk analysis|step.by.step proof|"
                      r"analy[sz]e|evaluate|reason through|in depth|in detail)\b", re.IGNORECASE)
COMPARISON = re.compile(r"\b(?:compare|contrast|versus|pros and cons|differences between|"
                        r"which (?:of|is better)|vs)\b", re.IGNORECASE)


def classify(text):
    if MAXIMUM.match(text):
        return "maximum"
    if CODE.match(text):
        return "coding"
    if RESEARCH.fullmatch(text):
        return "research"
    if ANALYSIS.search(text):
        return "deep"
    if COMPARISON.search(text):
        return "compare"
    return "fast"


def available(manager):
    """The daily cap guards upgrades even if the paid background jobs switch is off."""
    limit = manager.app_settings.get("daily_limit")
    if not limit or limit <= 0 or manager.private or manager.pause_reason():
        return False
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return sum(spend_since(manager.db, midnight.timestamp()).values()) < limit


def choose(manager, kind):
    if kind == "fast" or manager.app_settings.get("intelligence") != "adaptive":
        return FAST
    if not available(manager):
        return FAST
    if kind in ("maximum", "deep"):
        return DEEP
    return COMPARE if kind == "compare" else FAST

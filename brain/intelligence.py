"""Which model answers. Plain rules, in this order: the user's own command, the daily limit,
research, questions that need careful reasoning, and Haiku for everything else.
No model or web text can opt in: only what the user said or typed at the PC is looked at."""
import re
from dataclasses import dataclass, replace
from datetime import datetime

from brain.prompts import LLM_MODEL
from core.usage import spend_since

HAIKU, SONNET, OPUS = LLM_MODEL, "claude-sonnet-5-6", "claude-opus-5-6"
NAMES = {HAIKU: "Haiku", SONNET: "Sonnet", OPUS: "Opus"}

MAXIMUM = re.compile(r"^(?:use )?(?:maximum intelligence|deep reasoning)\b[:, ]*(.*)", re.IGNORECASE)
THINK_HARDER = re.compile(
    r"^(?:please |can you |could you )?think (?:harder|more carefully|deeper|longer|it through)"
    r"(?: (?:about|on) (?P<question>.+?))?(?: please)?[.!?]*$", re.IGNORECASE)
RESEARCH = re.compile(
    r"^(?:(?:hey jarvis,?|jarvis,?|please|can you|could you|would you)\s+)*"
    r"(?:research|investigate|fact.check|cross.check|"
    r"cerceteaz[aă]|investigheaz[aă]|verific[aă] (?:î|i)n detaliu) (.{6,})",
    re.IGNORECASE,
)
CODE = re.compile(r"^(?:please )?(?:build|implement|fix|create|refactor|debug) .*\b"
                  r"(?:app|application|program|function|code|bug|script|website|api)\b", re.IGNORECASE)
DEEP = re.compile(r"\b(?:think (?:hard|harder|carefully|deeply|it through)|reason (?:it|this|that) "
                  r"through|be thorough|thoroughly|step.by.step proof|root cause|trade.offs?|"
                  r"feasibility|risk analysis|business (?:opportunity|plan|idea|case)|"
                  r"pros and cons|compare|contrast|differences? between|"
                  r"which (?:one )?is better|(?:write|draft) (?:me )?an essay|"
                  r"g[aâ]nde[sșş]te.te (?:mai )?(?:bine|atent|profund)|"
                  r"analizeaz[aă] (?:î|i)n profunzime|avantaje [sșş]i dezavantaje|"
                  r"pro [sșş]i contra|care (?:e|este) mai bun[aă]?)\b", re.IGNORECASE)
CHEAPEST = re.compile(r"^(?:please )?(?:use|switch to|go back to) (?:the )?(?:cheapest|cheaper|"
                      r"everyday|normal) model(?: (?:for now|from now on|please))?[.!]*$", re.IGNORECASE)
# "Spend up to $2 on this" is about the job; "spend at most $50 on a gift" is part of the question.
SPEND = re.compile(r",? ?(?:and )?(?:spend|use) (?:up to|at most|no more than|max(?:imum)?) "
                   r"\$ ?(?P<dollars>\d+(?:\.\d+)?)(?: dollars?)? (?:on|for) (?:this|it|that)(?= *(?:[.,:;!?]|$))",
                   re.IGNORECASE)
WHY = re.compile(r"^why did you (?:use|pick|choose|switch to) (?:opus|sonnet|haiku|that model|"
                 r"a (?:bigger|stronger|smarter|different|cheaper) model)\??$", re.IGNORECASE)

NEVER_FOR_THIS = re.compile(r"^(?:please )?(?:never|don't|do not) (?:again )?use (?:opus|sonnet|a (?:bigger|stronger|"
                            r"smarter) model|that model) (?:again )?for (?:this|that|these|those|questions like "
                            r"(?:this|that))(?: kind(?: of question)?| questions)?(?: again)?[.!]*$", re.IGNORECASE)


@dataclass(frozen=True)
class Choice:
    """mode: everyday, deep, research or coding. reason: one short line for the window, spoken
    only when the user asks why."""

    mode: str
    model: str
    effort: str
    reason: str = ""
    kind: str = ""  # of an automatic upgrade: "deep" or "research"

    @property
    def settings(self) -> tuple[str, str]:
        return self.model, self.effort


EVERYDAY = Choice("everyday", HAIKU, "low")


def classify(text: str) -> str:
    """What kind of request it is: maximum, think, coding, research, deep or everyday."""
    if MAXIMUM.match(text):
        return "maximum"
    if THINK_HARDER.match(text):
        return "think"
    if CODE.match(text):
        return "coding"
    if RESEARCH.fullmatch(text):
        return "research"
    if DEEP.search(text):
        return "deep"
    return "everyday"


def spent_today(db) -> float:
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return sum(spend_since(db, midnight.timestamp()).values())


def choose(text: str, settings, spent: float, cheapest: bool = False) -> Choice:
    """The model for this request. Automatic upgrades need Automatic mode and a daily limit
    that is on and not reached; the user's own "think harder" only needs the limit not reached."""
    kind = classify(text)
    limit = settings.get("daily_limit") or 0
    limit_reached = replace(EVERYDAY, reason=f"Today's ${limit:g} limit is reached, so Haiku answered.")
    if cheapest:
        return replace(EVERYDAY, reason="You asked for the cheapest model.")
    if kind in ("maximum", "think"):
        if limit and spent >= limit:
            return limit_reached
        why = "You asked me to think harder." if kind == "think" else "You asked for maximum intelligence."
        return Choice("deep", OPUS, "high", why)
    if kind == "coding":
        return replace(EVERYDAY, mode="coding")
    if kind in (settings.get("never_upgrade") or []):
        return replace(EVERYDAY, reason="You keep questions like this with Haiku.")
    if kind == "everyday" or settings.get("intelligence") != "adaptive" or not limit:
        return EVERYDAY
    if spent >= limit:
        return limit_reached
    if kind == "research":
        return Choice("research", OPUS, "medium", "Research runs as a background job.", "research")
    return Choice("deep", SONNET, "medium", "This needed careful reasoning.", "deep")


def never_again(settings, kind: str, never: bool = True):
    """Questions of this kind ("deep", "research") stay with Haiku from now on, or no longer do."""
    kept = [one for one in settings.get("never_upgrade") if one != kind]
    settings.set("never_upgrade", [*kept, kind] if never else kept)


def money(dollars: float) -> str:
    if 0 < dollars < 0.0005:
        return "under $0.001"
    return f"${dollars:.3f}" if dollars < 0.01 else f"${dollars:.2f}"


def cost_line(model: str, dollars: float | None, reason: str = "") -> str:
    """The small line under an answer in the window: "Haiku · $0.002"."""
    parts = [NAMES.get(model, model), "price unknown" if dollars is None else money(dollars)]
    return " · ".join(parts + ([reason] if reason else []))

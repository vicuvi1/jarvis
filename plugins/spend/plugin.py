"""Spend: "how much did I spend today?" answered from the usage log, without Claude."""
from datetime import datetime, timedelta

from core.plugin import BasePlugin, Intent, IntentMatch

SOURCE_NAMES = {"voice": "questions", "tasks": "background tasks", "dictation": "dictation",
                "second_opinion": "second opinions", "memory": "memory suggestions",
                "journal": "the journal", "meetings": "meeting notes"}
PERIOD = r"(?P<period>today|this week|this month)"


def period_start(period: str, now: datetime) -> datetime:
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == "this week":
        return midnight - timedelta(days=now.weekday())
    return midnight.replace(day=1) if period == "this month" else midnight


def money(dollars: float) -> str:
    """0.004 -> "less than a cent", 0.034 -> "3 cents", 1.239 -> "$1.24"."""
    if dollars >= 1:
        return f"${dollars:.2f}"
    cents = round(dollars * 100)
    if cents < 1:
        return "less than a cent"
    return "1 cent" if cents == 1 else f"{cents} cents"


def spend_sentence(period: str, spent: dict[str, float]) -> str:
    total = sum(spent.values())
    if not total:
        return f"Nothing {period}: Claude hasn't been used."
    if total < 0.005:
        return f"Less than a cent {period}."
    answer = f"About {money(total)} {period}"
    if len(spent) < 2:
        return answer + "."
    parts = [f"{money(dollars)} for {SOURCE_NAMES.get(source, source)}"
             for source, dollars in sorted(spent.items(), key=lambda item: -item[1])]
    return f"{answer}: {', '.join(parts)}."


class SpendPlugin(BasePlugin):
    """One instant command that says what Claude cost today, this week or this month."""

    def intents(self) -> list[Intent]:
        return [Intent(
            patterns=[rf"how much (?:did|have) (?:i|you|we) (?:spend|spent|cost)(?: {PERIOD})?",
                      (r"(?:what|how much) (?:did|does|has) (?:claude|jarvis|this) cost"
                       rf"(?: me)?(?: {PERIOD})?"),
                      rf"what(?:'s| is) my (?:claude )?(?:spend|spending|bill|cost)(?: {PERIOD})?"],
            handler=self.say_spend,
            examples=["How much did I spend today?", "What did Claude cost this month?"],
        )]

    async def say_spend(self, match: IntentMatch) -> str:
        period = (match.groups.get("period") or "today").lower()
        start = period_start(period, datetime.now())
        return spend_sentence(period, self.ctx.spend(start.timestamp()))

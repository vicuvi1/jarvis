"""Clock plugin: time and date without the LLM (here, in other cities, and how far away a day is),
plus a tool so Claude knows today's date."""
from datetime import datetime

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult
from plugins.clock.dates import (
    DAY,
    FROM_NOW,
    WEEKDAYS,
    any_of,
    full_date,
    read_day,
    read_from_now,
    time_in,
)


class ClockPlugin(BasePlugin):
    """Answers "what time is it (in Tokyo)", "what's the date" and "how many days until Christmas"."""

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[
                    r"what(?:'s| is) the (?:current |exact )?time(?: (?:right )?now)?",
                    r"what time is it(?: (?:right )?now)?",
                    r"(?:tell me|do you know) what time it is(?: (?:right )?now)?",
                    r"(?:tell me the )?(?:current |exact )?time(?: please)?",
                ],
                handler=self.say_time,
                examples=["What time is it?", "What's the time?"],
            ),
            Intent(
                patterns=[
                    r"what(?:'s| is) (?:the (?:current )?date|today's date)(?: today)?",
                    r"(?:what|which) day(?: of the week)? is (?:it(?: today)?|today)",
                    r"what date is (?:it(?: today)?|today)",
                    r"do you know what (?:day|date) it is(?: today)?",
                    r"what(?:'s| is) today",
                ],
                handler=self.say_date,
                examples=["What's the date?", "What day is it?", "What day of the week is it?"],
            ),
            Intent(
                patterns=[
                    r"what(?:'s| is) the (?:current |local )?time (?:right now )?in (?P<place>[^\W\d][\w .'-]{1,30}?)"
                    r"(?: (?:right )?now)?",
                    r"(?:(?:do you know |tell me )?what time (?:is it|it is)) (?:right now )?in "
                    r"(?P<place>[^\W\d][\w .'-]{1,30}?)(?: (?:right )?now)?",
                ],
                handler=self.say_time_in,
                examples=["What time is it in Tokyo?", "What's the time in New York right now?"],
            ),
            Intent(
                patterns=[
                    rf"how (?:many days|long)(?: is it| is left| left| are there| are left)? "
                    rf"(?:until|till|to) (?P<day>{DAY}|{any_of(WEEKDAYS)})",
                    rf"how many (?:more )?days (?:until|till) (?P<day>{DAY})",
                ],
                handler=self.say_days_until,
                examples=["How many days until Christmas?", "How long until March 5th?"],
            ),
            Intent(
                patterns=[
                    rf"(?:what|which) day(?: of the week)? (?:is|will) (?P<day>{DAY})(?: (?:be|fall) on)?",
                    rf"what(?:'s| is| will be) the date (?:in )?(?P<later>{FROM_NOW})(?: from (?:now|today))?",
                    rf"what (?:date|day) (?:is it |will it be |is )in (?P<later>{FROM_NOW})",
                ],
                handler=self.say_which_day,
                examples=["What day is Christmas?", "What day of the week is the 14th of January?",
                          "What's the date in 45 days?"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="now",
                description="Get the current local date, time and weekday.",
                input_schema={"type": "object", "properties": {}},
                handler=self.now,
            )
        ]

    def format_time(self, moment: datetime) -> str:
        if self.ctx.settings.get("time_format") == "12h":
            return moment.strftime("%I:%M %p").lstrip("0")
        return moment.strftime("%H:%M")

    async def say_time(self, match: IntentMatch) -> str:
        return f"It's {self.format_time(datetime.now())}."

    async def say_date(self, match: IntentMatch) -> str:
        today = datetime.now()
        return f"Today is {today:%A}, {today:%B} {today.day}."

    async def say_time_in(self, match: IntentMatch) -> str | None:
        """None (Claude answers) for a place without one known time zone, like "the US"."""
        there = time_in(match.groups["place"])
        if there is None:
            return None
        here = datetime.now()
        day = f" on {there:%A}" if there.date() != here.date() else ""
        return f"It's {self.format_time(there)}{day} in {match.groups['place']}."

    async def say_days_until(self, match: IntentMatch) -> str | None:
        today = datetime.now().date()
        day = read_day(match.groups["day"], today)
        if day is None or day < today:
            return None
        left = (day - today).days
        if not left:
            return "That's today!"
        return f"{left} day{'s' if left != 1 else ''}. It's on {full_date(day, today)}."

    async def say_which_day(self, match: IntentMatch) -> str | None:
        today = datetime.now().date()
        later = match.groups.get("later")
        day = read_from_now(later, today) if later else read_day(match.groups["day"], today)
        return f"{full_date(day, today)}." if day else None

    async def now(self, args: dict) -> ToolResult:
        moment = datetime.now()
        return ToolResult(f"{moment:%A}, {moment:%Y-%m-%d}, {self.format_time(moment)}")

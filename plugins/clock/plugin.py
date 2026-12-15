"""Clock plugin: time and date without the LLM, plus a tool so Claude knows today's date."""
from datetime import datetime

from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult


class ClockPlugin(BasePlugin):
    """Answers "what time is it" and "what's the date" instantly."""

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

    async def now(self, args: dict) -> ToolResult:
        moment = datetime.now()
        return ToolResult(f"{moment:%A}, {moment:%Y-%m-%d}, {self.format_time(moment)}")

"""Daily briefing: collects what other plugins know about today in one tool call, so Claude
can say it in a few natural sentences without four separate tool round trips."""
from datetime import datetime

from core.plugin import BasePlugin, Tool, ToolResult

SECTIONS = [
    ("Weather", "weather__forecast"),
    ("Calendar today", "google__calendar_today"),
    ("Timers and reminders", "timers__list"),
    ("Notes", "notes__list_notes"),
]


class BriefingPlugin(BasePlugin):
    """One tool that gathers today's weather, calendar, timers and notes."""

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="today",
                description=(
                    "Everything about today in one call: weather, calendar events, timers and "
                    "reminders, and notes. Call it when the user says good morning or asks for a "
                    "briefing or how their day looks, then summarize it in three or four short "
                    "spoken sentences: weather first, then what is due today."
                ),
                input_schema={"type": "object", "properties": {}},
                handler=self.today,
            ),
        ]

    async def today(self, args: dict) -> ToolResult:
        parts = [f"Now: {datetime.now():%A %d %B %Y, %H:%M}"]
        for title, tool in SECTIONS:
            result = await self.ctx.run_tool(tool, {})
            if not result.is_error:
                parts.append(f"{title}:\n{result.content}")
        return ToolResult("\n\n".join(parts), untrusted=True)

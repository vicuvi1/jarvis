"""Web search: a separate short Claude call with Anthropic's web search tool turned on.

Pipecat's Anthropic service only sends our own function tools, so the voice brain can't use
Anthropic's search tool directly. Instead Claude calls `web__search`, and this plugin asks
Claude again, this time with search on, and returns the short answer as untrusted data.
"""
from datetime import datetime

import anthropic

from core.plugin import BasePlugin, Tool, ToolResult
from core.settings import env_var

MODEL = "claude-haiku-5-5"
SEARCH_TOOL = "web_search_20250305"
MAX_RESUMES = 2
SYSTEM = (
    "Search the web and answer the question in at most three short spoken sentences, with "
    "the key facts, numbers and dates. No markdown, no links, no lists. If the results don't "
    "answer it, say so in one sentence."
)


class WebPlugin(BasePlugin):
    """Answers questions about current events, prices and facts from a live web search."""

    async def setup(self):
        self.client = anthropic.AsyncAnthropic(api_key=env_var("ANTHROPIC_API_KEY"))

    async def teardown(self):
        await self.client.close()

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="search",
                description=(
                    "Search the web for anything current or that you don't know for sure: news, "
                    "sports results, prices, opening hours, flights, recent events. Returns a "
                    "short answer from the search results."
                ),
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string", "description": "What to find out"}},
                    "required": ["query"],
                },
                handler=self.search,
            ),
        ]

    async def search(self, args: dict) -> ToolResult:
        question = f"{args['query']}\n(Today is {datetime.now():%A %d %B %Y}.)"
        tool = {"type": SEARCH_TOOL, "name": "web_search",
                "max_uses": self.ctx.settings.get("max_searches")}
        messages = [{"role": "user", "content": question}]
        for _ in range(MAX_RESUMES + 1):
            response = await self.client.messages.create(
                model=MODEL, max_tokens=1024, system=SYSTEM, tools=[tool], messages=messages,
                output_config={"effort": "low"},
            )
            if response.stop_reason != "pause_turn":
                break
            messages.append({"role": "assistant", "content": response.content})
        answer = " ".join(block.text for block in response.content if block.type == "text").strip()
        if not answer:
            return ToolResult("The search found nothing useful.", is_error=True)
        return ToolResult(answer, untrusted=True)

"""Web search. With a Tavily key: one direct search call (fast). Without: a separate short
Claude call with Anthropic's web search tool turned on.

Pipecat's Anthropic service only sends our own function tools, so the voice brain can't use
Anthropic's search tool directly. Instead Claude calls `web__search`, and this plugin asks
Claude again, this time with search on, and returns the short answer as untrusted data.
"""
from datetime import datetime

import anthropic
import httpx

from core.plugin import BasePlugin, Tool, ToolResult
from core.settings import env_var

MODEL = "claude-haiku-5-5"
SEARCH_TOOL = "web_search_20250305"
MAX_RESUMES = 2
TAVILY_URL = "https://api.tavily.com/search"
TAVILY_RESULTS = 4
SOURCES_LISTED = 5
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
        key = (self.ctx.settings.get("tavily_key") or "").strip()
        if key:
            return await self.search_tavily(args["query"], key)
        return await self.search_claude(args)

    async def search_tavily(self, query: str, key: str) -> ToolResult:
        """Tavily's short answer plus the top results, for Claude to answer from."""
        body = {"query": query, "search_depth": "fast", "include_answer": "basic",
                "max_results": TAVILY_RESULTS}
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(TAVILY_URL, json=body,
                                         headers={"Authorization": f"Bearer {key}"})
        if response.status_code == 401:
            return ToolResult("The Tavily key in Jarvis settings is not valid.", is_error=True)
        response.raise_for_status()
        found = response.json()
        parts = [f"Answer: {found['answer']}"] if found.get("answer") else []
        results = found.get("results", [])
        parts += [f"- {item['title']}: {item['content']}" for item in results]
        if not parts:
            return ToolResult("The search found nothing useful.", is_error=True)
        sources = sources_text([(item["title"], item.get("url", "")) for item in results])
        return ToolResult(f"(Searched {datetime.now():%d %B %Y}.)\n" + "\n".join(parts) + sources,
                          untrusted=True)

    async def search_claude(self, args: dict) -> ToolResult:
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
        found = [(page.title, page.url) for block in response.content
                 if block.type == "web_search_tool_result" and isinstance(block.content, list)
                 for page in block.content]
        return ToolResult(answer + sources_text(found), untrusted=True)


def sources_text(pages: list[tuple[str, str]]) -> str:
    """The pages a search read, one "- title — url" line each. The tasks plugin counts these
    lines for its report board."""
    lines = []
    for title, url in pages:
        line = f"- {title.strip() or url} — {url}"
        if url.startswith(("https://", "http://")) and line not in lines:
            lines.append(line)
    return "\nSources:\n" + "\n".join(lines[:SOURCES_LISTED]) if lines else ""

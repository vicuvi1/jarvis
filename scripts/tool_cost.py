"""What the tools Claude gets with every question cost: how many, how many tokens, and how
long Claude takes to its first word with all of them and with none.

    .\\.venv\\Scripts\\python scripts\\tool_cost.py           (count tokens: free)
    .\\.venv\\Scripts\\python scripts\\tool_cost.py --time    (also 12 short Haiku questions)

Result on 2026-12-12 (53 plugin tools + 7 Windows-MCP tools, 10,600 tokens with the system
prompt): first word after a median 448 ms with all 60 tools and 453 ms with none, and the
same on a cold prompt cache (459 ms and 562 ms). The tools are cached, so their number does
not slow answers down; a cached question costs about $0.0001 for them.
"""
import argparse
import asyncio
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import anthropic
from loguru import logger

from brain.mcp_servers import McpManager
from brain.pipeline import with_time_note
from core.db import connect
from core.plugin_manager import PluginManager
from core.settings import Settings, env_var
from voice.speech import BETA_HEADER, LLM_MODEL, THINKING, voice_prompt

QUESTIONS = ["What's the capital of Australia?", "How many legs does a spider have?",
             "Who wrote Hamlet?", "What's the tallest mountain on Earth?",
             "How many days are in a leap year?", "What colour do blue and yellow make?"]
HELLO = [{"role": "user", "content": "hi"}]


def as_api_tools(tools: dict) -> list[dict]:
    """Plugin or MCP tools (by full name) the way they are sent to Claude."""
    return [
        {"name": name, "description": tool.description,
         "input_schema": {"type": "object",
                          "properties": tool.input_schema.get("properties", {}),
                          "required": tool.input_schema.get("required", [])}}
        for name, (_, tool) in tools.items()
    ]


async def count(client, tools: list[dict], system: str | None = None) -> int:
    extra = {"tools": tools} if tools else {}
    if system:
        extra["system"] = system
    reply = await client.messages.count_tokens(model=LLM_MODEL, messages=HELLO, **extra)
    return reply.input_tokens


async def print_tokens(client, tools: list[dict]):
    system = voice_prompt()
    empty = await count(client, [])
    print(f"{len(tools)} tools. Tokens sent before every question: "
          f"{await count(client, tools, system) - empty} "
          f"(system prompt {await count(client, [], system) - empty}, "
          f"tools {await count(client, tools) - empty}).")
    print("Per plugin or MCP server (each line includes ~300 tokens that any tool use adds):")
    for source in sorted({tool["name"].split("__")[0] for tool in tools}):
        own = [tool for tool in tools if tool["name"].startswith(f"{source}__")]
        print(f"  {source:14} {len(own):2} tools {await count(client, own) - empty:6} tokens")


async def first_word_ms(client, tools: list[dict], question: str) -> int:
    """Ask like the voice app does (cached tools + system prompt, low effort) and time the
    first word of the answer."""
    system = [{"type": "text", "text": voice_prompt(), "cache_control": {"type": "ephemeral"}}]
    extra = {"tools": tools} if tools else {}
    began = time.perf_counter()
    stream = await client.messages.create(
        model=LLM_MODEL, max_tokens=300, stream=True, system=system,
        messages=[{"role": "user", "content": with_time_note(question)}],
        thinking=THINKING, output_config={"effort": "low"},
        extra_headers={"anthropic-beta": BETA_HEADER}, **extra)
    first = None
    async for event in stream:
        if first is None and event.type == "content_block_delta" and hasattr(event.delta, "text"):
            first = time.perf_counter() - began
    return round((first or time.perf_counter() - began) * 1000)


async def print_times(client, tools: list[dict]):
    for label, tool_set in (("all tools", tools), ("no tools", [])):
        await first_word_ms(client, tool_set, "Say hi.")
        times = [await first_word_ms(client, tool_set, question) for question in QUESTIONS]
        print(f"First word with {label}: {times} ms, median {statistics.median(times):.0f} ms")


async def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--time", action="store_true", help="also time 12 real Haiku answers")
    args = parser.parse_args()
    logger.remove()
    api_key = env_var("ANTHROPIC_API_KEY")
    if not api_key:
        print("ANTHROPIC_API_KEY is not set.")
        return
    db = connect()
    manager = PluginManager(Settings(db), db)
    await manager.load_all()
    mcp = McpManager(Settings(db), db)
    await mcp.start_all()
    tools = as_api_tools(manager.tools()) + as_api_tools(mcp.tools())
    client = anthropic.AsyncAnthropic(api_key=api_key)
    await print_tokens(client, tools)
    if args.time:
        await print_times(client, tools)
    await manager.teardown_all()
    await mcp.stop_all()


if __name__ == "__main__":
    asyncio.run(main())

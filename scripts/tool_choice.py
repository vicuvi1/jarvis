"""Does Claude pick the right tool? Sends about 100 sentences to the voice model, exactly as the
voice engine would, and compares the tool it wants to call with the one written in the corpus.

    .\\.venv\\Scripts\\python scripts\\tool_choice.py                        # all sentences
    .\\.venv\\Scripts\\python scripts\\tool_choice.py --area email           # one area
    .\\.venv\\Scripts\\python scripts\\tool_choice.py --json new.json        # also save the results
    .\\.venv\\Scripts\\python scripts\\tool_choice.py --against old.json     # what changed since then
    .\\.venv\\Scripts\\python scripts\\tool_choice.py --model claude-sonnet-5-6
    .\\.venv\\Scripts\\python scripts\\tool_choice.py --uncovered            # free: tools without a sentence

Run it after adding a plugin, changing a tool's description or changing the model. Each run is one
paid call per sentence and prints what it cost; it isn't added to Jarvis's own cost log.

No tool ever runs: this only reads which calls Claude asks for in its first reply. The plugins are
loaded with an empty temporary database (tests/routing_harness.py), so nothing of yours is sent.
Claude gets the tools of every plugin, also of those that aren't set up on this PC. Not tested:
MCP tools, and questions that Automatic would give to Sonnet or Opus.

Claude doesn't answer the same way each time: one or two sentences more or less can be chance.
The sentences are in tests/fixtures/tool_choice_corpus.json, which also explains its format.
"""
import argparse
import asyncio
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loguru import logger
from pipecat.adapters.llm.services.anthropic_adapter import AnthropicLLMAdapter
from pipecat.processors.aggregators.llm_context import LLMContext

from brain.pipeline import system_prompt, with_time_note
from brain.tool_bridge import SKIP_WHEN_NOT_READY, tools_schema
from core.llm import LLMError, claude_client, complete
from core.settings import env_var
from tests.routing_harness import Harness
from voice.speech import LLM_MODEL, NO_THINKING, voice_prompt

CORPUS_FILE = Path(__file__).resolve().parent.parent / "tests/fixtures/tool_choice_corpus.json"
AT_ONCE = 5
MAX_TOKENS = 4096


def load_corpus() -> dict:
    return json.loads(CORPUS_FILE.read_text(encoding="utf-8"))


def as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def fits(wanted, given) -> bool:
    """One argument: numbers and true/false must be equal, a text must be in what Claude gave."""
    if isinstance(wanted, (bool, int, float)):
        return given == wanted
    text = given if isinstance(given, str) else json.dumps(given, ensure_ascii=False)
    return any(option.lower() in text.lower() for option in as_list(wanted))


def wrong_args(wanted: dict, given: dict) -> list[str]:
    return [f"{name}={given.get(name)!r}, expected {value!r}" for name, value in wanted.items()
            if name not in given or not fits(value, given[name])]


def judge(item: dict, calls: list[dict], always_fine: list[str]) -> tuple[str, str]:
    """(verdict, why). Verdicts: right, no tool, wrong tool, wrong details, extra call."""
    left = list(calls)
    for expected in item["expect"]:
        tools = as_list(expected["tool"])
        same_tool = [call for call in left if call["tool"] in tools]
        if not same_tool:
            others = [call["tool"] for call in left if call["tool"] not in always_fine]
            return ("wrong tool" if others else "no tool",
                    f"expected {' or '.join(tools)}, got {', '.join(others) or 'none'}")
        wanted = expected.get("args", {})
        found = next((call for call in same_tool if not wrong_args(wanted, call["args"])), None)
        if not found:
            problems = wrong_args(wanted, same_tool[0]["args"])
            return "wrong details", f"{same_tool[0]['tool']}: {'; '.join(problems)}"
        left.remove(found)
    fine = [*always_fine, *item.get("fine", [])]
    extra = [call["tool"] for call in left if call["tool"] not in fine]
    return ("extra call", f"also called {', '.join(extra)}") if extra else ("right", "")


async def voice_request(manager) -> tuple[list, list]:
    """The system prompt and tools in the shape Pipecat sends them, with every plugin set up."""
    for name in SKIP_WHEN_NOT_READY:
        manager.plugins[name].plugin.not_ready = lambda: None
    prompt = system_prompt(voice_prompt(), await manager.prompt_context())
    context = LLMContext([{"role": "user", "content": "hi"}], tools=tools_schema(manager))
    params = await AnthropicLLMAdapter().get_llm_invocation_params(
        context, enable_prompt_caching=True, system_instruction=prompt)
    return params["system"], params["tools"]


async def ask(client, model: str, system: list, tools: list, item: dict, corpus: dict) -> dict:
    """Ask Claude one sentence and judge the calls it wants to make. Nothing is run."""
    text = with_time_note(item["text"], datetime.fromisoformat(corpus["now"]))
    try:
        reply = await complete([{"role": "user", "content": text}], system=system, tools=tools,
                               model=model, max_tokens=MAX_TOKENS, thinking=NO_THINKING,
                               client=client)
    except LLMError as error:
        return {"id": item["id"], "verdict": "not asked", "why": str(error), "calls": [],
                "said": "", "dollars": 0}
    calls = [{"tool": call.name, "args": call.input} for call in reply.tool_calls]
    verdict, why = judge(item, calls, corpus["always_fine"])
    return {"id": item["id"], "verdict": verdict, "why": why, "calls": calls, "said": reply.text,
            "dollars": reply.dollars or 0}


async def ask_all(client, model: str, system: list, tools: list, items: list[dict],
                  corpus: dict) -> list[dict]:
    """The first sentence goes alone, so the others find the tools in the prompt cache."""
    places = asyncio.Semaphore(AT_ONCE)

    async def one(item):
        async with places:
            return await ask(client, model, system, tools, item, corpus)

    first = await one(items[0])
    if first["verdict"] == "not asked":
        return [first]
    return [first, *await asyncio.gather(*(one(item) for item in items[1:]))]


def report(items: list[dict], results: list[dict]) -> str:
    """How many were right per area, then every sentence that went wrong and why."""
    by_id = {item["id"]: item for item in items}
    asked = [result for result in results if result["verdict"] != "not asked"]
    right = Counter(by_id[r["id"]]["area"] for r in asked if r["verdict"] == "right")
    total = Counter(by_id[r["id"]]["area"] for r in asked)
    lines = [f"{sum(right.values())} of {len(asked)} right", ""]
    lines += [f"  {area:26} {right[area]}/{count}" for area, count in total.items()]
    wrong = [result for result in results if result["verdict"] != "right"]
    if wrong:
        lines += ["", "Went wrong:"]
    for result in wrong:
        lines += [f"  {result['id']} {by_id[result['id']]['text']}",
                  f"       {result['verdict']}: {result['why']}"]
        if result["verdict"] == "no tool":
            lines.append(f"       Claude said: {result['said'][:150]!r}")
    return "\n".join(lines)


def changes(items: list[dict], old: list[dict], new: list[dict]) -> str:
    """The sentences that were right before and aren't now, and the other way round."""
    before = {result["id"]: result for result in old}
    texts = {item["id"]: item["text"] for item in items}
    lines = []
    for result in new:
        earlier = before.get(result["id"])
        if not earlier or "not asked" in (earlier["verdict"], result["verdict"]):
            continue
        if earlier["verdict"] == "right" and result["verdict"] != "right":
            lines.append(f"  worse   {result['id']} {texts[result['id']]} ({result['why']})")
        elif earlier["verdict"] != "right" and result["verdict"] == "right":
            lines.append(f"  better  {result['id']} {texts[result['id']]}")
    return "\n".join(["Changed since the older run:", *(lines or ["  nothing"])])


def uncovered(corpus: dict, tools: list[dict]) -> list[str]:
    """The tools no sentence expects."""
    expected = {name for item in corpus["items"] for call in item["expect"]
                for name in as_list(call["tool"])}
    return [tool["name"] for tool in tools if tool["name"] not in expected]


async def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--area", help="only the sentences of this area")
    parser.add_argument("--model", default=LLM_MODEL)
    parser.add_argument("--json", type=Path, help="save the results here")
    parser.add_argument("--against", type=Path, help="an older run (--json output) to compare with")
    parser.add_argument("--uncovered", action="store_true",
                        help="list the tools no sentence expects, without asking Claude")
    args = parser.parse_args()
    logger.remove()
    sys.stdout.reconfigure(encoding="utf-8")
    corpus = load_corpus()
    items = [item for item in corpus["items"] if args.area in (None, item["area"])]
    if not items:
        areas = dict.fromkeys(item["area"] for item in corpus["items"])
        print(f"No such area. There are: {', '.join(areas)}")
        return
    if not args.uncovered and not env_var("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set.")
        return
    client = None if args.uncovered else claude_client(retries=5)
    async with Harness() as harness:
        system, tools = await voice_request(harness.manager)
    if args.uncovered:
        names = uncovered(corpus, tools)
        print(f"{len(names)} of {len(tools)} tools have no sentence:", *names, sep="\n  ")
        return
    results = await ask_all(client, args.model, system, tools, items, corpus)
    await client.close()
    if results[0]["verdict"] == "not asked":
        print(f"Claude couldn't be asked: {results[0]['why']}")
        return
    print(f"{args.model}, {len(tools)} tools, corpus {corpus['version']}")
    print(report(items, results))
    print(f"\nThis run cost ${sum(result['dollars'] for result in results):.3f}.")
    if args.against:
        old = json.loads(args.against.read_text(encoding="utf-8"))
        print(f"\nThe older run: {old['model']}, {old['tools']} tools, {old['date']}")
        print(changes(items, old["results"], results))
    if args.json:
        saved = {"date": f"{datetime.now():%Y-%m-%d %H:%M}", "model": args.model,
                 "tools": len(tools), "corpus": corpus["version"], "results": results}
        args.json.write_text(json.dumps(saved, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())

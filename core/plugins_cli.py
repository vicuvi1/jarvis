"""Try the plugin system from a terminal (no voice, no LLM).

    .venv\\Scripts\\python -m core.plugins_cli

Lists the plugins, then: type a sentence to see which intent answers it, "/tool <name>" to
run a tool, "/enable <plugin>" or "/disable <plugin>", empty line to quit.
"""
import asyncio

from core.db import connect
from core.plugin_manager import PluginManager
from core.settings import Settings


def print_plugins(manager: PluginManager):
    for info in manager.plugins.values():
        print(f"\n{info.name}  [{info.status}]" + (f"  {info.error}" if info.error else ""))
        for intent in info.intents:
            print(f"  intent  e.g. {', '.join(intent.examples) or intent.patterns[0]}")
        for tool in info.tools:
            print(f"  tool    {info.name}__{tool.name}  ({tool.risk}) {tool.description}")


async def confirmed(prompt: str) -> bool:
    """Risky intents and tools ask first here too, like they do out loud in the app."""
    answer = await asyncio.to_thread(input, f"  {prompt} (yes/no) ")
    return answer.strip().lower() in ("y", "yes")


async def handle(manager: PluginManager, line: str):
    command, _, argument = line.partition(" ")
    if command == "/tool":
        found = manager.tools().get(argument)
        if found and found[1].risk == "confirm" and not await confirmed(f"Run {argument}?"):
            print("  (not run)")
            return
        result = await manager.run_tool(argument, {})
        print(f"  -> {result.content}" + ("  (error)" if result.is_error else ""))
    elif command in ("/enable", "/disable"):
        await manager.set_enabled(argument, command == "/enable")
        print_plugins(manager)
    else:
        found = manager.match(line)
        if not found:
            print("  (no intent matched: this would go to Claude)")
            return
        info, intent, match = found
        if intent.risk == "confirm":
            if intent.prepare and (clarification := intent.prepare(match)):
                print(f"  [{info.name}] {clarification}")
                return
            if intent.preview:
                print(intent.preview(match))
            groups = {key: value or "" for key, value in match.groups.items()}
            prompt = (intent.confirm_prompt or "Do that?").format(**groups)
            if not await confirmed(prompt):
                print("  (not run)")
                return
        print(f"  [{info.name}] {await manager.run_intent(info, intent, match)}")


async def main():
    manager = PluginManager(Settings(connect()), connect())
    await manager.load_all()
    print_plugins(manager)
    print("\nType a sentence, /tool <name>, /enable <plugin>, /disable <plugin>. Empty to quit.")
    while line := (await asyncio.to_thread(input, "> ")).strip():
        try:
            await handle(manager, line)
        except (KeyError, ValueError) as error:
            print(f"  error: {error}")
    await manager.teardown_all()


if __name__ == "__main__":
    asyncio.run(main())

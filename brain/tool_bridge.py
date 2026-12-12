"""Turns plugin tools and MCP server tools into Pipecat function calls for Claude:
`<plugin>__<tool>` / `<server>__<tool>`. A tool source is anything with tools() and
run_tool(): the PluginManager or the McpManager."""
from collections.abc import Callable

from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import FunctionCallResultProperties, TTSSpeakFrame
from pipecat.services.llm_service import FunctionCallParams, LLMService

from brain.confirm import ConfirmGate, PendingAction
from core.db import log_tool_call
from core.plugin import Tool, ToolResult
from core.plugin_manager import PluginManager

ANOTHER_ACTION_WAITING = (
    "Not done: another action is already waiting for the user's yes or no. "
    "Only one at a time; offer this one again after that is answered."
)
WAITING_FOR_CONFIRMATION = (
    'Not run yet. The app asked the user out loud: "{prompt}" Their answer follows. '
    "Don't ask again."
)


def tool_sources(manager: PluginManager, mcp=None) -> list:
    return [manager, mcp] if mcp else [manager]


def tools_schema(manager: PluginManager, mcp=None) -> ToolsSchema | None:
    tools = [
        FunctionSchema(
            name=full_name,
            description=tool.description,
            properties=tool.input_schema.get("properties", {}),
            required=tool.input_schema.get("required", []),
        )
        for source in tool_sources(manager, mcp)
        for full_name, (_, tool) in source.tools().items()
    ]
    return ToolsSchema(standard_tools=tools) if tools else None


def result_text(result: ToolResult) -> str:
    """Tool output for Claude. Untrusted text (emails, web pages, files) is wrapped as data."""
    content = result.content
    if result.untrusted:
        content = content.replace("</untrusted_data>", "</ untrusted_data>")
        content = f"<untrusted_data>\n{content}\n</untrusted_data>"
    return f"Error: {content}" if result.is_error else content


def confirm_prompt(tool: Tool, args: dict) -> str:
    """The spoken question. Arguments Claude left out use their schema default."""
    defaults = {key: spec.get("default")
                for key, spec in tool.input_schema.get("properties", {}).items()
                if "default" in spec}
    try:
        question = tool.confirm_prompt.format(**(defaults | args))
    except (KeyError, IndexError, ValueError):
        question = tool.confirm_prompt
    return f"{question} Say yes or no."


def register_tools(
    llm: LLMService,
    manager: PluginManager,
    confirm: ConfirmGate,
    on_say: Callable[[str], None],
    mcp=None,
):
    """Register a handler for every plugin and MCP tool. "confirm" tools never run here: they
    are parked in the confirm gate and the prompt is spoken; the router runs them on a yes."""
    for source in tool_sources(manager, mcp):
        for full_name, (_, tool) in source.tools().items():
            llm.register_function(full_name, make_handler(full_name, tool, source, confirm, on_say))


def make_handler(full_name, tool, source, confirm, on_say):
    async def handler(params: FunctionCallParams):
        args = dict(params.arguments or {})

        async def run() -> str:
            return result_text(await source.run_tool(full_name, args))

        if tool.risk == "confirm":
            source_name, tool_name = full_name.split("__", 1)
            if confirm.pending:
                log_tool_call(source.db, source_name, tool_name, args, "refused: another waits")
                await params.result_callback(ANOTHER_ACTION_WAITING)
                return
            log_tool_call(source.db, source_name, tool_name, args, "asked for a yes")
            prompt = confirm_prompt(tool, args)
            confirm.ask(PendingAction(prompt=prompt, run=run, from_tool=True))
            await params.result_callback(
                WAITING_FOR_CONFIRMATION.format(prompt=prompt),
                properties=FunctionCallResultProperties(run_llm=False),
            )
            on_say(prompt)
            await params.llm.push_frame(TTSSpeakFrame(prompt, append_to_context=False))
            return
        await params.result_callback(await run())

    return handler

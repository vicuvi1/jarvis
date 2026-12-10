"""Turns plugin tools into Pipecat function calls for Claude: `<plugin>__<tool>`."""
from collections.abc import Callable

from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import FunctionCallResultProperties, TTSSpeakFrame
from pipecat.services.llm_service import FunctionCallParams, LLMService

from brain.confirm import ConfirmGate, PendingAction
from core.plugin import Tool, ToolResult
from core.plugin_manager import PluginManager

WAITING_FOR_CONFIRMATION = (
    'Not run yet. The app asked the user out loud: "{prompt}" Their answer follows. '
    "Don't ask again."
)


def tools_schema(manager: PluginManager) -> ToolsSchema | None:
    tools = [
        FunctionSchema(
            name=full_name,
            description=tool.description,
            properties=tool.input_schema.get("properties", {}),
            required=tool.input_schema.get("required", []),
        )
        for full_name, (_, tool) in manager.tools().items()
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
    try:
        question = tool.confirm_prompt.format(**args)
    except (KeyError, IndexError, ValueError):
        question = tool.confirm_prompt
    return f"{question} Say yes or no."


def register_tools(
    llm: LLMService,
    manager: PluginManager,
    confirm: ConfirmGate,
    on_say: Callable[[str], None],
):
    """Register a handler for every plugin tool. "confirm" tools never run here: they are
    parked in the confirm gate and the prompt is spoken; the router runs them on a yes."""
    for full_name, (_, tool) in manager.tools().items():
        llm.register_function(full_name, make_handler(full_name, tool, manager, confirm, on_say))


def make_handler(full_name, tool, manager, confirm, on_say):
    async def handler(params: FunctionCallParams):
        args = dict(params.arguments or {})

        async def run() -> str:
            return result_text(await manager.run_tool(full_name, args))

        if tool.risk == "confirm":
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

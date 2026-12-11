"""MCP servers: tools from outside programs (like Windows-MCP) that Claude can use.

Each server's tools become plugin-style `Tool`s named `<server>__<tool>`, so they go through
the same bridge as plugin tools: the confirm gate, untrusted results and the tool-call log.
Only the tools listed for a server are used, and only those marked "safe" (read-only) run
without a spoken yes. A server that can't start, or fails 3 times in a row, is stopped and
shows its problem in Settings; the app keeps running.
"""
import asyncio
import shutil
from dataclasses import dataclass, field

from loguru import logger
from mcp import StdioServerParameters
from pipecat.services.mcp_service import MCPClient

from core.db import log_tool_call
from core.plugin import Risk, Tool, ToolResult

START_TIMEOUT_SECS = 120
CALL_TIMEOUT_SECS = 30
MAX_FAILURES = 3
FAILED_PREFIXES = ("Error calling MCP tool", "Sorry, could not call the MCP tool")


@dataclass
class McpTool:
    """One server tool Jarvis uses. Anything that isn't clearly read-only is "confirm"."""

    risk: Risk = "confirm"
    confirm_prompt: str | None = None
    fixed_args: dict = field(default_factory=dict)


@dataclass
class McpServer:
    """How to start an MCP server (a program spoken to over stdin/stdout) and its tools."""

    name: str
    title: str
    description: str
    command: str
    args: list[str]
    tools: dict[str, McpTool]
    missing_command: str


WINDOWS = McpServer(
    name="windows_mcp",
    title="Windows control (Windows-MCP)",
    description=(
        "Lets Claude look at what's on your screen, open, switch and resize windows, and "
        "click, type, scroll and press shortcuts in your apps. Everything except looking at "
        "the screen asks you for a spoken yes first. Uses Windows-MCP, started with uvx."
    ),
    command="uvx",
    args=["windows-mcp", "serve", "--transport", "stdio", "--no-control"],
    tools={
        "Snapshot": McpTool("safe", fixed_args={"use_vision": False, "save_path": None}),
        "Wait": McpTool("safe"),
        "App": McpTool(confirm_prompt="Open or switch to {name}?"),
        "Click": McpTool(confirm_prompt="Click on the screen?"),
        "Type": McpTool(confirm_prompt='Type "{text}"?'),
        "Scroll": McpTool(confirm_prompt="Scroll {direction}?"),
        "Shortcut": McpTool(confirm_prompt="Press {shortcut}?"),
    },
    missing_command=(
        "uvx was not found. Install uv (PowerShell: winget install astral-sh.uv), "
        "restart Jarvis and turn this on again."
    ),
)

SERVERS = {server.name: server for server in [WINDOWS]}


class JarvisMcpClient(MCPClient):
    """Pipecat's MCP client, with one method to call a tool and get its text back."""

    async def call(self, tool_name: str, args: dict) -> str:
        return await self._call_tool_text(tool_name, args)


def make_client(server: McpServer) -> JarvisMcpClient:
    args = [*server.args, "--tools", ",".join(server.tools)]
    return JarvisMcpClient(
        StdioServerParameters(command=server.command, args=args),
        tools_filter=list(server.tools),
        tools_arguments={name: tool.fixed_args for name, tool in server.tools.items()
                         if tool.fixed_args},
    )


@dataclass
class ServerState:
    """A server and how it's doing: loaded, disabled or failed (with the error)."""

    server: McpServer
    status: str = "disabled"
    error: str | None = None
    client: JarvisMcpClient | None = None
    tools: list[Tool] = field(default_factory=list)
    failures: int = 0


class McpManager:
    """Starts the MCP servers turned on in Settings and runs their tools. Never raises."""

    def __init__(self, app_settings, db, servers: dict = SERVERS, client_factory=make_client):
        self.app_settings = app_settings
        self.db = db
        self.client_factory = client_factory
        self.servers = {name: ServerState(server) for name, server in servers.items()}

    def is_enabled(self, name: str) -> bool:
        return self.app_settings.get(f"mcp.{name}.enabled", False)

    async def start_all(self):
        for name, state in self.servers.items():
            if self.is_enabled(name) and state.status != "loaded":
                await self._start(state)

    async def stop_all(self):
        for state in self.servers.values():
            await self._stop(state, "disabled")

    async def set_enabled(self, name: str, enabled: bool):
        self.app_settings.set(f"mcp.{name}.enabled", enabled)
        state = self.servers[name]
        if enabled and state.status != "loaded":
            await self._start(state)
        elif not enabled:
            await self._stop(state, "disabled")

    def tools(self) -> dict[str, tuple[ServerState, Tool]]:
        """All tools of running servers, by their full name "<server>__<tool>"."""
        return {
            f"{name}__{tool.name}": (state, tool)
            for name, state in self.servers.items()
            if state.status == "loaded"
            for tool in state.tools
        }

    async def run_tool(self, full_name: str, args: dict) -> ToolResult:
        """Run a tool by full name and log the call. The result is always untrusted data."""
        found = self.tools().get(full_name)
        if not found:
            return ToolResult(f"Unknown tool {full_name}", is_error=True)
        state, tool = found
        try:
            text = await asyncio.wait_for(state.client.call(tool.name, args), CALL_TIMEOUT_SECS)
            failed = str(text).startswith(FAILED_PREFIXES)
        except Exception as error:  # noqa: BLE001
            text, failed = f"The tool failed: {error!r}", True
        log_tool_call(self.db, state.server.name, tool.name, args, "error" if failed else "ok")
        if failed:
            await self._record_failure(state, text)
        else:
            state.failures = 0
        return ToolResult(str(text), is_error=failed, untrusted=True)

    async def _start(self, state: ServerState):
        server = state.server
        if not shutil.which(server.command):
            state.status, state.error = "failed", server.missing_command
            return
        state.client = self.client_factory(server)
        try:
            schema = await asyncio.wait_for(state.client.tools(), START_TIMEOUT_SECS)
            state.tools = [self._tool(server, function) for function in schema.standard_tools
                           if function.name in server.tools]
        except Exception as error:  # noqa: BLE001
            logger.exception(f"MCP server {server.name} failed to start")
            await self._stop(state, "failed", f"failed to start: {error!r}")
            return
        state.status, state.error, state.failures = "loaded", None, 0
        logger.info(f"MCP server {server.name} started with {len(state.tools)} tools")

    async def _stop(self, state: ServerState, status: str, error: str | None = None):
        if state.client:
            try:
                await state.client.close()
            except Exception:  # noqa: BLE001
                logger.exception(f"MCP server {state.server.name} failed to stop")
        state.client, state.tools = None, []
        state.status, state.error = status, error

    async def _record_failure(self, state: ServerState, problem: str):
        state.failures += 1
        logger.error(f"MCP server {state.server.name} failed ({state.failures} in a row)")
        if state.failures >= MAX_FAILURES:
            await self._stop(state, "failed", f"stopped after {MAX_FAILURES} failures: {problem}")

    def _tool(self, server: McpServer, function) -> Tool:
        spec = server.tools[function.name]
        return Tool(
            name=function.name,
            description=function.description or function.name,
            input_schema={"type": "object", "properties": function.properties,
                          "required": function.required},
            handler=None,
            risk=spec.risk,
            confirm_prompt=spec.confirm_prompt or f"Run {function.name}?",
        )

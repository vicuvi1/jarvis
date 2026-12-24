"""MCP servers: tools from outside programs (like Windows-MCP) that Claude can use.

Each server's tools become plugin-style `Tool`s named `<server>__<tool>`, so they go through
the same bridge as plugin tools: the confirm gate, untrusted results and the tool-call log.
Only the tools listed for a server are used, and only those marked "safe" (read-only) run
without a spoken yes. A tool can also refuse arguments in our own code (the browser never
types into a password field). A server that can't start, or fails 3 times in a row, is stopped and
shows its problem in Settings; the app keeps running.
"""
import asyncio
import re
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from loguru import logger

from brain.window_at import target_window
from core.db import log_tool_call
from core.plugin import Risk, Tool, ToolResult

START_TIMEOUT_SECS = 120
CALL_TIMEOUT_SECS = 30
MAX_FAILURES = 3
FAILED_PREFIXES = ("Error calling MCP tool", "Sorry, could not call the MCP tool")


@dataclass
class McpTool:
    """One server tool Jarvis uses. Anything that isn't clearly read-only is "confirm".
    description: replaces the server's own text for Claude. required: arguments Claude must
    always give, because the spoken question uses them. refuse(args): returns why these
    arguments must not run, or None; checked by our code right before the tool runs.
    target(args): names what the action will touch, for the yes card ({verified_target}); the
    bridge checks it again right before running and does nothing when it changed or is empty.
    preview(args): the long part (the text to type), shown on the card instead of spoken."""

    risk: Risk = "confirm"
    confirm_prompt: str | None = None
    fixed_args: dict = field(default_factory=dict)
    description: str | None = None
    required: list[str] = field(default_factory=list)
    refuse: Callable[[dict], str | None] | None = None
    target: Callable[[dict], Awaitable[str]] | None = None
    preview: Callable[[dict], str] | None = None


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
    max_result_chars: int | None = None


WINDOWS_TOOLS = {
    "Snapshot": McpTool("safe", fixed_args={"use_vision": False, "save_path": None}),
    "Wait": McpTool("safe"),
    "App": McpTool(confirm_prompt="Open or switch to {name}?"),
    "Click": McpTool(confirm_prompt="Click in {verified_target}?", target=target_window,
                     required=["loc"]),
    "Type": McpTool(
        confirm_prompt="Type this into {verified_target}?", target=target_window,
        required=["loc"], preview=lambda args: str(args.get("text", "")),
        description=(
            "Click at loc, then type text there. loc must be a point inside the text field, "
            "read from a Snapshot taken after the window opened; never guess (not the middle "
            "of the screen). The user's yes card names the window at loc. A new line in text "
            "presses Enter, which sends the message in chat apps.")),
    "Scroll": McpTool(confirm_prompt="Scroll {direction}?"),
    "Shortcut": McpTool(confirm_prompt="Press {shortcut}?"),
}

WINDOWS = McpServer(
    name="windows_mcp",
    title="Windows control (Windows-MCP)",
    description=(
        "Lets Claude look at what's on your screen, open, switch and resize windows, and "
        "click, type, scroll and press shortcuts in your apps. Everything except looking at "
        "the screen asks you for a spoken yes first. Uses Windows-MCP, started with uvx."
    ),
    command="uvx",
    args=["windows-mcp", "serve", "--transport", "stdio", "--no-control",
          "--tools", ",".join(WINDOWS_TOOLS)],
    tools=WINDOWS_TOOLS,
    missing_command=(
        "uvx was not found. Install uv (PowerShell: winget install astral-sh.uv), "
        "restart Jarvis and turn this on again."
    ),
)

SECRET_FIELD = re.compile(
    r"passwor[dt]|passcode|passphrase|\bpin\b|card|cvv|cvc|security code|iban|"
    r"account number|social security|\bssn\b|one.time|verification code|2fa|\botp\b",
    re.IGNORECASE,
)
CARD_NUMBER = re.compile(r"(\d[ -]?){13,19}")
BROWSER_KEYS = {"Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown",
                "ArrowLeft", "ArrowRight", "PageUp", "PageDown", "Home", "End"}
ACTION_RESULT = (" The result is the page as it is afterwards: tell the user what it shows, "
                 "and never say it worked unless the result shows it.")


def refuse_address(args: dict) -> str | None:
    """Jarvis's browser opens https pages only: no files, no http, no address with a login."""
    parts = urlsplit(str(args.get("url", "")).strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return "Not opened: only https addresses of websites can be opened."
    return None


def refuse_saving(args: dict) -> str | None:
    if args.get("filename"):
        return "Not done: the page can be read, not saved to a file."
    return None


def refuse_secret_field(args: dict) -> str | None:
    """No typing into password, card or code fields, and nothing that looks like a card
    number, whatever Claude was told."""
    looks_like_card = CARD_NUMBER.fullmatch(str(args.get("text", "")).strip())
    if looks_like_card or SECRET_FIELD.search(str(args.get("element", ""))):
        return ("Not typed: Jarvis never types passwords, card numbers or codes. "
                "Ask the user to type it in the browser window themselves.")
    return None


def refuse_other_keys(args: dict) -> str | None:
    """Only keys that move or send. Letters and digits would be typing without read-back."""
    if args.get("key") not in BROWSER_KEYS:
        return f"Not pressed: only these keys are allowed: {', '.join(sorted(BROWSER_KEYS))}."
    return None


BROWSER = McpServer(
    name="browser",
    title="Browser control (Playwright MCP)",
    description=(
        "Gives Jarvis its own Edge window, separate from your browser and without your "
        "logins, where Claude can open a page, read it, click, and fill in fields. Reading "
        "is free; opening, clicking, typing and pressing Enter each ask you for a spoken yes "
        "first. It never types passwords or card numbers. Uses Microsoft's Playwright MCP, "
        "started with npx (Node.js)."
    ),
    command="npx",
    args=["-y", "@playwright/mcp@0.0.87", "--browser", "msedge", "--isolated"],
    tools={
        "browser_snapshot": McpTool(
            "safe", refuse=refuse_saving,
            description="Read the page open in Jarvis's own browser window: its text and the "
                        "target of every link, button and field. It cannot see the user's "
                        "own browser.",
        ),
        "browser_navigate": McpTool(
            confirm_prompt="Open {url} in Jarvis's browser?", refuse=refuse_address,
            description="Open an https page in Jarvis's own browser window (separate from the "
                        "user's browser, not signed in anywhere), to read it or act on it "
                        "with the other browser tools. To only show the user a page, use "
                        "system__open_website instead." + ACTION_RESULT,
        ),
        "browser_click": McpTool(
            confirm_prompt="Click {element} on the web page?", required=["element"],
            description="Click a link or button on the page in Jarvis's browser. target: "
                        "from the latest browser_snapshot. element: a few words naming it; "
                        "the user hears them before saying yes." + ACTION_RESULT,
        ),
        "browser_type": McpTool(
            confirm_prompt='Type "{text}" into {element}?', required=["element"],
            fixed_args={"submit": False}, refuse=refuse_secret_field,
            description="Type text into one field on the page in Jarvis's browser. Never "
                        "passwords, card numbers or codes: the user types those themselves. "
                        "element: a few words naming the field; the user hears them and the "
                        "text. It does not send the form." + ACTION_RESULT,
        ),
        "browser_press_key": McpTool(
            confirm_prompt="Press {key} on the web page?", refuse=refuse_other_keys,
            description="Press Enter, Tab, Escape, Backspace, Delete, an arrow key, PageUp, "
                        "PageDown, Home or End in Jarvis's browser. Enter sends the form: "
                        "tell the user first what will be sent." + ACTION_RESULT,
        ),
    },
    missing_command=(
        "npx was not found. Install Node.js 20 or newer (PowerShell: winget install "
        "OpenJS.NodeJS.LTS), restart Jarvis and turn this on again."
    ),
    max_result_chars=12000,
)

SERVERS = {server.name: server for server in [WINDOWS, BROWSER]}
RESULT_CUT = "\n[The rest was cut: the page is longer than Jarvis reads at once.]"


def make_client(server: McpServer):
    """Imported only here: loading the MCP package takes about half a second at start."""
    from mcp import StdioServerParameters
    from pipecat.services.mcp_service import MCPClient

    class JarvisMcpClient(MCPClient):
        """Pipecat's MCP client, with one method to call a tool and get its text back."""

        async def call(self, tool_name: str, args: dict) -> str:
            return await self._call_tool_text(tool_name, args)

    return JarvisMcpClient(
        StdioServerParameters(command=server.command, args=server.args),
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
    client: object | None = None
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
        server = state.server
        spec = server.tools[tool.name]
        refusal = spec.refuse(args) if spec.refuse else None
        if refusal:
            log_tool_call(self.db, server.name, tool.name, args, "refused")
            return ToolResult(refusal, is_error=True)
        try:
            text = await asyncio.wait_for(state.client.call(tool.name, args), CALL_TIMEOUT_SECS)
            failed = str(text).startswith(FAILED_PREFIXES)
        except Exception as error:  # noqa: BLE001
            text, failed = f"The tool failed: {error!r}", True
        log_tool_call(self.db, server.name, tool.name, args, "error" if failed else "ok")
        if failed:
            await self._record_failure(state, text)
        else:
            state.failures = 0
        text = str(text)
        if server.max_result_chars and len(text) > server.max_result_chars:
            text = text[:server.max_result_chars] + RESULT_CUT
        return ToolResult(text, is_error=failed, untrusted=True)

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
            description=spec.description or function.description or function.name,
            input_schema={"type": "object", "properties": function.properties,
                          "required": function.required + [
                              name for name in spec.required
                              if name not in function.required]},
            handler=None,
            risk=spec.risk,
            confirm_prompt=spec.confirm_prompt or f"Run {function.name}?",
            target=spec.target,
            preview=spec.preview,
        )

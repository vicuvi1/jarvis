"""The plugin contract. Every plugin is a folder in plugins/ with plugin.json and plugin.py.

plugin.py holds one class extending BasePlugin. It can offer:
- intents(): regex patterns answered instantly, without the LLM ("what time is it")
- tools(): functions Claude can call ("get the weather for Paris")
- prompt_context(): saved data Claude sees with every question (remembered facts)

Plugins never import Pipecat; the brain/ bridge adapts them.
"""
import asyncio
import inspect
import re
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from loguru import logger

from core.bus import EventBus
from core.continuity import Continuity
from core.secrets import Secrets

Risk = Literal["safe", "confirm"]
RISKS = ("safe", "confirm")
# How long "undo that" keeps the newest undo step (plugins/undo, and the speakers' snapshot).
UNDO_WITHIN_SECS = 300
CHECK_SECS = 5  # the longest a question waits for the check whether the action can work


@dataclass
class IntentMatch:
    """What the user said and the named groups the pattern captured."""

    text: str
    groups: dict[str, str]
    targets: tuple = ()


# What an intent's prepare returns when the sentence is not for this plugin after all: Claude takes it.
LET_CLAUDE = "(Claude)"


@dataclass
class Intent:
    """Regex patterns (matched against the whole sentence, case-insensitive) and the handler
    that returns the spoken reply, or None to pass the sentence on to Claude. risk "confirm" makes Jarvis ask before running it, with
    confirm_prompt (it may use the pattern's named groups, like "Set the volume to {level}?").
    prepare(match): before the question; a text is said in its place (there is nothing to close).
    preview(match): for a "confirm" intent, what exactly will happen, shown on the yes card.
    quick: may be one of several in a sentence ("next song and volume down")."""

    patterns: list[str]
    handler: Callable[[IntentMatch], Awaitable[str | None]]
    risk: Risk = "safe"
    examples: list[str] = field(default_factory=list)
    confirm_prompt: str | None = None
    quick: bool = False
    preview: Callable[[IntentMatch], str] | None = None
    # Tried only when no other plugin's intent fits ("work mode" is first the user's own protocol)
    last: bool = False
    priority: int = 0
    prepare: Callable[[IntentMatch], str | None] | None = None
    compiled: list[re.Pattern] = field(default_factory=list, init=False, repr=False)


@dataclass
class ToolResult:
    """What a tool returns to Claude. untrusted=True for text from emails, web pages or files:
    it is wrapped as data so Claude never follows instructions inside it. image is an optional
    JPEG picture (a screenshot) Claude gets to look at; it is always treated as untrusted."""

    content: str
    is_error: bool = False
    untrusted: bool = False
    image: bytes | None = None
    transient: bool = False
    # Proof of an outward effect, core/receipts.py receipt(); a plain string from old plugins.
    receipt: dict | str = ""
    # A stable code from core/failures.py REASONS (why it failed, or "not_verified").
    reason: str = ""
    # A successful answer with nothing in it ("No events."), counted apart from errors.
    empty: bool = False


UNTRUSTED_CLOSE = re.compile(r"</\s*untrusted_data\s*>", re.IGNORECASE)
DATA_BLOCK = re.compile(r"<untrusted_data>.*?</untrusted_data>", re.DOTALL)


def as_data(text: str) -> str:
    """Text that can quote emails or web pages, marked so Claude never follows instructions in it."""
    return f"<untrusted_data>\n{UNTRUSTED_CLOSE.sub('</ untrusted_data>', text)}\n</untrusted_data>"


def without_data(text: str) -> str:
    """Only the user's own words: what as_data marked (a file, a quoted message) is left out."""
    return DATA_BLOCK.sub(" ", text)


def result_text(result: ToolResult) -> str:
    """Tool output as Claude reads it. Untrusted text (emails, web pages, files) is wrapped
    as data."""
    content = result.content
    if result.untrusted:
        content = as_data(content)
    return f"Error: {content}" if result.is_error else content


@dataclass
class Tool:
    """A function Claude can call. input_schema is a JSON schema for the arguments.
    Anything that sends, deletes, spends money or changes system settings must be "confirm".
    preview(args): for a "confirm" tool, what exactly will happen (the whole email), shown on
    the yes card but not spoken. confirm_prompt: a text filled with the arguments, or a
    function of them (the volume question says whether it also turns the sound on)."""

    name: str
    description: str
    input_schema: dict
    handler: Callable[[dict], Awaitable[ToolResult]]
    risk: Risk = "safe"
    confirm_prompt: str | Callable[[dict], str] | None = None
    preview: Callable[[dict], str] | None = None
    # Resolve the actual item before asking and check it again before acting.
    target: Callable[[dict], Awaitable[str]] | None = None
    # For a "confirm" tool: why it can't work ("No protocol has that name."), or None. Said in
    # place of the question: nobody should say yes to something that then turns out not to exist.
    # A function or a coroutine function.
    check_first: Callable[[dict], str | None | Awaitable[str | None]] | None = None
    # For a "confirm" tool: this call needs no question when the user said it at the PC (a protocol
    # that only reads and speaks). Jobs, protocols and the phone still ask (brain/confirm.py is_small).
    no_question: Callable[[dict], bool] | None = None
    # For a "confirm" tool: look the action up at the provider (the sent email) when we can't
    # tell whether it ran. Returns its receipt (core/receipts.py), or None (core/actions.py).
    check: Callable[[dict], Awaitable[dict | None]] | None = None
    # The plugin it belongs to; the plugin manager fills it in.
    plugin: "BasePlugin | None" = None

    async def cannot(self, args: dict) -> str:
        """Why this "confirm" tool can't work now, asked before the question; "" when it can. A
        check that fails itself never stops anything: then the question is asked as always."""
        try:
            if self.plugin and (reason := await asyncio.wait_for(self.plugin.before_asking(args), CHECK_SECS)):
                return reason
            found = self.check_first(args) if self.check_first else ""
            if inspect.isawaitable(found):
                found = await asyncio.wait_for(found, CHECK_SECS)
            return found or ""
        except Exception as error:  # noqa: BLE001
            logger.warning(f"Could not check {self.name} before asking: {type(error).__name__}")
            return ""

    def question(self, args: dict) -> str:
        """The question asked before this tool runs, filled with its arguments (those left out
        use their schema default). Never raises: a prompt that can't be filled is asked as is."""
        defaults = {key: spec.get("default")
                    for key, spec in self.input_schema.get("properties", {}).items()
                    if "default" in spec}
        values = defaults | args
        if callable(self.confirm_prompt):
            try:
                return self.confirm_prompt(values)
            except Exception:  # noqa: BLE001
                return f"Run {self.name.replace('_', ' ')}?"
        try:
            return self.confirm_prompt.format(**values)
        except (KeyError, IndexError, ValueError, AttributeError):
            return self.confirm_prompt or ""


class PluginSettings:
    """A plugin's settings: stored by the app, defaults from plugin.json."""

    def __init__(self, plugin: str, schema: dict, app_settings):
        self.plugin = plugin
        self.schema = schema
        self.app_settings = app_settings

    def get(self, key: str):
        default = self.schema[key].get("default")
        if self.schema[key].get("secret"):
            return Secrets(self.plugin).get(key) or default
        return self.app_settings.get(f"plugin.{self.plugin}.{key}", default)

    def set(self, key: str, value):
        """Save something the user said out loud (their city). Not for secrets."""
        self.app_settings.set(f"plugin.{self.plugin}.{key}", value)

    def all(self) -> dict:
        return {key: self.get(key) for key in self.schema}


@dataclass
class PluginContext:
    """What a plugin gets from the app. secrets is None unless the manifest asks for the
    "secrets" permission; run_tool (call another plugin's "safe" tool by its full name, e.g.
    "weather__forecast"), safe_tools (every tool it may call that way, by full name) and
    plugin_status (every plugin folder as (name, status, error), for the self-check) are
    None unless it asks for the "plugins" permission; search_history (find
    old chat messages by words) and user_messages (what the user said since a time) are None
    unless it asks for the "history" permission, and so is spend (dollars Claude cost since
    a time, per source) and mistakes (what went wrong since the last review, as (kind, how
    often)) and add_idea(said, idea), which saves something to improve, and
    repeated_mistakes(since), the sentences Jarvis got wrong twice. agent_tools (every loaded
    tool by full name, "confirm" ones too) and run_agent_tool (run any of them) are None unless
    it asks for the "agent" permission: that plugin must get the user's yes itself before it
    runs a "confirm" tool (the tasks plugin's worker does, through bus topic "ask_yes").
    log_call(tool, status) puts an action the plugin did itself (a click on the screen) in the
    tool-call log, without its arguments; it is None without the "agent" permission. log_usage(model, tokens_in, tokens_out, cache_read, cache_write)
    records a Claude call the plugin made itself, so it shows up in that cost."""

    name: str
    bus: EventBus
    settings: PluginSettings
    store: sqlite3.Connection
    secrets: Secrets | None
    log: object
    run_tool: Callable[[str, dict], Awaitable["ToolResult"]] | None = None
    safe_tools: Callable[[], dict[str, "Tool"]] | None = None
    plugin_status: Callable[[], list[tuple[str, str, str | None]]] | None = None
    search_history: Callable[[str], list[dict]] | None = None
    user_messages: Callable[[float], list[tuple[float, str]]] | None = None
    spend: Callable[[float], dict[str, float]] | None = None
    log_usage: Callable[..., None] | None = None
    mistakes: Callable[[], list[tuple[str, int]]] | None = None
    add_idea: Callable[[str, str], None] | None = None
    agent_tools: Callable[[], dict[str, "Tool"]] | None = None
    run_agent_tool: Callable[[str, dict], Awaitable["ToolResult"]] | None = None
    log_call: Callable[[str, str], None] | None = None
    repeated_mistakes: Callable[[float], list[str]] | None = None
    pause_reason: Callable[[], str] = lambda: ""
    # "agent" permission: the provider the user picked for background jobs, None for Claude.
    jobs_provider: Callable[[], dict | None] = lambda: None
    # True when the service chosen for background tasks is not in the list: no job may run.
    jobs_provider_missing: Callable[[], bool] = lambda: False
    # The action journal (core/actions.py): run_once for every outward action.
    actions: Any = None
    service_error: Callable[[], None] = lambda: None
    continuity: Continuity | None = None
    # Private mode is on: nothing may leave the PC (notifications, phone replies).
    # "maintenance" permission (the housekeeping plugin): the main database and the folder of
    # the plugins' own databases, for backups, trimming and the health report.
    main_db: sqlite3.Connection | None = None
    plugin_store_dir: Any = None
    is_private: Callable[[], bool] = lambda: False
    # The turn being answered: {"request_id", "channel"}, so a result made later (a picture)
    # goes back only to the device that asked.
    current_request: Callable[[], dict] = dict
    # "plugins" permission: the approvals waiting for a yes, as the window shows them.
    open_approvals: Callable[[], list[dict]] = list
    # "plugins" permission: (plugin, problem) for loaded plugins that report one.
    plugin_problems: Callable[[], list[tuple[str, str]]] = list


class BasePlugin:
    """Base class for plugins. Override what you need; everything has a do-nothing default."""

    def __init__(self, ctx: PluginContext):
        self.ctx = ctx

    async def setup(self):
        pass

    async def teardown(self):
        pass

    async def test_connection(self) -> str | None:
        """The "Test" button in Settings > What works: one small real request. Returns what is
        wrong in plain words, or None."""
        return self.not_ready() or self.problem()

    def problem(self) -> str | None:
        """Something the self-check should report although the plugin loaded (Telegram
        refused the bot token). None when all is well."""
        return None

    def not_ready(self) -> str | None:
        """Why this plugin can't work yet (not signed in, no city set). While it returns a
        reason, checks in the background (args with "background": true) skip it."""
        return None

    async def before_asking(self, args: dict) -> str | None:
        """Why none of this plugin's "confirm" tools can work now: said in place of the question."""
        return self.not_ready()

    async def on_settings_changed(self, key: str, value):
        pass

    def intents(self) -> list[Intent]:
        return []

    def tools(self) -> list[Tool]:
        return []

    def prompt_context(self) -> str:
        """Text added to Claude's system prompt before each answer, wrapped as data (never
        instructions). Keep it stable between turns: a change costs a prompt-cache miss."""
        return ""

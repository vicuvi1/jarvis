"""Finds, loads and runs plugins. A broken plugin never crashes the app: it gets disabled."""
import asyncio
import importlib.util
import re
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

import aiohttp
import anthropic
import google.auth.exceptions
import httplib2
import httpx
from loguru import logger

from core import providers
from core.actions import Actions
from core.approvals import Approvals, approved_request
from core.bus import EventBus
from core.continuity import Continuity
from core.db import log_tool_call, open_shared, search_history, user_messages
from core.failures import log_status
from core.llm import LLMUnavailable
from core.manifest import ManifestError, load_manifest, value_problems
from core.mistakes import add_idea, counts, repeated
from core.paths import DATA_DIR, PLUGINS_DIR
from core.plugin import (
    RISKS,
    BasePlugin,
    Intent,
    IntentMatch,
    PluginContext,
    PluginSettings,
    Tool,
    ToolResult,
)
from core.secrets import Secrets
from core.usage import LIMIT_REACHED, budget_reached, log_usage, spend_since

MAX_FAILURES = 3
TOOL_NAME = re.compile(r"^[a-zA-Z0-9_]+$")
MAX_QUALIFIED_NAME = 64
FAILED_REPLY = "Sorry, that didn't work."
OFFLINE_REPLY = "I can't reach that service right now. Try again in a moment."
TOOL_TIMEOUT_SECS = 25
OUTWARD_UNKNOWN = "I couldn't tell whether it went through. Nothing was repeated."
# Network trouble or a service that is down: not the plugin's fault, so it doesn't count
# towards disabling the plugin.
TEMPORARY_ERRORS = (OSError, TimeoutError, aiohttp.ClientError, httpx.TransportError,
                    httplib2.HttpLib2Error, google.auth.exceptions.TransportError, anthropic.APIConnectionError,
                    anthropic.InternalServerError, anthropic.RateLimitError, LLMUnavailable)


@dataclass
class PluginInfo:
    """One plugin folder and its state: loaded, disabled, failed (setup or handlers crashed)
    or invalid (bad plugin.json)."""

    name: str
    manifest: dict | None = None
    status: str = "disabled"
    error: str | None = None
    plugin: BasePlugin | None = None
    store: sqlite3.Connection | None = None
    intents: list[Intent] = field(default_factory=list)
    tools: list[Tool] = field(default_factory=list)
    failures: int = 0


class PluginManager:
    """Discovers plugins/, loads the enabled ones and runs their intents and tools safely."""

    def __init__(
        self,
        app_settings,
        db: sqlite3.Connection,
        bus: EventBus | None = None,
        plugins_dir: Path = PLUGINS_DIR,
        data_dir: Path = DATA_DIR / "plugins",
    ):
        self.app_settings = app_settings
        self.private = False
        # The turn being answered: {"request_id", "channel"} (set by the voice engine).
        self.current_request: dict = {}
        self.conversation_id = lambda: None
        self.db = db
        self.bus = bus or EventBus()
        self.approvals = Approvals(db, self.bus)
        self.actions = Actions(db, self.bus) if db is not None else None
        self.plugins_dir = plugins_dir
        self.data_dir = data_dir
        self.plugins: dict[str, PluginInfo] = {}

    def discover(self):
        """Read every plugin folder's manifest. Invalid ones are kept with status "invalid"."""
        self.plugins = {}
        for folder in sorted(self.plugins_dir.iterdir()):
            if not folder.is_dir() or folder.name.startswith(("_", ".")):
                continue
            info = PluginInfo(name=folder.name)
            try:
                info.manifest = load_manifest(folder)
            except ManifestError as error:
                info.status, info.error = "invalid", str(error)
                logger.warning(f"Plugin {folder.name}: {error}")
            self.plugins[folder.name] = info

    async def load_all(self):
        self.discover()
        for info in self.plugins.values():
            if info.manifest and self.is_enabled(info.name):
                await self._load(info)

    async def teardown_all(self):
        for info in self.plugins.values():
            if info.status == "loaded":
                await self._unload(info, "disabled")

    def service_error(self, name: str):
        if not self.private:
            self.db.execute("INSERT INTO service_errors VALUES (?, ?)", (time.time(), name))

    def pause_reason(self) -> str:
        if self.private:
            return "Background analysis is paused in private mode."
        if budget_reached(self.db, self.app_settings):
            return LIMIT_REACHED
        return ""

    def is_enabled(self, name: str) -> bool:
        default = self.plugins[name].manifest["enabled"]
        return self.app_settings.get(f"plugin.{name}.enabled", default)

    async def set_enabled(self, name: str, enabled: bool):
        info = self.plugins[name]
        if not info.manifest:
            raise ValueError(f"Plugin {name} has an invalid plugin.json: {info.error}")
        self.app_settings.set(f"plugin.{name}.enabled", enabled)
        if enabled and info.status != "loaded":
            await self._load(info)
        elif not enabled and info.status == "loaded":
            await self._unload(info, "disabled")

    async def update_setting(self, name: str, key: str, value):
        """Validate and save a plugin setting, then tell the plugin."""
        info = self.plugins[name]
        schema = info.manifest["settings"]
        if key not in schema:
            raise ValueError(f"Plugin {name} has no setting {key!r}")
        problems = value_problems(schema[key], value)
        if problems:
            raise ValueError(f"{name}.{key} {problems[0]}")
        if schema[key].get("secret"):
            Secrets(name).set(key, value) if value else Secrets(name).delete(key)
        else:
            self.app_settings.set(f"plugin.{name}.{key}", value)
        if info.status == "loaded":
            try:
                await info.plugin.on_settings_changed(key, value)
            except Exception as error:  # noqa: BLE001
                await self._record_failure(info, error)

    def match(self, text: str) -> tuple[PluginInfo, Intent, IntentMatch] | None:
        """Find the first loaded intent whose pattern matches the whole sentence."""
        cleaned = text.strip().rstrip(".!?,").strip()
        intents = [(info, intent) for info in self.plugins.values() if info.status == "loaded"
                   for intent in info.intents]
        for info, intent in sorted(intents, key=lambda each: (each[1].last, -each[1].priority, each[0].name)):
            for pattern in intent.compiled:
                found = pattern.fullmatch(cleaned)
                if found:
                    groups = {k: v for k, v in found.groupdict().items() if v is not None}
                    return info, intent, IntentMatch(text=text, groups=groups)
        return None

    def command_words(self) -> set[str]:
        """The words in the examples of all instant commands ("update", "yourself", "timer")."""
        return {word for info in self.plugins.values() if info.status == "loaded" for intent in info.intents
                for example in intent.examples for word in re.findall(r"[^\W\d_]+", example.lower())}

    async def run_intent(self, info: PluginInfo, intent: Intent, match: IntentMatch) -> str | None:
        try:
            # An approved action is not cut off: stopping it in the middle can't be told from "not done".
            reply = await asyncio.wait_for(intent.handler(match),
                                           None if intent.risk == "confirm" else TOOL_TIMEOUT_SECS)
        except TEMPORARY_ERRORS as error:
            logger.warning(f"Plugin {info.name}: temporary error: {error!r}")
            return OUTWARD_UNKNOWN if intent.risk == "confirm" else OFFLINE_REPLY
        except Exception as error:  # noqa: BLE001
            await self._record_failure(info, error)
            return FAILED_REPLY
        info.failures = 0
        return reply

    def tools(self) -> dict[str, tuple[PluginInfo, Tool]]:
        """All tools of loaded plugins, by their full name "<plugin>__<tool>"."""
        return {
            f"{info.name}__{tool.name}": (info, tool)
            for info in self.plugins.values()
            if info.status == "loaded"
            for tool in info.tools
        }

    async def run_tool(self, full_name: str, args: dict) -> ToolResult:
        """Run a tool by full name and log the call. Never raises."""
        found = self.tools().get(full_name)
        if not found:
            return ToolResult(f"Unknown tool {full_name}", is_error=True)
        info, tool = found
        try:
            if tool.risk == "confirm":
                result = await tool.handler(args)
            else:
                result = await asyncio.wait_for(tool.handler(args), TOOL_TIMEOUT_SECS)
        except TEMPORARY_ERRORS as error:
            logger.warning(f"Tool {full_name}: temporary error: {type(error).__name__}")
            result = ToolResult(OUTWARD_UNKNOWN if tool.risk == "confirm" else
                                "The service didn't answer (network problem or it is down). "
                                "Try again in a moment.", is_error=True, transient=True)
        except Exception as error:  # noqa: BLE001
            await self._record_failure(info, error)
            result = ToolResult(f"The tool failed: {error}", is_error=True)
        else:
            info.failures = 0
        log_tool_call(self.db, info.name, tool.name, args, log_status(result), result.reason)
        return result

    async def run_safe_tool(self, full_name: str, args: dict) -> ToolResult:
        """For plugins calling other plugins: only "safe" tools, since no one is asked to confirm."""
        found = self.tools().get(full_name)
        if found and found[1].risk != "safe":
            return ToolResult(f"{full_name} needs the user's confirmation", is_error=True)
        reason = found[0].plugin.not_ready() if found and args.get("background") else None
        if reason:
            return ToolResult(reason, is_error=True,
                              reason="sign_in_needed" if found[0].plugin.problem() else "not_set_up")
        result = await self.run_tool(full_name, args)
        if result.is_error and args.get("background") and found:
            self.service_error(found[0].name)
        return result

    def safe_tools(self) -> dict[str, Tool]:
        """The loaded tools a plugin may call through run_safe_tool, by full name."""
        return {name: tool for name, (_, tool) in self.tools().items() if tool.risk == "safe"}

    def all_tools(self) -> dict[str, Tool]:
        """Every loaded tool by full name, "confirm" ones too (for the "agent" permission)."""
        return {name: tool for name, (_, tool) in self.tools().items()}

    def plugin_status(self) -> list[tuple[str, str, str | None]]:
        """Every plugin folder as (name, status, error): "loaded", "disabled", "failed" or
        "invalid", with the reason for the last two."""
        return [(info.name, info.status, info.error) for info in self.plugins.values()]

    def problems(self) -> list[tuple[str, str]]:
        """(name, problem) for each loaded plugin whose problem() says something."""
        found = []
        for info in self.plugins.values():
            if info.status == "loaded" and (text := info.plugin.problem()):
                found.append((info.name, text))
        return found

    async def prompt_context(self) -> dict[str, str]:
        """Each loaded plugin's prompt_context() text, by plugin name (empty ones left out)."""
        if self.private:
            return {}
        texts = {}
        for info in list(self.plugins.values()):
            if info.status != "loaded":
                continue
            try:
                text = info.plugin.prompt_context()
            except Exception as error:  # noqa: BLE001
                await self._record_failure(info, error)
                continue
            if text:
                texts[info.name] = text
        return texts

    async def _load(self, info: PluginInfo):
        try:
            info.plugin = self._create_plugin(info)
            await info.plugin.setup()
            info.intents = self._checked_intents(info.plugin.intents())
            info.tools = self._checked_tools(info.name, info.plugin.tools())
            for tool in info.tools:
                tool.plugin = info.plugin
        except Exception as error:  # noqa: BLE001
            logger.exception(f"Plugin {info.name} failed to load")
            await self._unload(info, "failed", f"failed to load: {error}")
            return
        info.status, info.error, info.failures = "loaded", None, 0
        logger.info(f"Plugin {info.name} loaded")

    async def _unload(self, info: PluginInfo, status: str, error: str | None = None):
        if info.plugin:
            try:
                await info.plugin.teardown()
            except Exception:  # noqa: BLE001
                logger.exception(f"Plugin {info.name} failed in teardown")
        if info.store:
            info.store.close()
        info.plugin, info.store, info.intents, info.tools = None, None, [], []
        info.status, info.error = status, error

    async def _record_failure(self, info: PluginInfo, error: Exception):
        info.failures += 1
        logger.error(f"Plugin {info.name} failed ({info.failures} in a row): {type(error).__name__}")
        if info.failures >= MAX_FAILURES and info.status == "loaded":
            await self._unload(info, "failed", f"disabled after {MAX_FAILURES} failures: {error}")

    def _create_plugin(self, info: PluginInfo) -> BasePlugin:
        manifest = info.manifest
        module_name = f"jarvis_plugin_{info.name}"
        spec = importlib.util.spec_from_file_location(
            module_name, self.plugins_dir / info.name / "plugin.py"
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        plugin_class = getattr(module, manifest["class"], None)
        if not (isinstance(plugin_class, type) and issubclass(plugin_class, BasePlugin)):
            raise TypeError(f'class {manifest["class"]} in plugin.py must extend BasePlugin')
        self.data_dir.mkdir(parents=True, exist_ok=True)
        info.store = open_shared(self.data_dir / f"{info.name}.db")
        context = PluginContext(
            name=info.name,
            bus=self.bus,
            settings=PluginSettings(info.name, manifest["settings"], self.app_settings),
            store=info.store,
            secrets=Secrets(info.name) if "secrets" in manifest["permissions"] else None,
            log=logger.bind(plugin=info.name),
            run_tool=self.run_safe_tool if "plugins" in manifest["permissions"] else None,
            safe_tools=self.safe_tools if "plugins" in manifest["permissions"] else None,
            plugin_status=self.plugin_status if "plugins" in manifest["permissions"] else None,
            search_history=(partial(search_history, self.db)
                            if "history" in manifest["permissions"] else None),
            user_messages=(partial(user_messages, self.db)
                           if "history" in manifest["permissions"] else None),
            spend=partial(spend_since, self.db) if "history" in manifest["permissions"] else None,
            log_usage=partial(log_usage, self.db, info.name),
            pause_reason=self.pause_reason,
            is_private=lambda: self.private,
            current_request=lambda: dict(approved_request.get() or self.current_request),
            open_approvals=(self.approvals.open_list if "plugins" in manifest["permissions"]
                            else list),
            plugin_problems=self.problems if "plugins" in manifest["permissions"] else list,
            actions=self.actions,
            service_error=partial(self.service_error, info.name),
            mistakes=partial(counts, self.db) if "history" in manifest["permissions"] else None,
            repeated_mistakes=(partial(repeated, self.db)
                               if "history" in manifest["permissions"] else None),
            add_idea=partial(add_idea, self.db) if "history" in manifest["permissions"] else None,
            agent_tools=self.all_tools if "agent" in manifest["permissions"] else None,
            continuity=Continuity(self) if "agent" in manifest["permissions"] else None,
            run_agent_tool=self.run_tool if "agent" in manifest["permissions"] else None,
            jobs_provider=(partial(providers.chosen, self.app_settings, "jobs_brain")
                           if "agent" in manifest["permissions"] else lambda: None),
            jobs_provider_missing=partial(providers.missing, self.app_settings, "jobs_brain"),
            log_call=(lambda tool, status, name=info.name: log_tool_call(self.db, name, tool, {}, status))
            if "agent" in manifest["permissions"] else None,
            main_db=self.db if "maintenance" in manifest["permissions"] else None,
            plugin_store_dir=self.data_dir if "maintenance" in manifest["permissions"] else None,
        )
        return plugin_class(context)

    def _checked_intents(self, intents: list[Intent]) -> list[Intent]:
        for intent in intents:
            if intent.risk not in RISKS:
                raise ValueError(f"intent risk must be one of {RISKS}")
            intent.compiled = [re.compile(p, re.IGNORECASE) for p in intent.patterns]
        return intents

    def _checked_tools(self, plugin_name: str, tools: list[Tool]) -> list[Tool]:
        names = set()
        for tool in tools:
            full_name = f"{plugin_name}__{tool.name}"
            if not TOOL_NAME.match(tool.name) or len(full_name) > MAX_QUALIFIED_NAME:
                raise ValueError(f"bad tool name {tool.name!r} (letters, digits, _; max 64 total)")
            if tool.name in names:
                raise ValueError(f"tool name {tool.name!r} is used twice")
            if tool.risk not in RISKS:
                raise ValueError(f"tool {tool.name}: risk must be one of {RISKS}")
            if tool.risk == "confirm" and not tool.confirm_prompt:
                raise ValueError(f"tool {tool.name}: confirm tools need a confirm_prompt")
            if tool.input_schema.get("type") != "object":
                raise ValueError(f'tool {tool.name}: input_schema must have "type": "object"')
            names.add(tool.name)
        return tools

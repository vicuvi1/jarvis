import json
import textwrap

import pytest

from core.bus import EventBus
from core.db import connect
from core.manifest import ManifestError, load_manifest
from core.paths import PLUGINS_DIR
from core.plugin_manager import FAILED_REPLY, MAX_FAILURES, PluginManager
from core.settings import Settings

GOOD_PLUGIN = """
from core.plugin import BasePlugin, Intent, Tool, ToolResult

class Hello(BasePlugin):
    async def setup(self):
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS seen (name TEXT)")

    def intents(self):
        return [Intent(patterns=[r"say hello(?: to (?P<name>\\w+))?"], handler=self.hello)]

    def tools(self):
        return [Tool(name="greet", description="Greet", input_schema={"type": "object"},
                     handler=self.greet)]

    async def hello(self, match):
        return f"Hello {match.groups.get('name', 'there')}, {self.ctx.settings.get('punct')}"

    async def greet(self, args):
        return ToolResult("hi")
"""

CRASHING_SETUP = """
from core.plugin import BasePlugin

class Broken(BasePlugin):
    async def setup(self):
        raise RuntimeError("no network")
"""

FAILING_HANDLER = """
from core.plugin import BasePlugin, Intent, Tool

class Flaky(BasePlugin):
    def intents(self):
        return [Intent(patterns=["boom"], handler=self.boom)]

    def tools(self):
        return [Tool(name="boom", description="x", input_schema={"type": "object"},
                     handler=self.boom)]

    async def boom(self, arg):
        raise ValueError("kaboom")
"""

UNSAFE_TOOL = """
from core.plugin import BasePlugin, Tool

class Mailer(BasePlugin):
    def tools(self):
        return [Tool(name="send", description="x", input_schema={"type": "object"},
                     handler=None, risk="confirm")]
"""


def write_plugin(root, name, cls, code, **manifest):
    folder = root / name
    folder.mkdir()
    data = {"name": name, "version": "1.0", "description": "test", "class": cls, **manifest}
    (folder / "plugin.json").write_text(json.dumps(data))
    (folder / "plugin.py").write_text(textwrap.dedent(code))
    return folder


@pytest.fixture
async def setup(tmp_path):
    """The plugins folder, the database and a way to make managers; all closed afterwards."""
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    db = connect(tmp_path / "jarvis.db")
    managers = []

    def make_manager():
        manager = PluginManager(Settings(db), db, plugins_dir=plugins, data_dir=tmp_path / "data")
        managers.append(manager)
        return manager

    yield plugins, db, make_manager
    for manager in managers:
        await manager.teardown_all()
    db.close()


def test_manifest_problems_are_all_reported(tmp_path):
    folder = tmp_path / "Bad"
    folder.mkdir()
    (folder / "plugin.json").write_text(json.dumps({
        "name": "other", "version": "1", "class": "X", "permissions": ["root"],
        "settings": {"speed": {"type": "float", "title": "Speed"}},
    }))
    with pytest.raises(ManifestError) as error:
        load_manifest(folder)
    message = str(error.value)
    for part in ('"description"', "folder name", '"permissions"', 'setting "speed"'):
        assert part in message


def test_manifest_checks_default_against_enum(tmp_path):
    folder = tmp_path / "x"
    folder.mkdir()
    (folder / "plugin.json").write_text(json.dumps({
        "name": "x", "version": "1", "description": "d", "class": "X",
        "settings": {"mode": {"type": "string", "title": "Mode", "default": "c",
                              "enum": ["a", "b"]}},
    }))
    with pytest.raises(ManifestError, match="must be one of"):
        load_manifest(folder)


async def test_good_plugin_loads_with_intents_tools_and_settings(setup):
    plugins, db, make_manager = setup
    write_plugin(plugins, "hello", "Hello", GOOD_PLUGIN,
                 settings={"punct": {"type": "string", "title": "P", "default": "friend"}})
    manager = make_manager()
    await manager.load_all()
    assert manager.plugins["hello"].status == "loaded"
    info, intent, match = manager.match("Say hello to Sam!")
    assert await manager.run_intent(info, intent, match) == "Hello Sam, friend"
    await manager.update_setting("hello", "punct", "mate")
    info, intent, match = manager.match("say hello")
    assert await manager.run_intent(info, intent, match) == "Hello there, mate"
    assert manager.match("say goodbye") is None
    assert list(manager.tools()) == ["hello__greet"]
    assert (await manager.run_tool("hello__greet", {})).content == "hi"
    assert db.execute("SELECT plugin, tool, status FROM tool_calls").fetchall() == [
        ("hello", "greet", "ok")
    ]


async def test_invalid_setting_value_is_rejected(setup):
    plugins, _, make_manager = setup
    write_plugin(plugins, "hello", "Hello", GOOD_PLUGIN,
                 settings={"punct": {"type": "string", "title": "P", "default": "x"}})
    manager = make_manager()
    await manager.load_all()
    with pytest.raises(ValueError):
        await manager.update_setting("hello", "punct", 5)


async def test_broken_plugins_do_not_stop_the_others(setup):
    plugins, _, make_manager = setup
    write_plugin(plugins, "hello", "Hello", GOOD_PLUGIN)
    write_plugin(plugins, "broken", "Broken", CRASHING_SETUP)
    write_plugin(plugins, "wrongclass", "Missing", GOOD_PLUGIN)
    write_plugin(plugins, "mailer", "Mailer", UNSAFE_TOOL)
    (plugins / "nomanifest").mkdir()
    manager = make_manager()
    await manager.load_all()
    status = {name: info.status for name, info in manager.plugins.items()}
    assert status == {"broken": "failed", "hello": "loaded", "mailer": "failed",
                      "nomanifest": "invalid", "wrongclass": "failed"}
    assert "no network" in manager.plugins["broken"].error
    assert "confirm_prompt" in manager.plugins["mailer"].error


async def test_plugin_disabled_after_three_failures_in_a_row(setup):
    plugins, db, make_manager = setup
    write_plugin(plugins, "flaky", "Flaky", FAILING_HANDLER)
    manager = make_manager()
    await manager.load_all()
    info, intent, match = manager.match("boom")
    for _ in range(MAX_FAILURES - 1):
        assert await manager.run_intent(info, intent, match) == FAILED_REPLY
    result = await manager.run_tool("flaky__boom", {})
    assert result.is_error
    assert info.status == "failed"
    assert manager.match("boom") is None
    assert db.execute("SELECT status FROM tool_calls").fetchall() == [("error",)]


async def test_enable_and_disable_are_remembered(setup):
    plugins, _, make_manager = setup
    write_plugin(plugins, "hello", "Hello", GOOD_PLUGIN, enabled=False)
    manager = make_manager()
    await manager.load_all()
    assert manager.plugins["hello"].status == "disabled"
    await manager.set_enabled("hello", True)
    assert manager.plugins["hello"].status == "loaded"
    again = make_manager()
    await again.load_all()
    assert again.plugins["hello"].status == "loaded"
    await again.set_enabled("hello", False)
    assert again.match("say hello") is None


async def test_secrets_only_with_permission(setup):
    plugins, _, make_manager = setup
    write_plugin(plugins, "plain", "Hello", GOOD_PLUGIN)
    write_plugin(plugins, "keyed", "Hello", GOOD_PLUGIN, permissions=["secrets"])
    manager = make_manager()
    await manager.load_all()
    assert manager.plugins["plain"].plugin.ctx.secrets is None
    assert manager.plugins["keyed"].plugin.ctx.secrets.owner == "keyed"


async def test_clock_plugin(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path)
    await manager.load_all()
    for sentence in ("What time is it?", "what's the time", "What day is it?"):
        info, intent, match = manager.match(sentence)
        assert info.name == "clock"
        reply = await manager.run_intent(info, intent, match)
        assert reply.startswith(("It's", "Today is"))
    await manager.update_setting("clock", "time_format", "12h")
    info, intent, match = manager.match("what time is it")
    assert (await manager.run_intent(info, intent, match)).endswith(("AM.", "PM."))
    assert "clock__now" in manager.tools()
    await manager.teardown_all()
    db.close()


async def test_bus_skips_failing_handler():
    bus = EventBus()
    received = []

    async def bad(data):
        raise RuntimeError("oops")

    async def good(data):
        received.append(data)

    bus.subscribe("ping", bad)
    unsubscribe = bus.subscribe("ping", good)
    await bus.publish("ping", 1)
    unsubscribe()
    await bus.publish("ping", 2)
    assert received == [1]


def test_secret_settings_go_to_keyring_not_sqlite(tmp_path, monkeypatch):
    import asyncio
    import json

    from core.db import connect
    from core.plugin_manager import PluginManager
    from core.settings import Settings

    stored = {}
    monkeypatch.setattr("core.secrets.keyring.set_password",
                        lambda service, key, value: stored.__setitem__(key, value))
    monkeypatch.setattr("core.secrets.keyring.get_password",
                        lambda service, key: stored.get(key))
    folder = tmp_path / "plugins" / "mail"
    folder.mkdir(parents=True)
    (folder / "plugin.json").write_text(json.dumps({
        "name": "mail", "version": "1", "description": "x", "class": "Mail", "enabled": False,
        "settings": {"password": {"type": "string", "title": "Password", "secret": True}},
    }))
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=tmp_path / "plugins",
                            data_dir=tmp_path / "data")
    manager.discover()
    asyncio.run(manager.update_setting("mail", "password", "hunter2"))
    assert stored == {"mail.password": "hunter2"}
    assert "hunter2" not in str(db.execute("SELECT * FROM settings").fetchall())
    db.close()


async def test_every_intent_example_matches_its_own_intent(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "d")
    await manager.load_all()
    try:
        for info in manager.plugins.values():
            for intent in info.intents:
                for example in intent.examples:
                    found = manager.match(example)
                    assert found and found[1] is intent, f"{info.name}: {example!r}"
    finally:
        await manager.teardown_all()
        db.close()

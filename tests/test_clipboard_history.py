# ruff: noqa: F811  (the imported `jarvis` fixture is used as a test argument)
import sys
import time

from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401


def clipboard_with(jarvis, monkeypatch):
    """The clipboard plugin with a fake clipboard (no real one is read or set). Copy with
    copy(text); the background loop is stopped, the test calls check() itself."""
    plugin = jarvis.manager.plugins["clipboard"].plugin
    plugin.task.cancel()
    module = sys.modules[type(plugin).__module__]
    fake = {"text": "", "changes": 0, "private": False}

    def set_text(text):
        fake["text"], fake["changes"] = text, fake["changes"] + 1
        return True

    monkeypatch.setattr(module, "clipboard_changes", lambda: fake["changes"])
    monkeypatch.setattr(module, "copied_text", lambda: "" if fake["private"] else fake["text"])
    monkeypatch.setattr(module, "set_clipboard_text", set_text)

    async def copy(text, private=False):
        set_text(text)
        fake["private"] = private
        await plugin.check()

    return plugin, fake, copy


async def test_history_is_off_by_default_and_keeps_nothing(jarvis, monkeypatch):
    plugin, _, copy = clipboard_with(jarvis, monkeypatch)
    await plugin.check()
    await copy("my password 123")
    assert plugin.items() == []
    result = await jarvis.manager.run_tool("clipboard__history", {})
    assert result.is_error and "off" in result.content


async def test_history_keeps_new_copies_newest_first_and_skips_private_and_long(
        jarvis, monkeypatch):
    plugin, fake, copy = clipboard_with(jarvis, monkeypatch)
    fake["text"] = "copied before it was turned on"
    await jarvis.manager.update_setting("clipboard", "history", True)
    await plugin.check()
    await copy("https://example.com/report")
    await copy("hunter2", private=True)
    await copy("x" * 5000)
    await copy("   ")
    await copy("meeting at 5")
    await copy("https://example.com/report")
    assert [text for _, _, text in plugin.items()] == ["https://example.com/report",
                                                      "meeting at 5"]

    result = await jarvis.manager.run_tool("clipboard__history", {})
    assert result.untrusted and "just now: https://example.com/report" in result.content
    found = await jarvis.manager.run_tool("clipboard__history", {"search": "MEETING"})
    assert "meeting at 5" in found.content and "report" not in found.content


async def test_history_is_trimmed_expires_and_is_wiped(jarvis, monkeypatch):
    plugin, _, copy = clipboard_with(jarvis, monkeypatch)
    await jarvis.manager.update_setting("clipboard", "history", True)
    await jarvis.manager.update_setting("clipboard", "history_size", 5)
    await plugin.check()
    for number in range(7):
        await copy(f"item {number}")
    assert [text for _, _, text in plugin.items()][-1] == "item 2"
    assert len(plugin.items()) == 5

    plugin.ctx.store.execute("UPDATE copied SET ts = ? WHERE text = 'item 2'",
                             (time.time() - 25 * 3600,))
    assert "item 2" not in [text for _, _, text in plugin.items()]

    assert await say(jarvis, "Clear my clipboard history") == (
        "Delete your clipboard history? Say yes or no.")
    assert await confirm(jarvis) == "Done, your clipboard history is deleted."
    assert plugin.items() == []

    await copy("again")
    await jarvis.manager.update_setting("clipboard", "history", False)
    assert plugin.items() == []


async def test_put_back_sets_the_clipboard_without_pasting(jarvis, monkeypatch):
    plugin, fake, copy = clipboard_with(jarvis, monkeypatch)
    await jarvis.manager.update_setting("clipboard", "history", True)
    await plugin.check()
    await copy("https://example.com/old-link")
    await copy("something newer")
    old_id = plugin.items()[1][0]
    tools = jarvis.manager.tools()
    assert tools["clipboard__put_back"][1].risk == tools["clipboard__history"][1].risk == "safe"

    done = await jarvis.manager.run_tool("clipboard__put_back", {"id": old_id})
    assert not done.is_error and "Ctrl+V" in done.content
    assert fake["text"] == "https://example.com/old-link"
    missing = await jarvis.manager.run_tool("clipboard__put_back", {"id": 9999})
    assert missing.is_error


def test_ago():
    from plugins.clipboard.plugin import ago

    assert ago(5) == "just now"
    assert ago(61) == "1 minute ago"
    assert ago(2 * 3600 + 5) == "2 hours ago"

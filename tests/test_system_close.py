import sys

from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401

WINDOWS = [(1, "Untitled - Notepad", "notepad"), (2, "Inbox - Mozilla Firefox", "firefox"),
           (3, "notes about notepad++ - Word", "winword")]


def test_windows_are_matched_by_program_or_a_whole_word_in_the_title():
    from plugins.system.plugin import windows_of

    assert windows_of("Notepad", WINDOWS) == [1, 3]
    assert windows_of("the Firefox app", WINDOWS) == [2]
    assert windows_of("fire", WINDOWS) == [] and windows_of("", WINDOWS) == []
    editor = (4, "plugin.py - jarvis - Visual Studio Code", "code")
    assert windows_of("VSCod.", [*WINDOWS, editor]) == [4]
    assert windows_of("vs code", [*WINDOWS, editor]) == [4]
    assert windows_of("all of them", WINDOWS) == [1, 2, 3]
    desktop = (9, "Program Manager", "explorer")
    assert windows_of("everything", [*WINDOWS, desktop]) == [1, 2, 3]


async def test_close_only_says_closed_when_the_window_is_gone(jarvis, monkeypatch):  # noqa: F811
    module = sys.modules[type(jarvis.manager.plugins["system"].plugin).__module__]
    open_now, asked = list(WINDOWS[:2]), []

    def obey(handle):
        asked.append(handle)
        open_now[:] = [window for window in open_now if window[0] != handle]

    monkeypatch.setattr(module, "open_windows", lambda: list(open_now))
    monkeypatch.setattr(module, "ask_to_close", obey)
    monkeypatch.setattr(module, "CLOSE_WAIT_SECS", 0.3)

    assert await say(jarvis, "Close Notepad") == "Close Notepad? Say yes or no."
    assert asked == []
    assert await confirm(jarvis) == "Closed Notepad."
    assert asked == [1]

    monkeypatch.setattr(module, "ask_to_close", asked.append)
    stuck = await jarvis.manager.run_tool("system__close_app", {"name": "Firefox"})
    assert stuck.is_error and "didn't close" in stuck.content and asked == [1, 2]
    gone = await jarvis.manager.run_tool("system__close_app", {"name": "Spotify"})
    assert gone.is_error and gone.content == "I don't see Spotify open."

    open_now[:] = list(WINDOWS)
    monkeypatch.setattr(module, "ask_to_close", lambda handle: obey(handle) if handle != 2 else None)
    assert await say(jarvis, "Close all of them") == "Close all of them? Say yes or no."
    several = await jarvis.manager.run_tool(
        "system__close_app", {"name": "the following apps: Notepad, Firefox and Zoom."})
    assert several.content == ("Closed Notepad. Firefox didn't close; it may be asking to save "
                               "your work. I don't see Zoom open.")
    open_now[:] = [WINDOWS[0], WINDOWS[2]]
    monkeypatch.setattr(module, "ask_to_close", obey)
    assert (await jarvis.manager.run_tool("system__close_app", {"name": "everything"})
            ).content == "Closed everything."
    assert jarvis.manager.tools()["system__close_app"][1].risk == "confirm"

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

    jarvis.manager.app_settings.set("confirm_simple", True)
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


EDGE_PDF = (5, "Victor is the best and 3 more pages - Personal - Microsoft\u200b Edge", "msedge")
READER_PDF = (6, "Victor is the best, robust.pdf - Adobe Acrobat Reader", "acrobat")


def test_a_document_is_found_by_the_title_its_window_shows():
    from plugins.system.plugin import windows_of

    windows = [*WINDOWS, EDGE_PDF, READER_PDF]
    assert windows_of("Victor is the best.pdf", windows) == [5]
    assert windows_of("Victor is the best (2).pdf", windows) == [5]
    assert windows_of("victor is the best, robust.pdf", windows) == [6]
    assert windows_of("notes.txt", WINDOWS) == [], "never another file that starts with the word"
    assert windows_of("Victor.pdf", windows) == []


def test_a_page_in_a_browser_is_not_the_browser():
    from plugins.system.plugin import is_browser_tab

    video = (7, "Lo-fi - YouTube - Google Chrome", "chrome")
    windows = [*WINDOWS, EDGE_PDF, video]
    assert is_browser_tab("YouTube", video, windows)
    assert is_browser_tab("victor is the best.pdf", EDGE_PDF, windows)
    for name, window in (("Chrome", video), ("google chrome", video), ("edge", EDGE_PDF),
                         ("Microsoft Edge", EDGE_PDF), ("everything", video), ("Notepad", WINDOWS[0])):
        assert not is_browser_tab(name, window, windows), name


async def test_closing_a_pdf_closes_its_tab_and_never_the_browser(jarvis, monkeypatch):  # noqa: F811
    module = sys.modules[type(jarvis.manager.plugins["system"].plugin).__module__]
    open_now, closed_windows, closed_tabs = [WINDOWS[0], EDGE_PDF], [], []

    def tab_gone(handle, title):
        closed_tabs.append((handle, title))
        open_now[1] = (5, "News - Personal - Microsoft\u200b Edge", "msedge")
        return True

    monkeypatch.setattr(module, "open_windows", lambda: list(open_now))
    monkeypatch.setattr(module, "ask_to_close", closed_windows.append)
    monkeypatch.setattr(module, "close_tab", tab_gone)
    monkeypatch.setattr(module, "CLOSE_WAIT_SECS", 0.3)
    done = await jarvis.manager.run_tool("system__close_app", {"name": "Victor is the best.pdf"})
    assert done.content == "Closed Victor is the best.pdf." and not done.is_error
    assert closed_tabs == [(5, EDGE_PDF[1])] and closed_windows == []

    open_now[1] = EDGE_PDF
    monkeypatch.setattr(module, "close_tab", lambda handle, title: False)
    stuck = await jarvis.manager.run_tool("system__close_app", {"name": "Victor is the best.pdf"})
    assert stuck.is_error and "didn't close" in stuck.content and closed_windows == []


async def test_a_document_name_with_commas_stays_one_name(jarvis, monkeypatch):  # noqa: F811
    module = sys.modules[type(jarvis.manager.plugins["system"].plugin).__module__]
    monkeypatch.setattr(module, "open_windows", lambda: [READER_PDF])
    asked = []
    monkeypatch.setattr(module, "ask_to_close", asked.append)
    monkeypatch.setattr(module, "CLOSE_WAIT_SECS", 0.1)
    await jarvis.manager.run_tool("system__close_app", {"name": "Victor is the best, robust.pdf"})
    assert asked == [6]
    gone = await jarvis.manager.run_tool("system__close_app", {"name": "Bread, milk and eggs.pdf"})
    assert gone.content == "I don't see Bread, milk and eggs.pdf open."


def test_ctrl_w_only_goes_to_the_browser_window_that_still_shows_the_page(monkeypatch):
    from types import SimpleNamespace

    from plugins.system import plugin as module
    from plugins.windows import plugin as windows

    keys, held, front = [], set(), []
    api = SimpleNamespace(keybd_event=lambda key, _, flags, __: keys.append((key, flags)),
                          GetAsyncKeyState=lambda key: 0x8000 if key in held else 0)
    monkeypatch.setattr(module.ctypes, "windll", SimpleNamespace(user32=api), raising=False)
    monkeypatch.setattr(module, "open_windows", lambda: [EDGE_PDF])
    monkeypatch.setattr(windows, "bring_to_front", lambda handle: front.append(handle) or handle == 5)
    assert not module.close_tab(5, "Another page - Microsoft Edge")
    assert not module.close_tab(6, EDGE_PDF[1])
    held.add(module.CTRL)
    assert not module.close_tab(5, EDGE_PDF[1]) and keys == []
    held.clear()
    assert module.close_tab(5, EDGE_PDF[1])
    assert keys == [(0x11, 0), (0x57, 0), (0x57, 2), (0x11, 2)]

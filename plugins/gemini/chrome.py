"""Gemini in the user's own Chrome, signed in as them, driven like a screen reader would.

Chrome won't let a program remote-control the user's everyday profile, so Jarvis opens Gemini
in a new window of that profile, made invisible (see hide()), and works through
Windows' UI Automation: it finds buttons by their names and presses them (Invoke or Expand,
never the mouse), and sends the prompt's letters to that window only after checking that
Gemini's prompt box has the keyboard; then it gives the keyboard back to the window the user
had in front. Chrome saves the result to its download folder; Jarvis moves it into
Documents\\Jarvis. The window is closed when the job is over, also when it failed.

Everything here blocks: the plugin runs make() on a worker thread. Gemini's website changes now
and then; the names it looks for are the constants below.
"""
import ctypes
import json
import os
import re
import subprocess
import time
from pathlib import Path

from plugins.protocols.hands import accessibility
from plugins.system.plugin import open_windows
from plugins.windows.plugin import bring_to_front

CHROME = [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
          Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
          Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe"]
USER_DATA = Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\User Data"
GEMINI = "https://gemini.google.com/app"
TOOLS_BUTTON = "Upload & tools"
SEND_BUTTON = "Send message"
RELOAD_BUTTON = "Reload"
TOOL_NAMES = {"image": "Create image", "video": "Create video"}
PROMPT_BOX = re.compile(r"prompt|describe", re.IGNORECASE)
DOWNLOAD = re.compile(r"^Download", re.IGNORECASE)
GAVE_UP = re.compile(r"\b(limit|can't|cannot|unable|not able|isn't available|not available|"
                     r"try again later|couldn't)\b", re.IGNORECASE)
# What Gemini saves; another kind of file that lands in Downloads meanwhile is the user's own.
SAVED_AS = {"image": (".png", ".jpg", ".jpeg", ".webp"), "video": (".mp4", ".webm", ".mov")}
WAIT_SECS = {"image": 240, "video": 900}
OPEN_SECS = 30
LOAD_SECS = 90
SIGN_IN = re.compile(r"^sign in$", re.IGNORECASE)
LINK = 50005
POLL_SECS = 2
QUIET_BEFORE_GIVING_UP = 45
FIRST_RELOAD_SECS = 90
RELOAD_EVERY_SECS = 60
SAVE_SECS = 120
PLACE = (0, 0, 1280, 900)
WM_CHAR, WM_KEYDOWN, WM_KEYUP, WM_CLOSE, VK_RETURN = 0x0102, 0x0100, 0x0101, 0x0010, 0x0D
SWP_NOACTIVATE, HWND_TOPMOST, GWL_EXSTYLE, LWA_ALPHA = 0x0010, -1, -20, 0x2
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW = 0x80000, 0x20, 0x80
# Windows' numbers (UI Automation): kinds of controls, properties, patterns, where to look
BUTTON, EDIT, MENU_ITEM, CHECK_BOX, TEXT = 50000, 50004, 50011, 50002, 50020
CONTROL_TYPE, INSIDE_IT = 30003, 4
INVOKE, VALUE, EXPAND, TOGGLE = 10000, 10002, 10005, 10015


class GaveUp(Exception):
    """Gemini answered without a picture or video, or it couldn't be done."""


def chrome_path() -> Path | None:
    return next((path for path in CHROME if path.exists()), None)


def main_profile(chosen: str = "") -> str:
    """The profile folder ("Profile 28") whose name the user gave, or Chrome's last used one."""
    try:
        state = json.loads((USER_DATA / "Local State").read_text(encoding="utf-8"))["profile"]
    except (OSError, ValueError, KeyError):
        return "Default"
    if chosen:
        for folder, info in state.get("info_cache", {}).items():
            if chosen.strip().lower() in (folder.lower(), info.get("name", "").lower()) \
                    and info.get("user_name"):
                return folder
    return state.get("last_used") or "Default"


def download_folder(profile: str) -> Path:
    try:
        prefs = json.loads((USER_DATA / profile / "Preferences").read_text(encoding="utf-8"))
        folder = prefs.get("download", {}).get("default_directory")
    except (OSError, ValueError):
        folder = None
    return Path(folder) if folder else Path.home() / "Downloads"


def gemini_windows() -> set[int]:
    return {handle for handle, title, program in open_windows()
            if program == "chrome" and "Gemini" in title}


def open_gemini(profile: str) -> int:
    """A new Chrome window of the user's profile on Gemini, off the screen. Returns its handle."""
    chrome = chrome_path()
    if not chrome:
        raise GaveUp("Google Chrome isn't installed.")
    before = gemini_windows()
    subprocess.Popen([str(chrome), f"--profile-directory={profile}", "--new-window", GEMINI])
    deadline = time.monotonic() + OPEN_SECS
    while time.monotonic() < deadline:
        time.sleep(0.1)
        new = gemini_windows() - before
        if new:
            window = new.pop()
            hide(window)
            return window
    raise GaveUp("Chrome didn't open Gemini.")


def hide(window: int):
    """Invisible, but to Chrome still a window on the screen: Chrome stops drawing windows that
    are minimized, off the screen or covered, and then Gemini never shows the result. So it
    stays on top, almost fully see-through (1 of 255), lets every click through to what is
    under it, and has no taskbar button."""
    api = ctypes.windll.user32
    api.GetWindowLongW.restype = ctypes.c_long
    style = api.GetWindowLongW(window, GWL_EXSTYLE)
    api.SetWindowLongW(window, GWL_EXSTYLE,
                       style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW)
    api.SetLayeredWindowAttributes(window, 0, 1, LWA_ALPHA)
    api.SetWindowPos(window, HWND_TOPMOST, *PLACE, SWP_NOACTIVATE)


def close(window: int):
    ctypes.windll.user32.PostMessageW(window, WM_CLOSE, 0, 0)


def send_text(window: int, text: str):
    """The letters straight to the window, as Windows' WM_CHAR messages: the user's own
    keyboard isn't used, so their typing can't mix in. Letters outside the basic set go as
    their two UTF-16 halves, as Windows expects."""
    data = text.encode("utf-16-le")
    for i in range(0, len(data), 2):
        ctypes.windll.user32.PostMessageW(window, WM_CHAR, int.from_bytes(data[i:i + 2], "little"), 0)


class Page:
    """One Gemini window, seen through UI Automation."""

    def __init__(self, window: int):
        self.window = window
        self.automation, self.module = accessibility()

    def controls(self, *kinds: int) -> list:
        """Every control of these kinds in the window, in page order."""
        found = []
        try:
            root = self.automation.ElementFromHandle(self.window)
            for kind in kinds:
                condition = self.automation.CreatePropertyCondition(CONTROL_TYPE, kind)
                elements = root.FindAll(INSIDE_IT, condition)
                found += [elements.GetElement(number) for number in range(elements.Length)]
        except Exception:  # noqa: BLE001  (the page changed while it was read: try next time)
            return []
        return found

    def named(self, name, *kinds: int) -> list:
        """Controls whose name is name (text) or matches it (a regex)."""
        def fits(element):
            try:
                text = (element.CurrentName or "").strip()
            except Exception:  # noqa: BLE001  (gone from the page meanwhile)
                return False
            return name.search(text) if isinstance(name, re.Pattern) else text == name
        return [element for element in self.controls(*kinds) if fits(element)]

    def wait_for(self, name, *kinds: int, secs: float = OPEN_SECS):
        deadline = time.monotonic() + secs
        while time.monotonic() < deadline:
            found = self.named(name, *kinds)
            if found:
                return found[0]
            time.sleep(0.5)
        raise GaveUp(f"Gemini's “{getattr(name, 'pattern', name)}” wasn't there. Are you signed "
                     "in to Gemini in Chrome?")

    def chat_is_saved(self) -> bool:
        """Gemini names a chat (the window title) once it is saved. Reloading before that
        throws the request away."""
        title = ctypes.create_unicode_buffer(512)
        ctypes.windll.user32.GetWindowTextW(self.window, title, 512)
        return " - Google Gemini" in title.value

    def reload(self):
        """Chrome's Reload button, only for a saved chat. In the hidden window a finished video
        sometimes never shows on the page until it is loaded again (Gemini keeps making it)."""
        for button in self.named(RELOAD_BUTTON, BUTTON)[:1]:
            try:
                self.press(button)
            except GaveUp:
                pass

    def press(self, element):
        """Press a button or menu item without the mouse (the window is invisible and lets clicks
        through, so a click would land on whatever is under it)."""
        for pattern_id, interface, action in ((INVOKE, "IUIAutomationInvokePattern", "Invoke"),
                                              (EXPAND, "IUIAutomationExpandCollapsePattern",
                                               "Expand"),
                                              (TOGGLE, "IUIAutomationTogglePattern", "Toggle")):
            try:
                pattern = element.GetCurrentPattern(pattern_id)
                getattr(pattern.QueryInterface(getattr(self.module, interface)), action)()
                return
            except Exception:  # noqa: BLE001, S112  (Chrome doesn't offer this way for the control)
                continue
        try:
            name = element.CurrentName
        except Exception:  # noqa: BLE001  (gone from the page meanwhile)
            name = "a button"
        raise GaveUp(f"Couldn't press “{name}”.")

    def type_prompt(self, prompt: str, user_window: int):
        """Only into Gemini's own prompt box: checked right before typing. Gemini's window has
        the keyboard from its start until here (its menu closes without it), a few seconds;
        then it goes back to the window the user had in front."""
        self.wait_for(PROMPT_BOX, EDIT)
        try:
            if not bring_to_front(self.window):
                raise GaveUp("Couldn't give the Gemini window the keyboard.")
            if not self.focus_box():
                raise GaveUp("Gemini's prompt box didn't take the keyboard, so nothing was typed.")
            send_text(self.window, prompt)
            if not self.shows(prompt):
                raise GaveUp(f"The prompt didn't arrive in Gemini's box ({self.box_text()[:60]!r}), "
                             "so nothing was sent.")
        finally:
            if user_window:
                bring_to_front(user_window)
        send = self.named(SEND_BUTTON, BUTTON)
        if send:
            self.press(send[0])
        else:
            ctypes.windll.user32.PostMessageW(self.window, WM_KEYDOWN, VK_RETURN, 0)
            ctypes.windll.user32.PostMessageW(self.window, WM_KEYUP, VK_RETURN, 0)

    def focus_box(self) -> bool:
        """The keyboard in Gemini's prompt box. Chrome needs a moment after the window got the
        keyboard, so it is tried a few times."""
        for _ in range(8):
            time.sleep(0.4)
            try:
                self.wait_for(PROMPT_BOX, EDIT).SetFocus()
                time.sleep(0.2)
                focused = self.automation.GetFocusedElement()
                if focused.CurrentControlType == EDIT and PROMPT_BOX.search(focused.CurrentName or ""):
                    return True
            except Exception:  # noqa: BLE001, S112  (Chrome wasn't ready to take it yet)
                continue
        return False

    def shows(self, prompt: str, secs: float = 5) -> bool:
        """True once the whole prompt is in Gemini's box."""
        wanted = " ".join(prompt.split())
        deadline = time.monotonic() + secs
        while time.monotonic() < deadline:
            time.sleep(0.3)
            if " ".join(self.box_text().split()).endswith(wanted[-30:]):
                return True
        return False

    def box_text(self) -> str:
        box = self.wait_for(PROMPT_BOX, EDIT)
        value = box.GetCurrentPattern(VALUE).QueryInterface(self.module.IUIAutomationValuePattern)
        return value.CurrentValue or ""

    def texts_after(self, prompt: str) -> str:
        """The words Gemini shows after the prompt: its answer."""
        names = [(element.CurrentName or "").strip() for element in self.controls(TEXT)]
        start = prompt[:40]
        last = max((i for i, name in enumerate(names) if name.startswith(start)), default=-1)
        return " ".join(name for name in names[last + 1:] if name)


def new_file(folder: Path, before: set[str], kind: str, secs: float = SAVE_SECS) -> Path:
    """The picture or video that appears in the folder once Chrome has finished saving it."""
    deadline = time.monotonic() + secs
    while time.monotonic() < deadline:
        time.sleep(1)
        done = [path for path in folder.iterdir() if path.name not in before
                and path.is_file() and path.suffix.lower() in SAVED_AS[kind]]
        if done:
            path = max(done, key=lambda item: item.stat().st_mtime)
            size = path.stat().st_size
            time.sleep(1)
            if size and path.stat().st_size == size:
                return path
    raise GaveUp("Chrome didn't save the file. Is it set to ask where to save downloads?")


def make(kind: str, prompt: str, profile: str) -> Path:
    """Ask Gemini in the user's Chrome, unseen, and wait for the download. Returns the
    downloaded file. The Gemini window is closed afterwards, whatever happened."""
    user_window = ctypes.windll.user32.GetForegroundWindow()
    window = open_gemini(profile)
    try:
        return ask(Page(window), kind, prompt, profile, user_window)
    finally:
        close(window)


def first_button(page: Page):
    """Gemini's tools button, once the page has loaded. A busy PC can take a minute; a page
    with a Sign in button means this Chrome profile isn't signed in."""
    try:
        return page.wait_for(TOOLS_BUTTON, BUTTON, secs=LOAD_SECS)
    except GaveUp:
        if page.named(SIGN_IN, BUTTON, LINK):
            raise GaveUp("Gemini in Chrome isn't signed in. Sign in to Gemini in your Chrome "
                         "profile, or pick another profile in the Gemini settings.") from None
        raise GaveUp(f"Gemini didn't finish loading in {LOAD_SECS} seconds (the PC may have been "
                     "busy). Nothing was made; ask again.") from None


def ask(page: Page, kind: str, prompt: str, profile: str, user_window: int) -> Path:
    page.press(first_button(page))
    page.press(page.wait_for(TOOL_NAMES[kind], MENU_ITEM, CHECK_BOX, BUTTON, secs=5))
    before = len(page.named(DOWNLOAD, BUTTON))
    page.type_prompt(prompt, user_window)
    started = time.monotonic()
    next_reload = started + FIRST_RELOAD_SECS
    while time.monotonic() - started < WAIT_SECS[kind]:
        time.sleep(POLL_SECS)
        if time.monotonic() > next_reload and page.chat_is_saved():
            page.reload()
            next_reload = time.monotonic() + RELOAD_EVERY_SECS
        buttons = page.named(DOWNLOAD, BUTTON)
        if len(buttons) > before:
            folder = download_folder(profile)
            files = {path.name for path in folder.iterdir()}
            try:
                page.press(buttons[-1])
            except GaveUp:
                continue
            return new_file(folder, files, kind)
        if time.monotonic() - started > QUIET_BEFORE_GIVING_UP:
            said = page.texts_after(prompt)
            if GAVE_UP.search(said):
                raise GaveUp(said)
    raise GaveUp(f"It took longer than {WAIT_SECS[kind] // 60} minutes. It may still be in "
                 "your Gemini chats.")

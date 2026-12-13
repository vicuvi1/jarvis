"""Gemini in the user's own Chrome, signed in as them, driven like a screen reader would.

Chrome won't let a program remote-control the user's everyday profile, so Jarvis opens Gemini
in a new window of that profile and then works through Windows' UI Automation: it finds
buttons by their names and presses them (Invoke, no mouse), and types the prompt only after
checking that Gemini's prompt box has the keyboard. Chrome saves the result to its download
folder; Jarvis moves it into Documents\\Jarvis.

Everything here blocks: the plugin runs make() on a worker thread. Gemini's website changes now
and then; the names it looks for are the constants below.
"""
import json
import os
import re
import subprocess
import time
from pathlib import Path

from pynput import keyboard

from plugins.protocols.hands import accessibility, click, type_piece, wait_for_free_keys
from plugins.system.plugin import open_windows
from plugins.windows.plugin import bring_to_front

CHROME = [Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
          Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
          Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe"]
USER_DATA = Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\User Data"
GEMINI = "https://gemini.google.com/app"
TOOLS_BUTTON = "Upload & tools"
TOOL_NAMES = {"image": "Create image", "video": "Create video"}
PROMPT_BOX = re.compile(r"prompt|describe", re.IGNORECASE)
DOWNLOAD = re.compile(r"^Download", re.IGNORECASE)
GAVE_UP = re.compile(r"\b(limit|can't|cannot|unable|not able|isn't available|not available|"
                     r"try again later|couldn't)\b", re.IGNORECASE)
NOT_DOWNLOADED = (".crdownload", ".tmp", ".part")
WAIT_SECS = {"image": 240, "video": 900}
OPEN_SECS = 30
POLL_SECS = 2
QUIET_BEFORE_GIVING_UP = 45
SAVE_SECS = 120
# Windows' numbers (UI Automation): kinds of controls, properties, patterns, where to look
BUTTON, EDIT, MENU_ITEM, CHECK_BOX, TEXT = 50000, 50004, 50011, 50002, 50020
CONTROL_TYPE, INSIDE_IT = 30003, 4
INVOKE, EXPAND, TOGGLE = 10000, 10005, 10015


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
    """A new Chrome window of the user's profile on Gemini. Returns its handle."""
    chrome = chrome_path()
    if not chrome:
        raise GaveUp("Google Chrome isn't installed.")
    before = gemini_windows()
    subprocess.Popen([str(chrome), f"--profile-directory={profile}", "--new-window", GEMINI])
    deadline = time.monotonic() + OPEN_SECS
    while time.monotonic() < deadline:
        time.sleep(0.5)
        new = gemini_windows() - before
        if new:
            return new.pop()
    raise GaveUp("Chrome didn't open Gemini.")


class Page:
    """One Gemini window, seen through UI Automation."""

    def __init__(self, window: int):
        self.window = window
        self.automation, self.module = accessibility()

    def controls(self, *kinds: int) -> list:
        """Every control of these kinds in the window, in page order."""
        root = self.automation.ElementFromHandle(self.window)
        found = []
        for kind in kinds:
            condition = self.automation.CreatePropertyCondition(CONTROL_TYPE, kind)
            elements = root.FindAll(INSIDE_IT, condition)
            found += [elements.GetElement(number) for number in range(elements.Length)]
        return found

    def named(self, name, *kinds: int) -> list:
        """Controls whose name is name (text) or matches it (a regex)."""
        def fits(element):
            text = (element.CurrentName or "").strip()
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

    def press(self, element):
        """Press a button or menu item: without the mouse when Chrome allows it, else a click
        in its middle with the window in front."""
        for pattern_id, interface, action in ((INVOKE, "IUIAutomationInvokePattern", "Invoke"),
                                              (EXPAND, "IUIAutomationExpandCollapsePattern",
                                               "Expand"),
                                              (TOGGLE, "IUIAutomationTogglePattern", "Toggle")):
            try:
                pattern = element.GetCurrentPattern(pattern_id)
                getattr(pattern.QueryInterface(getattr(self.module, interface)), action)()
                return
            except Exception:  # noqa: BLE001  (Chrome doesn't offer this way for the control)
                continue
        area = element.CurrentBoundingRectangle
        if area.right <= area.left or not bring_to_front(self.window):
            raise GaveUp(f"Couldn't press “{element.CurrentName}”.")
        click((area.left + area.right) // 2, (area.top + area.bottom) // 2)

    def type_prompt(self, prompt: str):
        """Only into Gemini's own prompt box: checked right before typing."""
        box = self.wait_for(PROMPT_BOX, EDIT)
        if not bring_to_front(self.window):
            raise GaveUp("Couldn't bring the Gemini window to the front.")
        box.SetFocus()
        time.sleep(0.3)
        focused = self.automation.GetFocusedElement()
        if focused.CurrentControlType != EDIT or not PROMPT_BOX.search(focused.CurrentName or ""):
            raise GaveUp("Gemini's prompt box didn't take the keyboard, so nothing was typed.")
        type_piece(prompt)
        wait_for_free_keys()
        keyboard.Controller().tap(keyboard.Key.enter)

    def texts_after(self, prompt: str) -> str:
        """The words Gemini shows after the prompt: its answer."""
        names = [(element.CurrentName or "").strip() for element in self.controls(TEXT)]
        start = prompt[:40]
        last = max((i for i, name in enumerate(names) if name.startswith(start)), default=-1)
        return " ".join(name for name in names[last + 1:] if name)


def new_file(folder: Path, before: set[str], secs: float = SAVE_SECS) -> Path:
    """The file that appears in the folder once Chrome has finished saving it."""
    deadline = time.monotonic() + secs
    while time.monotonic() < deadline:
        time.sleep(1)
        done = [path for path in folder.iterdir() if path.name not in before
                and path.is_file() and not path.name.endswith(NOT_DOWNLOADED)]
        if done:
            path = max(done, key=lambda item: item.stat().st_mtime)
            size = path.stat().st_size
            time.sleep(1)
            if size and path.stat().st_size == size:
                return path
    raise GaveUp("Chrome didn't save the file. Is it set to ask where to save downloads?")


def make(kind: str, prompt: str, profile: str) -> Path:
    """Ask Gemini in the user's Chrome and wait for the download. Returns the downloaded file."""
    page = Page(open_gemini(profile))
    page.press(page.wait_for(TOOLS_BUTTON, BUTTON))
    page.press(page.wait_for(TOOL_NAMES[kind], MENU_ITEM, CHECK_BOX, BUTTON, secs=5))
    before = len(page.named(DOWNLOAD, BUTTON))
    page.type_prompt(prompt)
    started = time.monotonic()
    while time.monotonic() - started < WAIT_SECS[kind]:
        time.sleep(POLL_SECS)
        buttons = page.named(DOWNLOAD, BUTTON)
        if len(buttons) > before:
            folder = download_folder(profile)
            files = {path.name for path in folder.iterdir()}
            page.press(buttons[-1])
            return new_file(folder, files)
        if time.monotonic() - started > QUIET_BEFORE_GIVING_UP:
            said = page.texts_after(prompt)
            if GAVE_UP.search(said):
                raise GaveUp(said)
    raise GaveUp(f"It took longer than {WAIT_SECS[kind] // 60} minutes. The Gemini window is "
                 "still open, so you can look there.")

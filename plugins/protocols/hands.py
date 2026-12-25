"""Jarvis's hands: clicks, typing and keys in other apps' windows, for protocols.

A spot is remembered inside its window (so many pixels from the window's corner), with the window's
size and the name of the button there. Before a click that window is brought to the front, and the
button is looked up by its name, so it may have moved. Without a name the window must have the same
size. Nothing is clicked when another window covers the spot.
"""
import ctypes
import os
import re
import time
from contextlib import contextmanager
from ctypes import wintypes

from pynput import keyboard

from plugins.system.plugin import open_windows
from plugins.windows.plugin import SW_MAXIMIZE, SW_RESTORE, app_name, bring_to_front

PER_MONITOR_DPI = -4
TOP_WINDOW = 2
KEEP_PLACE = 0x0002 | 0x0004 | 0x0010  # SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE
MOUSE = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010)}
VK_ESCAPE, VK_CONTROL = 0x1B, 0x11
PASSWORD, TEXT, UNKNOWN = "password", "text", "unknown"  # what field_in_focus() answers
# Windows' numbers for kinds of controls and their properties (UI Automation)
COMBO_BOX, EDIT, DOCUMENT, WINDOW, PANE, TITLE_BAR = 50003, 50004, 50030, 50032, 50033, 50037
NAME, CONTROL_TYPE, INSIDE_IT, SCROLL_ITEM = 30005, 30003, 4, 10017
BIG_PARTS = {DOCUMENT, WINDOW, PANE, TITLE_BAR}  # their name says nothing about the spot
LONGEST_NAME = 200
ANSWER_WITHIN_MS = 2000
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi"}
HELD_KEYS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, both Windows keys
KEYS_UP_WAIT_SECS = 3
SETTLE_SECS = 0.35
SIZE_TOLERANCE = 3
PICK_SECS = 90
MODIFIERS = {"ctrl": keyboard.Key.ctrl, "shift": keyboard.Key.shift, "alt": keyboard.Key.alt,
             "win": keyboard.Key.cmd}
KEYS = {"enter": keyboard.Key.enter, "tab": keyboard.Key.tab, "esc": keyboard.Key.esc,
        "space": keyboard.Key.space, "backspace": keyboard.Key.backspace,
        "delete": keyboard.Key.delete, "up": keyboard.Key.up, "down": keyboard.Key.down,
        "left": keyboard.Key.left, "right": keyboard.Key.right, "home": keyboard.Key.home,
        "end": keyboard.Key.end, "pageup": keyboard.Key.page_up,
        "pagedown": keyboard.Key.page_down,
        **{f"f{number}": getattr(keyboard.Key, f"f{number}") for number in range(1, 13)}}
OTHER_NAMES = {"escape": "esc", "return": "enter", "del": "delete", "control": "ctrl",
               "windows": "win"}


class CantDo(Exception):
    """A step that can't be done, with the reason for the user."""


class NotYet(CantDo):
    """It may still come: the app or the page is loading."""


def user32():
    return ctypes.windll.user32


@contextmanager
def real_pixels():
    """Count in real pixels on every screen, however Windows enlarges things there."""
    api = user32()
    api.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    api.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    before = api.SetThreadDpiAwarenessContext(PER_MONITOR_DPI)
    try:
        yield
    finally:
        api.SetThreadDpiAwarenessContext(before)


def mouse_position() -> tuple[int, int]:
    with real_pixels():
        point = wintypes.POINT()
        user32().GetCursorPos(ctypes.byref(point))
        return point.x, point.y


def is_down(key: int) -> bool:
    return bool(user32().GetAsyncKeyState(key) & 0x8000)


def box(window: int) -> tuple[int, int, int, int]:
    """left, top, width, height"""
    rect = wintypes.RECT()
    user32().GetWindowRect(window, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def window_at(x: int, y: int) -> int:
    """The whole window (not the button in it) that a click there would reach."""
    api = user32()
    api.WindowFromPoint.argtypes = [wintypes.POINT]
    api.WindowFromPoint.restype = wintypes.HWND
    api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    api.GetAncestor.restype = wintypes.HWND
    return api.GetAncestor(api.WindowFromPoint(wintypes.POINT(x, y)), TOP_WINDOW) or 0


def accessibility():
    """Windows' list of what is on the screen, the one screen readers use."""
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    module = comtypes.client.GetModule("UIAutomationCore.dll")
    automation = comtypes.client.CreateObject(module.CUIAutomation8,
                                              interface=module.IUIAutomation2)
    automation.ConnectionTimeout = automation.TransactionTimeout = ANSWER_WITHIN_MS
    return automation, module


def control_at(x: int, y: int) -> dict:
    """The button or field there: its name, its kind, and where in it the spot is (0 to 1, from its
    left and top). {} when the app doesn't say."""
    try:
        with real_pixels():
            automation, module = accessibility()
            element = automation.ElementFromPoint(module.tagPOINT(x, y))
            name, kind = element.CurrentName or "", element.CurrentControlType
            area = element.CurrentBoundingRectangle
            width, height = area.right - area.left, area.bottom - area.top
            if not name.strip() or len(name) > LONGEST_NAME or kind in BIG_PARTS:
                return {}
            if width <= 0 or height <= 0:
                return {}
            return {"name": name, "kind": kind,
                    "inside": [round((x - area.left) / width, 3), round((y - area.top) / height, 3)]}
    except Exception:  # noqa: BLE001  (many apps don't take part)
        return {}


def name_at(x: int, y: int) -> str:
    """The name of the button or field there ("Send"), or "" when the app doesn't say."""
    return short(control_at(x, y).get("name", ""))


def short(name: str) -> str:
    return " ".join(name.split())[:60]


def find_control(window: int, spot: dict) -> list[tuple[int, int]]:
    """Where to click on each button in the window with the spot's name and kind."""
    try:
        automation, module = accessibility()
        same = automation.CreateAndCondition(
            automation.CreatePropertyCondition(NAME, spot["name"]),
            automation.CreatePropertyCondition(CONTROL_TYPE, spot["kind"]))
        found = automation.ElementFromHandle(window).FindAll(INSIDE_IT, same)
        elements = [found.GetElement(number) for number in range(found.Length)]
        if len(elements) == 1 and elements[0].CurrentIsOffscreen:
            scroll_to(elements[0], module)
        places = []
        for element in elements:
            area = element.CurrentBoundingRectangle
            if area.right > area.left and area.bottom > area.top:
                places.append((round(area.left + (area.right - area.left) * spot["inside"][0]),
                               round(area.top + (area.bottom - area.top) * spot["inside"][1])))
        return places
    except Exception:  # noqa: BLE001
        return []


def scroll_to(element, module):
    pattern = element.GetCurrentPattern(SCROLL_ITEM)
    if pattern:
        pattern.QueryInterface(module.IUIAutomationScrollItemPattern).ScrollIntoView()
        time.sleep(SETTLE_SECS)


def field_in_focus(program: str = "") -> str:
    """PASSWORD, TEXT, or UNKNOWN when the app doesn't say what kind of field it is. A browser
    may say "the page" before it says "a password field in it"."""
    try:
        element = accessibility()[0].GetFocusedElement()
        if element.CurrentIsPassword:
            return PASSWORD
        fields = {EDIT, COMBO_BOX} if program in BROWSERS else {EDIT, COMBO_BOX, DOCUMENT}
        return TEXT if element.CurrentControlType in fields else UNKNOWN
    except Exception:  # noqa: BLE001
        return UNKNOWN


def in_password_field() -> bool:
    return field_in_focus() == PASSWORD


def jarvis_in_front() -> bool:
    process = wintypes.DWORD()
    user32().GetWindowThreadProcessId(user32().GetForegroundWindow(), ctypes.byref(process))
    return process.value == os.getpid()


def pick_spot() -> dict | None:
    """Wait until the user presses Ctrl with the mouse on a spot. None after Esc or too long."""
    deadline = time.monotonic() + PICK_SECS
    while is_down(VK_CONTROL):
        time.sleep(0.02)
    while not is_down(VK_CONTROL):
        if is_down(VK_ESCAPE) or time.monotonic() > deadline:
            return None
        time.sleep(0.02)
    return spot_at(*mouse_position())


def spot_at(x: int, y: int) -> dict:
    with real_pixels():
        window = window_at(x, y)
        found = next((one for one in open_windows() if one[0] == window), None)
        if not found:
            raise CantDo("That isn't in an app's window. Point at something inside an app.")
        _, title, program = found
        if not program:
            raise CantDo("Windows doesn't let me click in that app.")
        left, top, width, height = box(window)
        control = control_at(x, y)
        return {"program": program, "title": app_name(title), "x": x - left, "y": y - top,
                "width": width, "height": height, "maximized": bool(user32().IsZoomed(window)),
                "label": short(control.get("name", "")), **control}


def window_of(spot: dict) -> int:
    """The app's window, the topmost one with the same name if there are several."""
    windows = [(handle, title) for handle, title, program in open_windows()
               if program == spot["program"]]
    if not windows:
        raise NotYet(f"{spot['title']} isn't open.")
    same = [handle for handle, title in windows if app_name(title) == spot["title"]]
    return (same or [windows[0][0]])[0]


def same_size(window: int, spot: dict) -> bool:
    _, _, width, height = box(window)
    return (abs(width - spot["width"]) <= SIZE_TOLERANCE
            and abs(height - spot["height"]) <= SIZE_TOLERANCE)


def go_to(spot: dict, last_try: bool = True) -> tuple[int, int]:
    """Bring the window to the front as it was, and return where the spot is on the screen: where the
    button with its name is, or else the same place as before. NotYet when waiting may help; the old
    place is only used on the last try, because the button may still be loading."""
    api, window = user32(), window_of(spot)
    if not bring_to_front(window):
        raise CantDo(f"Windows didn't let me bring {spot['title']} to the front.")
    with real_pixels():
        if bool(api.IsZoomed(window)) != spot["maximized"]:
            api.ShowWindow(window, SW_MAXIMIZE if spot["maximized"] else SW_RESTORE)
            time.sleep(SETTLE_SECS)
        if not same_size(window, spot) and not spot["maximized"]:
            api.SetWindowPos(window, None, 0, 0, spot["width"], spot["height"], KEEP_PLACE)
            time.sleep(SETTLE_SECS)
        x, y = place_in(window, spot, last_try)
        if window_at(x, y) != window:
            raise NotYet(f"Something covers the spot in {spot['title']}, or it is off the screen.")
        return x, y


def place_in(window: int, spot: dict, last_try: bool) -> tuple[int, int]:
    left, top, _, _ = box(window)
    old_place, fits = (left + spot["x"], top + spot["y"]), same_size(window, spot)
    if not spot.get("name"):
        if fits:
            return old_place
        raise CantDo(f"{spot['title']} has another size than when you chose the spot. "
                     "Choose it again.")
    there = control_at(*old_place) if fits else {}
    if (there.get("name"), there.get("kind")) == (spot["name"], spot["kind"]):
        return old_place
    places = find_control(window, spot)
    if len(places) == 1 or (places and fits):
        return min(places, key=lambda place: abs(place[0] - old_place[0])
                   + abs(place[1] - old_place[1]))
    if fits and last_try:
        return old_place
    if places:
        raise CantDo(f"There are several “{short(spot['name'])}” in {spot['title']}, and its window "
                     "has another size. Choose the spot again.")
    raise NotYet(f"I can't find “{short(spot['name'])}” in {spot['title']}.")


def click(x: int, y: int, button: str = "left"):
    """button: left, right or double."""
    api = user32()
    down, up = MOUSE["right" if button == "right" else "left"]
    with real_pixels():
        api.SetCursorPos(x, y)
        time.sleep(0.06)
        for _ in range(2 if button == "double" else 1):
            api.mouse_event(down, 0, 0, 0, 0)
            api.mouse_event(up, 0, 0, 0, 0)


def key_names(text: str) -> list[str]:
    """ "Control + Shift + N" -> ["ctrl", "shift", "n"], which parse_keys checks."""
    names = [part.strip().lower() for part in re.split(r"\+(?=.)", text.replace(" ", ""))]
    return [OTHER_NAMES.get(name, name) for name in names]


def parse_keys(text: str) -> tuple[list, object]:
    """The keys to hold and the one to press."""
    *held, last = key_names(text)
    if any(name not in MODIFIERS for name in held) or not (last in KEYS or len(last) == 1):
        raise CantDo(f"I don't know the keys “{text}”. Write them like ctrl+s or enter.")
    return [MODIFIERS[name] for name in held], KEYS.get(last, last)


def wait_for_free_keys():
    """Ctrl held down by the user would turn a letter into a shortcut."""
    deadline = time.monotonic() + KEYS_UP_WAIT_SECS
    while any(is_down(key) for key in HELD_KEYS):
        if time.monotonic() > deadline:
            raise CantDo("A key like Ctrl or Shift is held down.")
        time.sleep(0.02)


def press(text: str):
    held, last = parse_keys(text)
    wait_for_free_keys()
    keys = keyboard.Controller()
    with keys.pressed(*held):
        keys.tap(last)


def type_piece(text: str):
    """A line break is Shift+Enter: plain Enter would send the message in a chat app."""
    wait_for_free_keys()
    keys = keyboard.Controller()
    for number, line in enumerate(text.replace("\r\n", "\n").replace("\r", "\n").split("\n")):
        if number:
            with keys.pressed(keyboard.Key.shift):
                keys.tap(keyboard.Key.enter)
        if line:
            keys.type(line)

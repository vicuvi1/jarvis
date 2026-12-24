"""Password managers are black in every picture of the screen that Claude gets.

Only the part of their window that can be seen is painted over: a window on top of it stays. The
list of windows is read before and after the picture, because one may open in between. A password
manager inside a browser (its little pop-up) belongs to the browser's window and isn't covered."""
import ctypes
import os
import sys
from ctypes import wintypes

from PIL import Image, ImageChops, ImageDraw, ImageGrab

PASSWORD_MANAGERS = {"1password", "bitwarden", "keepass", "keepassxc", "lastpass", "dashlane",
                     "enpass", "protonpass", "proton pass", "nordpass", "roboform",
                     "credentialuibroker"}  # the last one is Windows' own password question
THEIRS = "the user's own window"  # while live mode works beside them (plugins/tasks/beside.py)
HIDDEN = PASSWORD_MANAGERS | {THEIRS}
PER_MONITOR_DPI = -4
DWM_FRAME_BOUNDS, DWM_CLOAKED, GWL_EXSTYLE = 9, 14, -20
SEE_THROUGH = 0x20 | 0x80000  # WS_EX_TRANSPARENT, WS_EX_LAYERED
VIRTUAL_SCREEN_LEFT, VIRTUAL_SCREEN_TOP = 76, 77


def grab(bbox=None, all_screens=False, theirs=None) -> Image.Image:
    """PIL's ImageGrab.grab, with password managers painted black. theirs(handle) says which other
    windows are hidden too."""
    if sys.platform != "win32":
        return ImageGrab.grab(bbox=bbox, all_screens=all_screens)
    before = open_windows(theirs)
    picture = ImageGrab.grab(bbox=bbox, all_screens=all_screens)
    user32 = ctypes.windll.user32
    left, top = bbox[:2] if bbox else (0, 0)
    if all_screens and not bbox:
        left, top = in_real_pixels(lambda: (user32.GetSystemMetrics(VIRTUAL_SCREEN_LEFT),
                                            user32.GetSystemMetrics(VIRTUAL_SCREEN_TOP)))
    return blacked_out(picture, [before, open_windows(theirs)], (left, top))


def blacked_out(picture: Image.Image, looks: list, corner=(0, 0)) -> Image.Image:
    """looks: lists of windows as (program, (left, top, right, bottom), whether it hides what is
    behind it), the one in front first. corner: where the picture begins on the screen."""
    if not any(program in HIDDEN for windows in looks for program, _, _ in windows):
        return picture
    secret = Image.new("1", picture.size)
    for windows in looks:
        seen = Image.new("1", picture.size)
        draw = ImageDraw.Draw(seen)
        for program, (left, top, right, bottom), covers in reversed(windows):
            hide = program in HIDDEN
            if (hide or covers) and right > left and bottom > top:
                draw.rectangle((left - corner[0], top - corner[1],
                                right - corner[0] - 1, bottom - corner[1] - 1), fill=int(hide))
        secret = ImageChops.logical_or(secret, seen)
    picture = picture.copy()
    picture.paste(0, mask=secret)
    return picture


def in_real_pixels(read):
    user32 = ctypes.windll.user32
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    before = user32.SetThreadDpiAwarenessContext(PER_MONITOR_DPI)
    try:
        return read()
    finally:
        user32.SetThreadDpiAwarenessContext(before)


def open_windows(theirs=None) -> list[tuple[str, tuple[int, int, int, int], bool]]:
    """(program, box, whether it hides what is behind it) of each window, for blacked_out."""
    from plugins.system.plugin import program_name

    found = []
    for handle, box, style in visible_windows():
        process = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(process))
        if theirs and theirs(handle):
            program = THEIRS
        elif process.value == os.getpid():
            program = "jarvis"
        else:
            program = program_name(ctypes.windll.kernel32, process.value)
        found.append((program, box, not style & SEE_THROUGH))
    return found


def visible_windows() -> list[tuple[int, tuple[int, int, int, int], int]]:
    """(handle, box, style) of every window that can be seen, the one in front first."""
    user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
    found = []

    def look(handle, _):
        cloaked, rect = wintypes.DWORD(), wintypes.RECT()
        dwm.DwmGetWindowAttribute(handle, DWM_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if not user32.IsWindowVisible(handle) or user32.IsIconic(handle) or cloaked.value:
            return True
        if dwm.DwmGetWindowAttribute(handle, DWM_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)):
            user32.GetWindowRect(handle, ctypes.byref(rect))
        found.append((handle, (rect.left, rect.top, rect.right, rect.bottom),
                      user32.GetWindowLongW(handle, GWL_EXSTYLE)))
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(look)
    in_real_pixels(lambda: user32.EnumWindows(callback, 0))
    return found

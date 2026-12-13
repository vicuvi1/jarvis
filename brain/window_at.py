"""Which window a Windows-MCP click or typing would land in, named for the yes card.

Windows-MCP's Click and Type first click at a screen point (loc). The point alone cannot say
where the text goes: once Claude guessed the middle of the screen and the user's to-do list was
typed into a chat app, where each new line pressed Enter. So the yes card names the window at
that point ("Untitled - Notepad (notepad.exe)"), and the bridge checks it is still the same window
right before it runs. Jarvis's own windows are never a target."""
import asyncio
import ctypes
import os
import sys
from ctypes import wintypes

GA_ROOT = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def window_at(x: int, y: int) -> tuple[str, str, int] | None:
    """(title, program, process id) of the top window at this screen point (physical pixels,
    as Windows-MCP gives them), or None."""
    if sys.platform != "win32":
        return None
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.WindowFromPhysicalPoint.restype = wintypes.HWND
    user32.WindowFromPhysicalPoint.argtypes = [wintypes.POINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    handle = user32.WindowFromPhysicalPoint(wintypes.POINT(int(x), int(y)))
    root = user32.GetAncestor(handle, GA_ROOT) if handle else None
    if not root:
        return None
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(root, title, 256)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
    program = ""
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if process:
        path = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
            program = os.path.basename(path.value)
        kernel32.CloseHandle(process)
    return title.value, program, pid.value


def describe(found: tuple[str, str, int] | None) -> str:
    """ "Untitled - Notepad (notepad.exe)", or "" for no window or one of Jarvis's own."""
    if not found or found[2] == os.getpid():
        return ""
    title, program, _ = found
    name = title.strip() or "a window without a title"
    return f"{name} ({program})" if program else name


async def target_window(args: dict) -> str:
    """The yes card's target for Click and Type: the window at loc. Without loc, Windows-MCP
    uses the window in front, which our code can't tie to the request: no target, nothing runs."""
    loc = args.get("loc")
    if not (isinstance(loc, (list, tuple)) and len(loc) == 2):
        return ""
    try:
        x, y = int(loc[0]), int(loc[1])
    except (TypeError, ValueError):
        return ""
    return describe(await asyncio.to_thread(window_at, x, y))

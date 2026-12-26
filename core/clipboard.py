"""The Windows clipboard as text: read it, set it, and see whether it changed."""
import ctypes
import sys
import time

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
GMEM_ZEROINIT = 0x0040
OPEN_TRIES = 5
PRIVATE_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing",
                   "CanIncludeInClipboardHistory", "Clipboard Viewer Ignore")


def _open() -> bool:
    """Another app can hold the clipboard for a moment, so try a few times."""
    for _ in range(OPEN_TRIES):
        if ctypes.windll.user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def clipboard_text() -> str:
    """The copied text, or "" when the clipboard holds no text (or isn't Windows)."""
    if sys.platform != "win32":
        return ""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    if not _open():
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(pointer) if pointer else ""
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def copied_privately() -> bool:
    """Password managers mark what they copy with one of these formats so clipboard
    history tools (Windows' own included) skip it."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    user32.RegisterClipboardFormatW.restype = ctypes.c_uint
    for name in PRIVATE_FORMATS:
        if user32.IsClipboardFormatAvailable(user32.RegisterClipboardFormatW(name)):
            return True
    return False


def set_clipboard_text(text: str, private: bool = False) -> bool:
    """Put text on the clipboard, replacing what was there. False if it didn't work.
    private: with a password manager's marks (a zero in each), for putting back what was
    copied privately."""
    if sys.platform != "win32":
        return False
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    data = ctypes.create_unicode_buffer(text)
    if not _open():
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, ctypes.sizeof(data))
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, data, ctypes.sizeof(data))
        kernel32.GlobalUnlock(handle)
        done = bool(user32.SetClipboardData(CF_UNICODETEXT, handle))
        if private:
            user32.RegisterClipboardFormatW.restype = ctypes.c_uint
            for name in PRIVATE_FORMATS:
                mark = kernel32.GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, 4)
                user32.SetClipboardData(user32.RegisterClipboardFormatW(name), mark)
        return done
    finally:
        user32.CloseClipboard()


def clipboard_changes() -> int:
    """A counter Windows raises every time the clipboard changes."""
    if sys.platform != "win32":
        return 0
    return ctypes.windll.user32.GetClipboardSequenceNumber()

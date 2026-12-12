"""Only one Jarvis at a time (source or exe): a second start shows the open window and exits.

Two copies would share one microphone, both catch Ctrl+1 and announce every timer twice.
A named Windows mutex exists while the first Jarvis runs; the second one sees it.
"""
import ctypes

MUTEX_NAME = "Local\\JarvisVoiceAssistant"
ERROR_ALREADY_EXISTS = 183
SW_SHOW = 5
SW_RESTORE = 9

_mutex = None


def claim() -> bool:
    """True if this is the only Jarvis. Keep the process running to keep the claim."""
    global _mutex
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, MUTEX_NAME)
    return ctypes.windll.kernel32.GetLastError() != ERROR_ALREADY_EXISTS


def show_running_window(title: str = "Jarvis"):
    user32 = ctypes.windll.user32
    window = user32.FindWindowW(None, title)
    if window:
        user32.ShowWindow(window, SW_SHOW)
        user32.ShowWindow(window, SW_RESTORE)
        user32.SetForegroundWindow(window)

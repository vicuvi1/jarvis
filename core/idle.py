"""How long ago the user last touched the PC (keyboard or mouse)."""
import ctypes
import sys


class LastInput(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("time", ctypes.c_uint)]


def seconds_since_input() -> float:
    """Seconds since the last key press or mouse move; 0 when not on Windows."""
    if sys.platform != "win32":
        return 0.0
    ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    info = LastInput(ctypes.sizeof(LastInput), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return since_input(ctypes.windll.kernel32.GetTickCount64(), info.time)


def since_input(now_ms: int, last_input_ms: int) -> float:
    """GetLastInputInfo gives a 32-bit tick count that wraps after 49.7 days; compare it with the
    low 32 bits of the 64-bit tick count, modulo 2**32, so Jarvis never sees a negative idle time."""
    return ((now_ms & 0xFFFFFFFF) - last_input_ms) % 2**32 / 1000

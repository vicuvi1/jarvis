"""How long ago the user last touched the PC (keyboard or mouse)."""
import ctypes
import sys


class LastInput(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint), ("time", ctypes.c_uint)]


def seconds_since_input() -> float:
    """Seconds since the last key press or mouse move; 0 when not on Windows."""
    if sys.platform != "win32":
        return 0.0
    info = LastInput(ctypes.sizeof(LastInput), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return (ctypes.windll.kernel32.GetTickCount() - info.time) / 1000

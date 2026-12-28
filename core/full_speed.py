"""Windows slows a program down when it has no window in sight (to save power). Jarvis is one most of
the day, and answering then takes several times as long: measured on the user's PC on 2026-12-28, hearing
a short sentence took 950 ms in place of 96 ms, and the voice of this PC 1,960 ms in place of 480 ms."""
import ctypes
import sys

from loguru import logger

PROCESS_POWER_THROTTLING = 4
EXECUTION_SPEED, IGNORE_TIMER_RESOLUTION = 1, 4


class PowerThrottling(ctypes.Structure):
    _fields_ = [("version", ctypes.c_ulong), ("control", ctypes.c_ulong), ("state", ctypes.c_ulong)]


def ask_for_full_speed() -> bool:
    """Tells Windows never to slow this program down. False: Windows is too old or said no, and
    everything works as before."""
    if sys.platform != "win32":
        return False
    never = PowerThrottling(1, EXECUTION_SPEED | IGNORE_TIMER_RESOLUTION, 0)
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        done = bool(kernel.SetProcessInformation(ctypes.c_void_p(kernel.GetCurrentProcess()), PROCESS_POWER_THROTTLING,
                                                 ctypes.byref(never), ctypes.sizeof(never)))
    except (OSError, AttributeError):
        done = False
    if not done:
        logger.info("Windows didn't promise full speed; answers may be slower while the window is hidden")
    return done

"""Start Jarvis when you sign in to Windows: a "Jarvis" value under the HKCU Run key."""
import sys

try:
    import winreg
except ImportError:
    winreg = None

from core.paths import PROJECT_DIR

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Jarvis"


def launch_command() -> str:
    """The built Jarvis.exe when running from the build, otherwise pythonw from the .venv."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return f'"{PROJECT_DIR / ".venv" / "Scripts" / "pythonw.exe"}" -m ui.app'


def is_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, NAME)
            return True
    except FileNotFoundError:
        return False


def set_enabled(enabled: bool):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, launch_command())
        elif is_enabled():
            winreg.DeleteValue(key, NAME)

"""Lets the suite run on Linux too (the cloud dev container): Windows-only packages get
stand-ins that the tests replace with fakes anyway. Tests use a temporary keyring on every platform."""
import os
import subprocess
import sys
import types

import keyring
import keyring.backend
import pytest

os.environ["JARVIS_NO_WINDOWS_TASKS"] = "1"

if sys.platform != "win32":

    def _fake_module(name: str, **attributes):
        module = types.ModuleType(name)
        module.__dict__.update(attributes)
        sys.modules.setdefault(name, module)
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, sys.modules[name])

    class _NotOnThisPlatform:
        def __getattr__(self, name):
            raise RuntimeError("Windows only")

    class AudioUtilities:
        @staticmethod
        def GetSpeakers():
            raise RuntimeError("Windows only")

    if not hasattr(subprocess, "CREATE_NO_WINDOW"):
        subprocess.CREATE_NO_WINDOW = 0
    if not hasattr(os, "startfile"):
        def _startfile(path):
            raise RuntimeError("Windows only")

        os.startfile = _startfile

    _fake_module("pycaw")
    _fake_module("pycaw.pycaw", AudioUtilities=AudioUtilities)
    _fake_module("winrt")
    _fake_module("winrt.windows")
    _fake_module("winrt.windows.media")
    _fake_module(
        "winrt.windows.media.control",
        GlobalSystemMediaTransportControlsSessionManager=_NotOnThisPlatform(),
        GlobalSystemMediaTransportControlsSessionPlaybackStatus=_NotOnThisPlatform(),
    )


# What a test tried to do to the real PC and was stopped from doing (see keep_off_the_real_pc).
blocked: list[str] = []
PROGRAMS_BLOCKED = {"powershell", "pwsh", "cmd", "explorer", "taskkill", "chrome", "msedge", "schtasks"}
USER32_BLOCKED = ("SendInput", "mouse_event", "keybd_event", "SetCursorPos", "SetForegroundWindow",
                  "ShowWindow", "SetWindowPos", "PostMessageW", "SendMessageW", "MessageBoxW",
                  "EmptyClipboard", "SetClipboardData", "LockWorkStation")


def _stopped(what: str, answer=None):
    def instead(*args, **kwargs):
        blocked.append(what)
        return answer
    return instead


def keep_off_the_real_pc():
    """The suite runs on the PC somebody is using: no test opens a window, a site or an app,
    presses a key, moves the mouse, makes a sound or touches the music and the speakers. Done
    before any test or plugin is loaded; a test that needs one of these puts its own fake in."""
    import webbrowser

    from pycaw import pycaw
    from pynput import keyboard, mouse
    from winrt.windows.media import control

    webbrowser.open = _stopped("webbrowser.open", False)
    os.startfile = _stopped("os.startfile")

    class NoMusic:
        @staticmethod
        async def request_async():
            return types.SimpleNamespace(get_current_session=lambda: None)

    control.GlobalSystemMediaTransportControlsSessionManager = NoMusic
    if sys.platform != "win32":
        return
    import ctypes
    import winsound

    def no_speakers():
        blocked.append("speakers")
        raise RuntimeError("Tests never touch the real speakers")

    pycaw.AudioUtilities.GetSpeakers = staticmethod(no_speakers)
    pycaw.AudioUtilities.GetAllSessions = staticmethod(list)
    keyboard.Controller._handle = _stopped("keyboard")
    for name in ("_press", "_release", "_scroll"):
        setattr(mouse.Controller, name, _stopped("mouse"))
    mouse.Controller.position = property(lambda self: (0, 0), _stopped("mouse"))
    winsound.PlaySound = _stopped("sound")
    for name in USER32_BLOCKED:
        setattr(ctypes.windll.user32, name, _stopped(name, 0))
    ctypes.windll.powrprof.SetSuspendState = _stopped("SetSuspendState", 0)
    real_popen = subprocess.Popen

    class Popen(real_popen):
        def __init__(self, args, *more, **options):
            program = args if isinstance(args, str) else str(args[0])
            name = os.path.basename(program.split()[0]).lower().removesuffix(".exe")
            if name in PROGRAMS_BLOCKED or options.get("shell"):
                blocked.append(f"program {name}")
                raise FileNotFoundError(f"Tests never start {name}")
            super().__init__(args, *more, **options)

    subprocess.Popen = Popen
    real_run = subprocess.run

    def run(args, *more, **options):
        """The system plugin lists the Start menu when it loads: an empty one, without starting
        PowerShell."""
        if "Get-StartApps" in str(args):
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        return real_run(args, *more, **options)

    subprocess.run = run


keep_off_the_real_pc()


def pytest_collection_modifyitems(items):
    if sys.platform == "win32":
        return
    windows_only = pytest.mark.skip(reason="uses the Windows API")
    for item in items:
        if "windows_only" in item.keywords:
            item.add_marker(windows_only)


class MemoryKeyring(keyring.backend.KeyringBackend):
    """Test credentials stay in memory and never reach the real user account."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.passwords = {}

    def get_password(self, service, username):
        return self.passwords.get((service, username))

    def set_password(self, service, username, password):
        self.passwords[(service, username)] = password

    def delete_password(self, service, username):
        self.passwords.pop((service, username), None)


@pytest.fixture(autouse=True)
def isolated_keyring():
    keyring.set_keyring(MemoryKeyring())


@pytest.fixture(autouse=True)
def nothing_reaches_the_pc():
    """A test that tried to touch the real PC fails, and says what it tried."""
    blocked.clear()
    yield
    assert not blocked, f"This test needs a fake for: {sorted(set(blocked))}"

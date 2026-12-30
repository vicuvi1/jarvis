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
    _fake_module("comtypes", CoInitialize=lambda: None)  # voice/ducking.py calls it in its own thread
    _fake_module("winrt")
    _fake_module("winrt.windows")
    _fake_module("winrt.windows.media")
    _fake_module(
        "winrt.windows.media.control",
        GlobalSystemMediaTransportControlsSessionManager=_NotOnThisPlatform(),
        GlobalSystemMediaTransportControlsSessionPlaybackStatus=types.SimpleNamespace(
            CLOSED=0, OPENED=1, CHANGING=2, STOPPED=3, PLAYING=4, PAUSED=5),
    )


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
def nothing_opens_on_the_desktop(monkeypatch):
    """Tests never open files or apps for real. One that checks what was opened puts its own here."""
    monkeypatch.setattr(os, "startfile", lambda *args: None, raising=False)


@pytest.fixture(autouse=True)
def this_pc_stays_as_it_is(request, monkeypatch):
    """Closing a window and locking the PC need no yes, so a test that says "Close Notepad" would do
    it to the real desktop: here no window is open, nothing can be closed and nothing locks."""
    if sys.platform != "win32" or "needs_hardware" in request.keywords:
        return
    import ctypes

    for name in ("EnumWindows", "PostMessageW", "LockWorkStation"):
        monkeypatch.setattr(ctypes.windll.user32, name, lambda *args: 1)


@pytest.fixture(autouse=True)
def growth_changes_stay_in_the_test(tmp_path, monkeypatch):
    """Growth's versions folder, the lock it shares with the updater and what the start-up check found
    are the test's own, never this PC's."""
    from core import change_lock, growth_start
    from plugins.growth import center

    monkeypatch.setattr(center, "FOLDER", tmp_path / "growth-data")
    monkeypatch.setattr(change_lock, "folder", lambda: tmp_path / "growth-data" / "versions")
    growth_start.forget()
    yield
    growth_start.forget()


@pytest.fixture(autouse=True)
def cartesias_count_stays_in_the_test(tmp_path, monkeypatch):
    """The count of Cartesia's free credits is a file: never this PC's own."""
    monkeypatch.setattr("voice.cartesia.FILE", tmp_path / "cartesia.json")


@pytest.fixture(autouse=True)
def nothing_is_full_screen(monkeypatch):
    """What fills this PC's real screen (a game, a video) never decides a test."""
    monkeypatch.setattr("core.alerts.full_screen", lambda: False)
    monkeypatch.setattr("ui.mini.full_screen_in_front", lambda: False)


LOCAL_HOSTS = ("127.", "::1", "localhost", "0.0.0.0")


def local_address(address) -> bool:
    if isinstance(address, (str, bytes)):
        return True
    host = str(address[0]) if address else ""
    return host.startswith(LOCAL_HOSTS) or host == ""


class NetworkUsed(RuntimeError):
    """A test tried to reach the internet. Use a stand-in, or mark the test `network`."""


@pytest.fixture(autouse=True)
def no_internet(request, monkeypatch):
    """Tests never reach the internet: only this PC's own addresses. A test that really needs
    the network is marked `network` (and doesn't run in CI)."""
    if "network" in request.keywords:
        return
    import socket

    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def refuse(address):
        if not local_address(address):
            raise NetworkUsed(f"{request.node.nodeid} tried to reach {address}")

    def connect(sock, address):
        refuse(address)
        return real_connect(sock, address)

    def connect_ex(sock, address):
        refuse(address)
        return real_connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    if sys.platform == "win32":
        from asyncio import windows_events

        real_proactor = windows_events.IocpProactor.connect

        def proactor_connect(proactor, conn, address):
            refuse(address)
            return real_proactor(proactor, conn, address)

        monkeypatch.setattr(windows_events.IocpProactor, "connect", proactor_connect)


@pytest.fixture(autouse=True)
def no_tailscale(monkeypatch):
    """The phone app never finds this PC's real Tailscale, so tests open no server and ask for no certificate."""
    monkeypatch.setattr("plugins.companion.connect.find_tailscale", lambda: None)

"""Lets the suite run on Linux too (the cloud dev container): Windows-only packages get
stand-ins that the tests replace with fakes anyway. On Windows nothing here changes."""
import os
import subprocess
import sys
import types

import keyring
import keyring.backend
import pytest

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


def pytest_collection_modifyitems(items):
    if sys.platform == "win32":
        return
    windows_only = pytest.mark.skip(reason="uses the Windows API")
    for item in items:
        if "windows_only" in item.keywords:
            item.add_marker(windows_only)


class MemoryKeyring(keyring.backend.KeyringBackend):
    """In-memory keyring for systems without one (the Linux container has no Secret Service)."""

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


if sys.platform != "win32":
    keyring.set_keyring(MemoryKeyring())

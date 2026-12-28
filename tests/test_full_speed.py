"""Windows slows hidden programs down; Jarvis asks it not to (core/full_speed.py), and the speech model
doesn't take the processor from the voice (voice/parakeet.py)."""
import ctypes
import inspect
import sys

import pytest

from core import full_speed, hub
from ui import app
from voice import parakeet


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_windows_promises_full_speed():
    assert full_speed.ask_for_full_speed()
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    now = full_speed.PowerThrottling(1, 0, 0)
    assert kernel.GetProcessInformation(ctypes.c_void_p(kernel.GetCurrentProcess()), full_speed.PROCESS_POWER_THROTTLING,
                                        ctypes.byref(now), ctypes.sizeof(now))
    assert now.control & full_speed.EXECUTION_SPEED and not now.state & full_speed.EXECUTION_SPEED


def test_a_windows_that_says_no_changes_nothing(monkeypatch):
    def no(*_args, **_options):
        raise OSError("too old")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "WinDLL", no, raising=False)
    assert full_speed.ask_for_full_speed() is False


def test_the_app_and_the_hub_both_ask_for_it():
    for start in (app.main, hub.main):
        assert "ask_for_full_speed()" in inspect.getsource(start)


def test_idle_threads_of_the_speech_model_sleep(monkeypatch):
    monkeypatch.setattr(parakeet.os, "cpu_count", lambda: 24)
    options = parakeet.thread_options()
    assert options.intra_op_num_threads == parakeet.MOST_THREADS
    assert options.get_session_config_entry("session.intra_op.allow_spinning") == "0"
    monkeypatch.setattr(parakeet.os, "cpu_count", lambda: 4)
    assert parakeet.thread_options().intra_op_num_threads == 2

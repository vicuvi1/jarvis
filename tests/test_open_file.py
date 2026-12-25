"""Opening a finished file: Windows can take forever, Jarvis doesn't."""
import threading
import time

import matplotlib.font_manager  # noqa: F401  on Linux it runs fc-list, which the jarvis fixture replaces
import pytest

from core import open_file as opening
from tests.test_first_plugins import jarvis  # noqa: F401

CHART = {"title": "Sales", "kind": "bar", "labels": ["a"], "series": [{"values": [1]}]}


@pytest.fixture
def stuck_windows(monkeypatch):
    """os.startfile doesn't come back until the test is over."""
    over = threading.Event()
    monkeypatch.setattr("os.startfile", lambda path: over.wait(30), raising=False)
    monkeypatch.setattr(opening, "WAIT_SECS", 0.1)
    yield
    over.set()


async def test_a_chart_is_ready_even_when_windows_hangs(jarvis, tmp_path, monkeypatch, stuck_windows):  # noqa: F811
    plugin = jarvis.manager.plugins["documents"].plugin
    monkeypatch.setattr(plugin, "folder", lambda: tmp_path / "made")
    started = time.monotonic()
    result = await plugin.make_chart(CHART)
    assert time.monotonic() - started < 20
    assert not result.is_error and result.receipt["verified"]
    assert "Windows is still opening it" in result.content and "and opened it" not in result.content


async def test_it_says_when_windows_opened_it_or_cant(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("os.startfile", opened.append, raising=False)
    assert await opening.open_file(tmp_path / "a.png") is True
    assert opened == [tmp_path / "a.png"]

    def refuse(path):
        raise OSError("no app for this")

    monkeypatch.setattr("os.startfile", refuse, raising=False)
    with pytest.raises(OSError, match="no app"):
        await opening.open_file(tmp_path / "a.png")

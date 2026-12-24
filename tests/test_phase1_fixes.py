"""Tests for Phase 1 fixes: media player backoff."""
from types import SimpleNamespace
from unittest.mock import Mock

from ui.app import JarvisApp


def test_player_backs_off_after_timeout():
    app = object.__new__(JarvisApp)
    media = SimpleNamespace(playing=Mock(return_value="coro"))
    engine = SimpleNamespace(run=Mock(side_effect=TimeoutError()))
    app.plugin = lambda name: media if name == "media" else None
    app.engine = engine

    assert app.player() is None
    assert engine.run.call_count == 1
    # Immediately calling player() again skips WinRT during the 30 s backoff window.
    assert app.player() is None
    assert engine.run.call_count == 1

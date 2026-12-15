"""Tests for Phase 1 fixes: media player backoff and orb.js resting pause."""
from pathlib import Path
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


def test_orb_pauses_when_resting():
    src = Path("ui/web/orb.js").read_text(encoding="utf-8")
    paused = src[src.index(" paused="):src.index(";", src.index(" paused="))]
    assert '(body.classList.contains("resting") && body.dataset.state==="idle"' in paused
    assert '!body.classList.contains("job-running")' in paused

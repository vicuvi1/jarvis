"""Tests for Phase 7: SQLite backup zip, global Stop/Mute hotkey, and meeting loopback mixing."""
import sqlite3
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from core.backup import export_backup
from plugins.meetings.plugin import mix_loopback
from ui.app import JarvisApp


def test_export_backup_zips_sqlite_dbs_and_skips_recordings(tmp_path):
    data = tmp_path / "data"
    (data / "plugins").mkdir(parents=True)
    (data / "recordings").mkdir()
    (data / "recordings" / "turn1.wav").write_bytes(b"RIFF")
    with sqlite3.connect(data / "jarvis.db") as con:
        con.execute("CREATE TABLE t (x TEXT)")
        con.execute("INSERT INTO t VALUES ('hello')")
    with sqlite3.connect(data / "plugins" / "memory.db") as con:
        con.execute("CREATE TABLE m (fact TEXT)")
        con.execute("INSERT INTO m VALUES ('sister is Ana')")

    archive = export_backup(data, tmp_path / "backups")
    assert archive.exists() and archive.suffix == ".zip"
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        assert names == {"jarvis.db", "plugins/memory.db"}


def test_stop_or_mute_stops_when_busy_and_mutes_when_idle():
    app = object.__new__(JarvisApp)
    app.engine = SimpleNamespace(status="speaking", send_text=Mock())
    app.toggle_mute = Mock()

    app.stop_or_mute()
    app.engine.send_text.assert_called_once_with("stop")
    app.toggle_mute.assert_not_called()

    app.engine.status = "idle"
    app.stop_or_mute()
    app.toggle_mute.assert_called_once()


def test_mix_loopback_resamples_stereo_and_clips_safely():
    mic = np.full(1600, 1000, dtype=np.int16).tobytes()
    loop = np.full(4800 * 2, 500, dtype=np.int16).tobytes()
    mixed = np.frombuffer(mix_loopback(mic, loop, 48000, 2), dtype=np.int16)
    assert len(mixed) == 1600
    assert int(mixed.mean()) == 1500

"""Closing a database waits for a query another thread is in the middle of (it used to crash Python)."""
import sqlite3
import threading

import pytest

from core.db import open_shared


def test_close_waits_for_a_running_query(tmp_path):
    db = open_shared(tmp_path / "jarvis.db")
    closing = threading.Thread(target=db.close)
    with db.lock:
        closing.start()
        closing.join(0.1)
        assert closing.is_alive()
    closing.join(5)
    assert not closing.is_alive()
    with pytest.raises(sqlite3.ProgrammingError):
        db.execute("SELECT 1")

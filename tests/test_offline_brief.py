import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
from docx import Document

from ui.offline_brief import Brief


def run(brief, fail=False):
    brief.command("start", fail=fail)
    for _ in range(8):
        state = brief.command("step")
    return state


@pytest.mark.parametrize("stop_after", range(9))
def test_offline_brief_restart_at_every_step(tmp_path, stop_after):
    b = Brief(tmp_path, lambda: datetime(2026, 12, 14, 9))
    b.command("start")
    b.command("ask", "Skip university")
    for _ in range(stop_after):
        b.command("step")
    recovered = Brief(tmp_path)
    assert recovered.job == b.job and recovered.read == b.read and not recovered.include
    for _ in range(9):
        s = recovered.command("step")
    assert s["status"] == "done" and len(s["sources"]) == 2
    assert s["reminder"] == "2026-12-14T16:00"
    assert list(tmp_path.glob("*.docx")) == [Path(s["file"])]
    with closing(sqlite3.connect(b.database)) as db:
        assert db.execute("SELECT count(*) FROM reminders").fetchone()[0] == 1


def test_offline_brief_crash_after_document_before_commit(tmp_path):
    b = Brief(tmp_path)
    b.command("start")
    for _ in range(6):
        b.command("step")
    with closing(sqlite3.connect(b.database)) as db:
        b.advance(db)  # file published, no checkpoint saved
    original = b.path.read_bytes()
    recovered = Brief(tmp_path)
    assert recovered.command("step")["file"] == str(b.path)
    assert recovered.command("step")["status"] == "done"
    assert b.path.read_bytes() == original
    assert len(list(tmp_path.glob("*.docx"))) == 1


def test_offline_brief_restart_retry_and_stale_window(tmp_path):
    b = Brief(tmp_path)
    state = run(b, fail=True)
    recovered = Brief(tmp_path)
    assert recovered.status == "partial"
    assert recovered.command("retry")["file"] == state["file"]
    assert recovered.command("state")["status"] == "done"
    recovered.command("start")
    assert b.command("stop")["status"] == "running"
    assert recovered.command("stop")["status"] == "cancelled"
    assert Brief(tmp_path).command("step")["status"] == "cancelled"


def test_offline_brief_recheck_after_completion(tmp_path):
    b = Brief(tmp_path)
    state = run(b)
    file = Path(state["file"])
    file.write_bytes(b"user edit")
    s = Brief(tmp_path).command("state")
    assert s["status"] == "failed" and not s["file"]
    assert file.read_bytes() == b"user edit"


def test_offline_brief(tmp_path):
    b = Brief(tmp_path, lambda: datetime(2026, 12, 14, 9))
    s = run(b)
    assert s["status"] == "done" and s["reminder"] == "2026-12-14T16:00"
    assert (s["read"], s["count"]) == (18, 17)
    assert [m["id"] for m in s["sources"]] == ["M04", "M02", "M03"]
    text = "\n".join(p.text for p in Document(s["file"]).paragraphs)
    assert "M01" not in text and "M04" in text and "Enrollment" in text


def test_offline_brief_scope_and_interrupt(tmp_path):
    b = Brief(tmp_path, lambda: datetime(2026, 12, 14, 16))
    b.command("start")
    b.command("step")
    assert not b.command("ask", "Exclude university")["include"]
    assert "16:00" in b.command("ask", "What time is it?")["reply"]
    assert b.command("ask", "Include university messages")["read"] == 3
    assert b.include
    b.command("stop")
    assert b.command("step")["status"] == "cancelled"
    assert not b.path and not b.queue
    assert run(b)["reminder"] == "2026-12-15T16:00"


@pytest.mark.parametrize("corrupt", [True, False])
def test_offline_brief_retry(tmp_path, corrupt):
    b = Brief(tmp_path)
    s = run(b, fail=True)
    assert s["status"] == "partial" and not b.queue
    file = Path(s["file"])
    original = file.read_bytes()
    if corrupt:
        file.write_bytes(b"bad")
    result = b.command("retry")
    assert list(tmp_path.glob("*.docx")) == [file]
    if corrupt:
        assert result["status"] == "failed" and not b.queue
    else:
        assert result["status"] == "done" and file.read_bytes() == original
        b.command("retry")
        assert b.queue == {"review": s["due"]}

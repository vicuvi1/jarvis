"""Roadmap phase 8: backups and restore, trimming, schema versions, the idle timer past 49.7 days,
loop health and the health report."""
import asyncio
import sqlite3
import time
import zipfile

import pytest

from core.actions import Actions
from core.backup import Housekeeping, make_backup, prune, restore, trim
from core.db import connect
from core.health import markdown, report, worries
from core.idle import since_input
from core.loops import keep_running, loop_health, ticks
from core.migrations import add_column, migrate, version
from core.settings import Settings


class Plain(dict):
    def get(self, key, default=None):
        return super().get(key, default)

    def set(self, key, value):
        self[key] = value


def data(tmp_path):
    db = connect(tmp_path / "data" / "jarvis.db")
    plugins = tmp_path / "data" / "plugins"
    plugins.mkdir()
    store = sqlite3.connect(plugins / "notes.db")
    store.execute("CREATE TABLE notes (text TEXT)")
    store.execute("INSERT INTO notes VALUES ('buy milk')")
    store.commit()
    store.close()
    return db, plugins


def test_a_backup_brings_back_history_and_settings(tmp_path):
    db, plugins = data(tmp_path)
    Settings(db).set("city", "Cluj")
    db.execute("INSERT INTO history (ts, role, text) VALUES (?, 'user', 'remember the dentist')", (time.time(),))
    made = make_backup(db, plugins, tmp_path / "backups")
    with zipfile.ZipFile(made) as archive:
        assert sorted(archive.namelist()) == ["jarvis.db", "plugins/notes.db"]
    Settings(db).set("city", "Paris")
    db.execute("DELETE FROM history")
    db.close()
    aside = restore(made, tmp_path / "data")
    assert (aside / "jarvis.db").exists()
    back = connect(tmp_path / "data" / "jarvis.db")
    assert Settings(back).get("city") == "Cluj"
    assert back.execute("SELECT text FROM history").fetchone()[0] == "remember the dentist"
    notes = sqlite3.connect(tmp_path / "data" / "plugins" / "notes.db")
    assert notes.execute("SELECT text FROM notes").fetchone()[0] == "buy milk"
    notes.close()
    back.close()


def test_only_the_newest_backups_are_kept(tmp_path):
    db, plugins = data(tmp_path)
    folder = tmp_path / "backups"
    for day in range(5):
        make_backup(db, plugins, folder, keep=3, now=time.time() - (5 - day) * 86400)
    assert len(list(folder.glob("*.zip"))) == 3
    prune(folder, 1)
    assert len(list(folder.glob("*.zip"))) == 1


def test_a_second_folder_gets_a_copy(tmp_path):
    db, plugins = data(tmp_path)
    made = make_backup(db, plugins, tmp_path / "a", second=tmp_path / "drive")
    assert (tmp_path / "drive" / made.name).is_file()


def test_restore_refuses_a_zip_that_isnt_a_backup(tmp_path):
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("photo.jpg", b"x")
    (tmp_path / "data").mkdir()
    with pytest.raises(ValueError):
        restore(other, tmp_path / "data")


def test_a_damaged_backup_changes_nothing(tmp_path):
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "jarvis.db").write_bytes(b"mine")
    backup = tmp_path / "backup.zip"
    with zipfile.ZipFile(backup, "w") as archive:
        archive.writestr("jarvis.db", b"old")
        archive.writestr("plugins/notes.db", b"all my notes")
    backup.write_bytes(backup.read_bytes().replace(b"all my notes", b"all my n0tes"))
    with pytest.raises(ValueError, match="damaged"):
        restore(backup, folder)
    assert [path.name for path in folder.iterdir()] == ["jarvis.db"]
    assert (folder / "jarvis.db").read_bytes() == b"mine"


def test_trimming_keeps_the_history_and_new_rows(tmp_path):
    db, _ = data(tmp_path)
    old, new = time.time() - 100 * 86400, time.time()
    for ts in (old, new):
        db.execute("INSERT INTO turns (ts, heard) VALUES (?, 'x')", (ts,))
        db.execute("INSERT INTO history (ts, role, text) VALUES (?, 'user', 'x')", (ts,))
        db.execute("INSERT INTO usage (ts, source, model) VALUES (?, 'voice', 'm')", (ts,))
    removed = trim(db, Plain(keep_talk_log_days=90, keep_usage_days=365))
    assert removed["turns"] == 1 and removed["usage"] == 0
    assert db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 2
    assert trim(db, Plain(keep_talk_log_days=0, keep_usage_days=0)) == {}


async def test_housekeeping_waits_until_the_pc_is_idle(tmp_path):
    db, plugins = data(tmp_path)
    settings = Plain(backups_on=True, backup_folder=str(tmp_path / "b"), keep_talk_log_days=90)
    marks = Plain()
    busy = Housekeeping(db, settings, plugins, marks, idle_secs=lambda: 10)
    await busy.step()
    assert not marks and not (tmp_path / "b").exists()
    idle = Housekeeping(db, settings, plugins, marks, idle_secs=lambda: 900)
    await idle.step()
    assert marks["last_trim"] and marks["last_vacuum"] and list((tmp_path / "b").glob("*.zip"))
    await idle.step()
    assert len(list((tmp_path / "b").glob("*.zip"))) == 1


def test_schema_steps_run_once_in_order(tmp_path):
    db = sqlite3.connect(tmp_path / "x.db", isolation_level=None)
    db.execute("CREATE TABLE things (id INTEGER)")
    ran = []
    steps = [lambda d: ran.append(1), lambda d: add_column(d, "things", "name", "TEXT")]
    assert migrate(db, "test", steps) == 2
    assert migrate(db, "test", steps) == 2
    steps.append(lambda d: ran.append(3))
    migrate(db, "test", steps)
    assert ran == [1, 3] and version(db, "test") == 3
    add_column(db, "things", "name", "TEXT")


def test_an_old_database_catches_up(tmp_path):
    old = sqlite3.connect(tmp_path / "jarvis.db", isolation_level=None)
    old.execute("CREATE TABLE usage (id INTEGER PRIMARY KEY, ts REAL, source TEXT, model TEXT, "
                "tokens_in INTEGER, tokens_out INTEGER, cache_read INTEGER, cache_write INTEGER)")
    old.close()
    db = connect(tmp_path / "jarvis.db")
    assert {"provider", "dollars"} <= {row[1] for row in db.execute("PRAGMA table_info(usage)")}
    assert version(db, "core") >= 4
    assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_idle_time_survives_the_49_day_wrap():
    assert since_input(5000, 2000) == 3.0
    wrapped_now = 2**32 * 3 + 1000
    assert since_input(wrapped_now, 2**32 - 1000) == 2.0


async def test_a_dead_loop_shows_within_one_tick():
    async def broken():
        raise RuntimeError("boom")

    task = asyncio.create_task(keep_running("test-loop", broken, 0.01))
    await asyncio.sleep(0.05)
    row = next(row for row in loop_health() if row["name"] == "test-loop")
    assert row["alive"] and row["errors"] >= 1 and "boom" in row["last_error"]
    task.cancel()
    await asyncio.sleep(0)
    row = next(row for row in loop_health() if row["name"] == "test-loop")
    assert not row["alive"]
    ticks.pop("test-loop")


def test_the_health_report_says_what_needs_a_look(tmp_path):
    db, plugins = data(tmp_path)
    log = tmp_path / "jarvis.log"
    now = time.time()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 60))
    log.write_text(f"{stamp}.123 | ERROR    | voice.engine:x:1 - The pipeline broke\n"
                   f"{stamp}.124 | INFO     | fine\n", encoding="utf-8")
    Actions(db)
    db.execute("INSERT INTO actions (key, tool, state, started) VALUES ('k', 'google__gmail_send', 'unknown', ?)", (now,))
    found = report(db, Plain(backups_on=True, backup_folder=str(tmp_path / "none")), db_path=tmp_path / "data" / "jarvis.db",
                   plugin_dir=plugins, log_file=log, approvals=[{"summary": "Send it", "source": "job"}],
                   plugins=[("weather", "loaded", ""), ("google", "error", "token expired")], problems=[], now=now)
    said = worries(found, now)
    assert any("gmail_send" in item for item in said)
    assert any("token expired" in item for item in said)
    assert "No backup in the last two days." in said
    assert found["errors_24h"] == 1 and "pipeline broke" in found["last_errors"][0]
    text = markdown(found, now)
    assert text.split("\n---\n")[0].startswith(f"{len(said)} things need a look")
    assert "| Waiting for your yes | 1 |" in text


async def test_the_housekeeping_plugin_answers(jarvis):  # noqa: F811
    reply = await jarvis.router.answer("How is Jarvis doing?")
    assert "| Background loops |" in str(reply)


from tests.test_first_plugins import jarvis  # noqa: F401

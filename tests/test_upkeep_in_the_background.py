"""The daily upkeep runs beside a conversation (nobody at the keyboard isn't nobody talking), and an
action whose job was cancelled still ends in the journal."""
import asyncio
import threading
import time
import zipfile

import pytest

from core.actions import Actions
from core.backup import Housekeeping, copy_database, make_backup
from core.db import connect
from core.plugin import ToolResult


class Plain(dict):
    def set(self, key, value):
        self[key] = value


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "data" / "jarvis.db")
    (tmp_path / "data" / "plugins").mkdir()
    yield db
    db.close()


def keeper(db, tmp_path, folder) -> Housekeeping:
    settings = Plain(backups_on=True, backup_folder=str(folder), keep_talk_log_days=90)
    return Housekeeping(db, settings, tmp_path / "data" / "plugins", Plain(), idle_secs=lambda: 900)


def test_a_backup_never_keeps_an_answer_waiting(db, tmp_path):
    lock, copied_meanwhile = db.lock, []

    class Watched:
        """The lock every query waits for, and whether the copy was made while it was held."""

        def __enter__(self):
            lock.acquire()

        def __exit__(self, *error):
            copied_meanwhile.append((tmp_path / "copy.db").exists())
            lock.release()

    db.lock = Watched()
    copy_database(db, tmp_path / "copy.db")
    db.lock = lock
    assert (tmp_path / "copy.db").exists() and copied_meanwhile and not any(copied_meanwhile)


async def test_trimming_and_vacuum_run_off_the_event_loop(db, tmp_path):
    here, seen = threading.get_ident(), []
    db.set_trace_callback(lambda sql: seen.append((sql.split()[0], threading.get_ident())))
    await keeper(db, tmp_path, tmp_path / "backups").step()
    db.set_trace_callback(None)
    heavy = [where for what, where in seen if what in ("DELETE", "VACUUM")]
    assert len(heavy) > 1 and here not in heavy


async def test_a_backup_folder_that_is_away_doesnt_stop_the_rest(db, tmp_path):
    (tmp_path / "file").write_text("no folder")
    upkeep = keeper(db, tmp_path, tmp_path / "file" / "backups")
    with pytest.raises(OSError):
        await upkeep.step()
    assert upkeep.marks["last_trim"] and upkeep.marks["last_vacuum"]


def test_the_search_indexes_stay_out_of_the_backups(db, tmp_path):
    plugins = tmp_path / "data" / "plugins"
    for name in ("files", "knowledge", "memory"):
        connect(plugins / f"{name}.db").close()
    with zipfile.ZipFile(make_backup(db, plugins, tmp_path / "backups")) as archive:
        assert sorted(archive.namelist()) == ["jarvis.db", "plugins/memory.db"]


async def test_a_cancelled_jobs_action_is_in_the_journal_as_it_ended(db):
    actions, go_on, sent = Actions(db), asyncio.Event(), []

    async def send():
        await go_on.wait()
        sent.append(time.time())
        return ToolResult("Sent.", receipt={"detail": "email to Ana", "verified": True})

    job = asyncio.create_task(actions.run_once("key", "google__gmail_send", {}, send, origin="job"))
    await asyncio.sleep(0.01)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    go_on.set()
    await asyncio.sleep(0.05)
    assert sent and actions.state("key")[0] == "done"
    again = await actions.run_once("key", "google__gmail_send", {}, send, origin="job")
    assert again.content == "Already done earlier: email to Ana." and len(sent) == 1

"""The one database connection is used from several threads at once (window, voice engine,
plugin threads). On 2026-12-14 that made the engine's start fail with "bad parameter or other
API misuse" when two threads read a setting at the same moment."""
import threading

from core.db import connect
from core.settings import Settings


def read_from_threads(settings: Settings, threads: int = 8, reads: int = 2000) -> list[str]:
    problems = []

    def work(number: int):
        try:
            for _ in range(reads):
                if settings.get(f"key{number}") != number:
                    problems.append("wrong value")
                    return
        except Exception as error:  # noqa: BLE001 - any error in a thread is a failure here
            problems.append(repr(error))

    workers = [threading.Thread(target=work, args=(number,)) for number in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    return problems


def test_settings_can_be_read_from_many_threads_at_once(tmp_path):
    settings = Settings(connect(tmp_path / "jarvis.db"))
    for number in range(8):
        settings.set(f"key{number}", number)
    assert read_from_threads(settings) == []


def test_query_results_work_like_a_cursor(tmp_path):
    db = connect(tmp_path / "jarvis.db")
    db.execute("CREATE TABLE things (name TEXT)")
    added = db.execute("INSERT INTO things VALUES ('a')")
    db.executemany("INSERT INTO things VALUES (?)", [("b",), ("c",)])
    assert added.lastrowid == 1
    assert db.execute("SELECT name FROM things ORDER BY name").fetchone() == ("a",)
    assert db.execute("SELECT name FROM things ORDER BY name").fetchall() == [("a",), ("b",), ("c",)]
    assert [name for (name,) in db.execute("SELECT name FROM things ORDER BY name")] == ["a", "b", "c"]
    assert db.execute("SELECT name FROM things WHERE name = 'z'").fetchone() is None
    assert db.execute("DELETE FROM things WHERE name != 'a'").rowcount == 2


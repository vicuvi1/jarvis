"""Phase 13: release smoke checks on temporary profiles with fakes only.

The old profiles in tests/fixtures/old_profiles were made by the older builds' own code
(core/db.py of 559cf3e, phase 01, and of 829a855, just before phase 08) with synthetic rows.
They must start with today's code, migrate once, keep every row, and give the same schema as a
fresh profile. No real profile, account, microphone or network is used."""
import sqlite3
import warnings
from importlib.metadata import version
from pathlib import Path

import pytest

from core.db import CORE_STEPS, connect
from tests.test_desktop_app import make_app
from tests.test_retention import SOUND, wav_names

OLD = Path(__file__).resolve().parent / "fixtures" / "old_profiles"
PROFILES = ["core-559.sql", "core-829.sql"]
NEW_COLUMNS = {"turns": {"text_kept", "speech_chunking", "answer_ms", "route"},
               "tool_calls": {"reason"}, "performance": {"turn_id", "total_basis"}}


def old_profile(folder: Path, name: str) -> Path:
    path = folder / "jarvis.db"
    raw = sqlite3.connect(path)
    raw.executescript((OLD / name).read_text(encoding="utf-8"))
    raw.close()
    return path


def counts(db) -> dict:
    tables = [row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'history_index%' "
        "AND name != 'schema_version'")]
    return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}


def columns(db) -> dict:
    tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    return {table: {row[1] for row in db.execute(f"PRAGMA table_info({table})")} for table in tables}


def schema(db) -> list:
    return sorted(row for row in db.execute("SELECT type, name, sql FROM sqlite_master"))


@pytest.mark.parametrize("name", PROFILES)
def test_an_old_profile_migrates_once_and_keeps_every_row(tmp_path, name):
    path = old_profile(tmp_path, name)
    raw = sqlite3.connect(path)
    before, history = counts(raw), raw.execute("SELECT id, role, text FROM history").fetchall()
    settings = raw.execute("SELECT key, value FROM settings ORDER BY key").fetchall()
    raw.close()

    db = connect(path)
    assert db.execute("SELECT version FROM schema_version WHERE component='core'").fetchone()[0] == len(CORE_STEPS)
    for table, wanted in NEW_COLUMNS.items():
        assert wanted <= columns(db)[table]
    after = counts(db)
    assert {table: after[table] for table in before} == before
    assert db.execute("SELECT id, role, text FROM history").fetchall() == history
    assert db.execute("SELECT key, value FROM settings ORDER BY key").fetchall() == settings
    assert db.execute("SELECT rowid FROM history_index WHERE history_index MATCH 'question'").fetchall() == [(1,)]
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    first_schema, first_counts = schema(db), counts(db)
    db.close()

    again = connect(path)
    assert schema(again) == first_schema and counts(again) == first_counts
    again.close()


@pytest.mark.parametrize("name", PROFILES)
def test_a_migrated_old_profile_has_the_same_tables_and_columns_as_a_fresh_one(tmp_path, name):
    migrated = connect(old_profile(tmp_path, name))
    (tmp_path / "fresh").mkdir()
    fresh = connect(tmp_path / "fresh" / "jarvis.db")
    assert columns(migrated) == columns(fresh)


def start(tmp_path, monkeypatch, wavs=0):
    import ui.app
    from core.turns import save_recording

    folder = tmp_path / "recordings"
    for turn_id in range(1, wavs + 1):
        save_recording(folder, turn_id, SOUND, 16000)
    monkeypatch.setattr(ui.app, "RECORDINGS_DIR", folder)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ui.app, "env_var", lambda name: None)
    return make_app(tmp_path, monkeypatch), folder


def test_an_upgraded_profile_starts_keeps_its_data_and_restarts_the_same(tmp_path, monkeypatch):
    old_profile(tmp_path, "core-829.sql")
    app, folder = start(tmp_path, monkeypatch, wavs=2)
    assert app.settings.get("language") == "en"
    assert app.settings.get("keep_recordings") is True
    assert app.talk_log()["recordings_asked"] is False
    assert app.settings.get("keep_history") is True and app.settings.get("speech_chunking") == "first_clause"
    assert wav_names(folder) == ["1.wav", "2.wav"]
    state = app.initial_state()
    assert state["settings"]["language"] == "en" and state["private"] is False
    app.db.close()

    restarted, _ = start(tmp_path, monkeypatch)
    assert restarted.settings.get("keep_recordings") is True
    assert restarted.db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 2
    assert wav_names(folder) == ["1.wav", "2.wav"]


def test_a_fresh_profile_records_nothing_and_without_a_key_starts_no_engine(tmp_path, monkeypatch):
    app, folder = start(tmp_path, monkeypatch)
    assert app.settings.get("keep_recordings") is False
    assert app.someone_can_answer() is False
    app.start_engine()
    assert app.engine is None
    assert wav_names(folder) == []
    assert app.db.execute("SELECT version FROM schema_version WHERE component='core'").fetchone()[0] == len(CORE_STEPS)


def test_a_second_start_shows_the_running_window_and_opens_nothing(monkeypatch):
    import ui.app

    shown = []
    monkeypatch.setattr(ui.app, "setup_logging", lambda: None)
    monkeypatch.setattr(ui.app.single_instance, "claim", lambda: False)
    monkeypatch.setattr(ui.app.single_instance, "show_running_window", lambda: shown.append(True))
    monkeypatch.setattr(ui.app, "JarvisApp", lambda: pytest.fail("a second Jarvis was built"))
    ui.app.main()
    assert shown == [True]


def test_quit_closes_for_real_and_leaves_a_sound_database(tmp_path, monkeypatch):
    from types import SimpleNamespace

    app, _ = start(tmp_path, monkeypatch)
    closed, hidden = [], []
    app.window = SimpleNamespace(destroy=lambda: closed.append(True), hide=lambda: hidden.append(True))
    app.visible = False  # a second start of Jarvis showed the window, which this one can't know
    assert app.on_closing() is False and hidden == [True] and not app.visible
    app.quit()
    assert closed == [True] and app.on_closing() is True
    assert app.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_pipecats_piper_import_works_and_piper_stays_below_2():
    """Pipecat 1.18 imports the old name `piper`; piper-tts 1.9 warns that the name goes away
    in 2.0. Pipecat's own requirement keeps piper-tts below 2, so the warning is harmless."""
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        from pipecat.services.piper.tts import PiperTTSService
    assert PiperTTSService
    assert int(version("piper-tts").split(".")[0]) < 2


def test_the_build_recipe_never_excludes_a_package_it_collects():
    """PyInstaller's excludes win over hidden imports (checked with PyInstaller 6.22.3): a
    package both collected and excluded is missing from Jarvis.exe (matplotlib: the charts of
    the documents plugin)."""
    import ast

    spec = ast.parse((Path(__file__).resolve().parent.parent / "jarvis.spec").read_text(encoding="utf-8"))
    collected, excluded = set(), set()
    for node in ast.walk(spec):
        if isinstance(node, ast.For) and isinstance(node.iter, ast.List):
            collected |= {item.value for item in node.iter.elts if isinstance(item, ast.Constant)}
        if isinstance(node, ast.keyword) and node.arg == "excludes":
            excluded |= {item.value for item in node.value.elts}
    assert "matplotlib" in collected and "pytest" in excluded
    assert collected & excluded == set()


def test_the_build_recipe_reads_the_imports_of_every_plugin_file():
    """The phone's notifications import their encryption in plugins/companion/push.py. Looking only at
    plugin.py would leave it out of Jarvis.exe, and the phone app would not load there."""
    spec = (Path(__file__).resolve().parent.parent / "jarvis.spec").read_text(encoding="utf-8")
    assert 'Path("plugins").glob("*/*.py")' in spec


def test_the_build_recipe_keeps_the_file_of_every_google_service_in_use():
    """Google Drive worked from the project folder but not in Jarvis.exe: its service file was left out."""
    import ast
    import re

    from googleapiclient import discovery_cache

    root = Path(__file__).resolve().parent.parent
    kept = next(ast.literal_eval(node.value) for node in ast.parse((root / "jarvis.spec").read_text(encoding="utf-8")).body
                if isinstance(node, ast.Assign) and node.targets[0].id == "GOOGLE_SERVICES")
    code = "".join(path.read_text(encoding="utf-8") for path in (root / "plugins").glob("*/*.py"))
    used = {f"{name}.{number}.json" for name, number in re.findall(r'"([a-z]+)", "(v\d+)"', code)}
    assert kept == used
    assert all(discovery_cache.get_static_doc(*name.split(".")[:2]) for name in kept)


def git(folder: Path, *args: str) -> str:
    import subprocess

    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


def test_a_built_app_names_the_exact_source_it_was_built_from(tmp_path, monkeypatch):
    """Phase 04 saves the build with every turn's timings; a packaged Jarvis.exe had no BUILD
    file, so its turns said "unknown" and a staged build could not be told from another."""
    import sys

    from core import build

    source = tmp_path / "source"
    source.mkdir()
    (source / "a.txt").write_text("one")
    git(source, "init", "-q")
    git(source, "add", "a.txt")
    git(source, "commit", "-q", "-m", "one")
    commit = git(source, "rev-parse", "--short=7", "HEAD")

    stamped = build.stamp(tmp_path / "clean", source)
    assert stamped.name == "BUILD" and stamped.read_text(encoding="utf-8") == commit
    (source / "a.txt").write_text("two")
    assert build.stamp(tmp_path / "dirty", source).read_text(encoding="utf-8") == f"{commit}+dirty"

    monkeypatch.delenv("JARVIS_BUILD", raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "clean"), raising=False)
    build.build_id.cache_clear()
    try:
        assert build.build_id() == commit
    finally:
        build.build_id.cache_clear()
    spec = (Path(__file__).resolve().parent.parent / "jarvis.spec").read_text(encoding="utf-8")
    assert "stamp(" in spec

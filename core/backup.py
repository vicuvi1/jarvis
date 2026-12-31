"""Backups and trimming of Jarvis's own data, so it runs for weeks without attention.

Backup: every database (jarvis.db and each plugin's, except the search indexes) copied with
SQLite's online backup (safe while Jarvis writes), zipped as "Jarvis backup YYYY-MM-DD HHMM.zip" in a folder the user picks
(default Documents\\Jarvis backups), newest 14 kept, optionally copied to a second folder (a Google
Drive folder). Secrets live in the Windows keyring and are never in a backup.

Trimming (the user's defaults, roadmap phase 8): the conversation history is kept forever; the
talk log and its small timing tables 90 days, the cost log a year. A weekly VACUUM gives the
space back. Restore: scripts/restore.py.
"""
import asyncio
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
import zlib
from pathlib import Path

from loguru import logger

from core.paths import DATA_DIR

PREFIX = "Jarvis backup "
DEFAULT_KEEP = 14
TRIMMED = {  # table → (time column, setting with the number of days)
    "turns": ("ts", "keep_talk_log_days"),
    "latency": ("ts", "keep_talk_log_days"),
    "performance": ("ts", "keep_talk_log_days"),
    "service_errors": ("ts", "keep_talk_log_days"),
    "audio_events": ("ts", "keep_talk_log_days"),
    "problems": ("last", "keep_talk_log_days"),
    "usage": ("ts", "keep_usage_days"),
    "tool_calls": ("ts", "keep_usage_days"),
}
DAY = 86400
VACUUM_EVERY = 7 * DAY
SEARCH_INDEXES = ("files.db", "knowledge.db")  # hundreds of MB, and Jarvis builds them again


def default_folder() -> Path:
    return Path.home() / "Documents" / "Jarvis backups"


def cloud_folders() -> list[Path]:
    """The Google Drive and OneDrive folders on this PC: a drive letter with "My Drive", or one in the user's folder."""
    letters = [Path(f"{letter}:\\My Drive") for letter in "DEFGHIJKLMNOPQRSTUVWXYZ"] if os.name == "nt" else []
    home = Path.home()
    tries = [*letters, home / "My Drive", home / "Google Drive" / "My Drive", home / "Google Drive", home / "OneDrive"]
    found = []
    for one in tries:
        try:
            if one.is_dir():
                found.append(one)
        except OSError:
            continue
    return found


def folder_of(settings) -> Path:
    chosen = str(settings.get("backup_folder") or "").strip()
    return Path(chosen) if chosen else default_folder()


def copy_database(source, target: Path):
    """source: a path, or an open connection. The copy is read through a connection of its own, so
    nobody waits for it: a shared one stays locked while it is copied."""
    if isinstance(source, sqlite3.Connection):
        source = source.execute("PRAGMA database_list").fetchone()[2]
    connection = sqlite3.connect(source)
    try:
        destination = sqlite3.connect(target)
        try:
            connection.backup(destination)
        finally:
            destination.close()
    finally:
        connection.close()


def make_backup(db, plugin_dir: Path, folder: Path, keep: int = DEFAULT_KEEP,
                second: Path | None = None, now: float | None = None) -> Path:
    """Writes one zip with every database that can't be made again; returns its path. Older ones
    beyond `keep` go."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H%M", time.localtime(now or time.time()))
    target = folder / f"{PREFIX}{stamp}.zip"
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        copy_database(db, work / "jarvis.db")
        (work / "plugins").mkdir()
        for store in sorted(plugin_dir.glob("*.db")):
            if store.name not in SEARCH_INDEXES:
                copy_database(store, work / "plugins" / store.name)
        partial = target.with_suffix(".zip.part")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            for file in sorted(work.rglob("*.db")):
                archive.write(file, file.relative_to(work).as_posix())
        partial.replace(target)
    prune(folder, keep)
    if second:
        try:
            second.mkdir(parents=True, exist_ok=True)
            shutil.copy2(target, second / target.name)
            prune(second, keep)
        except OSError as error:
            logger.warning(f"Backup not copied to the second folder: {error}")
    return target


def backups(folder: Path) -> list[Path]:
    return sorted(folder.glob(f"{PREFIX}*.zip")) if folder.is_dir() else []


def prune(folder: Path, keep: int):
    for old in backups(folder)[:-keep] if keep > 0 else []:
        old.unlink(missing_ok=True)


def last_backup(folder: Path) -> float | None:
    found = backups(folder)
    return found[-1].stat().st_mtime if found else None


def trim(db, settings, now: float | None = None) -> dict[str, int]:
    """Deletes rows older than the user's keep settings; returns how many per table."""
    now = now or time.time()
    removed = {}
    for table, (column, setting) in TRIMMED.items():
        days = int(settings.get(setting) or 0)
        if days <= 0:
            continue
        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not exists:
            continue
        removed[table] = db.execute(f"DELETE FROM {table} WHERE {column} < ?",
                                    (now - days * DAY,)).rowcount
    return removed


class Housekeeping:
    """Run every 10 minutes by the housekeeping plugin: a backup once a day and the trimming, both only while
    the user isn't using the PC (idle_secs says how long), and a VACUUM once a week."""

    def __init__(self, db, settings, plugin_dir: Path, marks, idle_secs=lambda: 600.0):
        """marks: get(key)/set(key, value) for when trimming and VACUUM last ran."""
        self.db = db
        self.settings = settings
        self.marks = marks
        self.plugin_dir = plugin_dir
        self.idle_secs = idle_secs

    async def step(self, now: float | None = None):
        now = now or time.time()
        if self.idle_secs() < 300:
            return
        if now - float(self.marks.get("last_trim") or 0) > DAY:
            removed = await asyncio.to_thread(self.trim, now)
            self.marks.set("last_trim", now)
            if removed:
                logger.info(f"Trimmed old rows: {removed}")
        if now - float(self.marks.get("last_vacuum") or 0) > VACUUM_EVERY:
            await asyncio.to_thread(self.db.execute, "VACUUM")
            self.marks.set("last_vacuum", now)
        # Last: its folder can be away, and that must not hold up the rest.
        if self.settings.get("backups_on") and now - (last_backup(folder_of(self.settings)) or 0) > DAY:
            await asyncio.to_thread(self.back_up, now)

    def trim(self, now: float | None = None) -> dict[str, int]:
        return trim(self.db, self.settings, now)

    def back_up(self, now: float | None = None) -> Path:
        second = str(self.settings.get("backup_second_folder") or "").strip()
        return make_backup(self.db, self.plugin_dir, folder_of(self.settings),
                           int(self.settings.get("backup_keep") or DEFAULT_KEEP),
                           Path(second) if second else None, now)


def is_damaged(archive: zipfile.ZipFile) -> bool:
    try:
        return archive.testzip() is not None
    except (zipfile.BadZipFile, zlib.error, EOFError):
        return True


def unpair_restored_phones(data_dir: Path) -> int:
    """After a restore: a backup made before a phone was unpaired would pair it again, so every
    phone in the restored data is unpaired. How many were; pairing again takes one code."""
    count = 0
    for file in data_dir.rglob("companion.db"):
        if "replaced-" in str(file.relative_to(data_dir)):
            continue
        db = sqlite3.connect(file)
        try:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name = 'devices'").fetchone():
                count += db.execute("UPDATE devices SET revoked = 1 WHERE revoked = 0").rowcount
                db.commit()
        finally:
            db.close()
    return count


def restore(zip_path: Path, data_dir: Path) -> Path:
    """Puts a backup's databases in place; the replaced files go to data/replaced-<time>/.
    A zip that is damaged or isn't a backup raises ValueError before anything is touched.
    Jarvis must not be running (scripts/restore.py checks)."""
    if not zipfile.is_zipfile(zip_path):
        raise ValueError("That isn't a Jarvis backup (not a zip file).")
    with zipfile.ZipFile(zip_path) as archive:
        names = [name for name in archive.namelist() if name.endswith(".db")
                 and ".." not in name and not name.startswith("/")]
        if "jarvis.db" not in names:
            raise ValueError("That isn't a Jarvis backup (no jarvis.db inside).")
        if is_damaged(archive):
            raise ValueError("This backup is damaged. Nothing was changed; try an older one.")
        aside = data_dir / f"replaced-{time.strftime('%Y%m%d-%H%M%S')}"
        aside.mkdir(parents=True)
        for name in names:
            target = data_dir / name
            for old in (target, target.with_name(target.name + "-wal"), target.with_name(target.name + "-shm")):
                if old.exists():
                    (aside / old.relative_to(data_dir)).parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(old, aside / old.relative_to(data_dir))
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)
    return aside


DEFAULT_BACKUP_DIR = Path.home() / "Documents" / "Jarvis" / "Backups"


def export_backup(data_dir: Path | None = None, dest_dir: Path = DEFAULT_BACKUP_DIR,
                  without: tuple[str, ...] = ()) -> Path:
    """The settings page's one-click backup: a zip of jarvis.db and plugins/*.db (no recordings
    or speech cache), written the same safe way as the daily one. `without`: plugin databases to
    leave out."""
    data_dir = data_dir or DATA_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d-%H%M%S")
    archive = dest_dir / f"jarvis-backup-{stamp}.zip"
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        main_db = data_dir / "jarvis.db"
        if main_db.exists():
            copy_database(main_db, work / "jarvis.db")
        (work / "plugins").mkdir()
        for store in sorted((data_dir / "plugins").glob("*.db")):
            if store.name not in without:
                copy_database(store, work / "plugins" / store.name)
        partial = archive.with_suffix(".zip.part")
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as zipped:
            for file in sorted(work.rglob("*.db")):
                zipped.write(file, file.relative_to(work).as_posix())
        partial.replace(archive)
    return archive


BEFORE_UPDATES = "before updates"
KEEP_BEFORE_UPDATES = 3


def backup_before_update(data_dir: Path) -> Path:
    """What Jarvis knows, saved right before a new version is installed (the newest 3 are kept)."""
    folder = data_dir / BEFORE_UPDATES
    archive = export_backup(data_dir, folder, SEARCH_INDEXES)
    for old in sorted(folder.glob("jarvis-backup-*.zip"))[:-KEEP_BEFORE_UPDATES]:
        old.unlink(missing_ok=True)
    return archive

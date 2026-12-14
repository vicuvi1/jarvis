"""One-click consistent backup of Jarvis's SQLite databases (excluding recordings and TTS cache)."""
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from core.paths import DATA_DIR

DEFAULT_BACKUP_DIR = Path.home() / "Documents" / "Jarvis" / "Backups"


def _copy_sqlite(source: Path, dest: Path):
    """Copy a live SQLite database safely using SQLite's online backup API."""
    src = sqlite3.connect(source)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def export_backup(data_dir: Path = DATA_DIR, dest_dir: Path = DEFAULT_BACKUP_DIR) -> Path:
    """Create a zip archive of jarvis.db and plugins/*.db; returns the zip path."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = dest_dir / f"jarvis-backup-{datetime.now():%Y-%m-%d-%H%M%S}.zip"
    db_files = []
    main_db = data_dir / "jarvis.db"
    if main_db.exists():
        db_files.append((main_db, "jarvis.db"))
    plugins_dir = data_dir / "plugins"
    if plugins_dir.exists():
        for path in sorted(plugins_dir.glob("*.db")):
            db_files.append((path, f"plugins/{path.name}"))

    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(
            archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        tmp_dir = Path(tmp)
        for source, arcname in db_files:
            copy_path = tmp_dir / arcname
            copy_path.parent.mkdir(parents=True, exist_ok=True)
            _copy_sqlite(source, copy_path)
            zf.write(copy_path, arcname)
    return archive

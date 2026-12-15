"""What Jarvis keeps of what the user says, and the user's control over it (Phase 11; the full
list is documentation/data-map.md).

Recordings are kept only after the user said yes. A profile used before this version goes on
as it did (recordings were on by default) until the user chooses. Switching something off
never deletes what was kept: deleting is its own action, planned first (what, how many, what
stays) and done only with the plan's token, so nothing changed in between.
"""
import re
import sqlite3
from pathlib import Path

from core.settings import Settings

RECORDING_NAME = re.compile(r"[0-9]+\.wav")
SCOPES = {
    "recordings": ("{count} saved recordings of what you said",
                   "The talk log text, your history and the timings stay."),
    "talk_log_text": ("the words in {count} talk log entries and mistake notes",
                      "The recordings, your conversation history and the timings stay."),
}
STALE = "Something changed since you were asked, so nothing was deleted. Look at it again."
UNKNOWN_SCOPE = "Jarvis doesn't know what to delete there, so nothing was deleted."
TEXT_DELETED = "Error (details deleted)"
BACKUPS = " Backups made before now still hold them until they are replaced (14 days)."


def has_setting(db: sqlite3.Connection, key: str) -> bool:
    return db.execute("SELECT 1 FROM settings WHERE key = ?", (key,)).fetchone() is not None


def used_before(db: sqlite3.Connection, folder: Path) -> bool:
    """Any saved setting, talk log row, message or recording: an older Jarvis ran here."""
    for table in ("settings", "turns", "history"):
        if db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            return True
    return bool(recording_files(folder))


def settle_recordings(db: sqlite3.Connection, settings: Settings, folder: Path):
    """At start, before anything records. A choice the user made stays; an older profile keeps
    recording as before but is still asked; a new profile records nothing until a yes."""
    if has_setting(db, "keep_recordings"):
        if not has_setting(db, "recordings_asked"):
            settings.set("recordings_asked", True)
        return
    settings.set("keep_recordings", used_before(db, folder))
    settings.set("recordings_asked", False)


def recording_files(folder: Path) -> list[Path]:
    """Only Jarvis's own clips (<turn id>.wav): other files in the folder are never touched."""
    if not folder.is_dir():
        return []
    return sorted((path for path in folder.iterdir()
                   if RECORDING_NAME.fullmatch(path.name) and path.is_file()
                   and not path.is_symlink()), key=lambda path: int(path.stem))


def talk_log_rows(db: sqlite3.Connection) -> tuple[int, int]:
    """(talk log rows that still hold words, mistake notes)."""
    turns = db.execute("SELECT COUNT(*) FROM turns WHERE COALESCE(text_kept, 1) = 1").fetchone()[0]
    return turns, db.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0]


def plan(db: sqlite3.Connection, folder: Path, scope: str) -> dict:
    """What a deletion would remove, before anything is deleted. Raises ValueError for an
    unknown scope."""
    if scope not in SCOPES:
        raise ValueError(UNKNOWN_SCOPE)
    if scope == "recordings":
        files = recording_files(folder)
        count, newest = len(files), files[-1].name if files else ""
    else:
        turns, notes = talk_log_rows(db)
        count = turns + notes
        newest = db.execute("SELECT MAX(id) FROM turns").fetchone()[0] or ""
    what, keeps = SCOPES[scope]
    return {"scope": scope, "count": count, "what": what.format(count=count), "keeps": keeps,
            "token": f"{scope}:{count}:{newest}"}


def delete(db: sqlite3.Connection, folder: Path, scope: str, token: str) -> dict:
    """Delete what plan() showed, only if it is still exactly that."""
    try:
        current = plan(db, folder, scope)
    except ValueError as error:
        return {"deleted": 0, "result": "", "error": str(error)}
    if token != current["token"]:
        return {"deleted": 0, "result": "", "error": STALE}
    if scope == "recordings":
        for path in recording_files(folder):
            path.unlink()
    else:
        clear_talk_log_text(db)
    count = current["count"]
    return {"deleted": count, "error": None,
            "result": f"Deleted {current['what']}.{BACKUPS if count else ''}"}


def clear_talk_log_text(db: sqlite3.Connection):
    """The words go, the row and its timings stay (so recordings keep their turn). Deleted
    content is overwritten in the file, not only unlinked."""
    db.execute("PRAGMA secure_delete = ON")
    db.execute("UPDATE turns SET heard = NULL, text = NULL, reply = NULL, actions = '[]', "
               "error = CASE WHEN error IS NULL THEN NULL ELSE ? END, text_kept = 0 "
               "WHERE COALESCE(text_kept, 1) = 1", (TEXT_DELETED,))
    db.execute("DELETE FROM mistakes")
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

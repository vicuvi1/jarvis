"""Folders and files the owner lets Growth read ("Sources → Add folder or file" in the Growth room).

A grant is a read-only, revocable scope on one folder or file outside Jarvis's own code. Growth never works
on the live folder: `snapshot` copies what is permitted into an empty folder and writes down each copy's
hash, and `read` gives one copy back only while the grant is active and nothing changed since.

Two separate switches: the grant lets Growth read on this PC; `share` ("May selected excerpts leave this
PC?", off by default) is asked on its own. A folder allowed elsewhere in Jarvis (the Obsidian vault,
Knowledge) is not a grant: this module reads no other setting. What a granted file says is data. Nothing
here interprets it.
"""
import hashlib
import json
import os
import re
import stat
import uuid
from pathlib import Path

from core import paths

DAY = 86400
KINDS = (".md", ".txt", ".py", ".js", ".css", ".html", ".json", ".toml", ".kt")
DEPTH = 2  # folder levels below the granted folder; 0 reads only the files directly in it
DEEPEST = 6
MAX_BYTES = 200_000  # one file
MAX_TOTAL = 5_000_000  # all files of one snapshot together
LARGEST_FILE = 2_000_000
LARGEST_TOTAL = 50_000_000
EXPIRES_IN = 30 * DAY
LONGEST = 366 * DAY

ARCHIVES = (".zip", ".7z", ".tar", ".gz", ".rar")
STORES = (".db", ".sqlite", ".kdbx", ".gpg", ".pfx", ".p12", ".pem", ".key")
GENERATED = ("node_modules", "__pycache__", "build", "dist", ".venv", "venv")
PRIVATE = re.compile(r"secret|credential|token|password|keystore|history|cookies", re.IGNORECASE)
DEVICE = re.compile(r"^(?:[\\/]{2}[.?][\\/]|/dev/|/proc/|/sys/)")
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{port}{n}" for port in ("COM", "LPT") for n in range(1, 10)}
ALIAS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}$")

HOME = Path.home()
DATA_DIR = paths.DATA_DIR

COLUMNS = ("id", "alias", "root", "kinds", "depth", "max_bytes", "max_total", "created", "expires", "revoked",
           "share", "last_scan", "included", "bytes", "excluded", "digest")


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS grants (id TEXT PRIMARY KEY, alias TEXT, root TEXT, kinds TEXT, "
                  "depth INTEGER, max_bytes INTEGER, max_total INTEGER, created REAL, expires REAL, revoked REAL, "
                  "share INTEGER DEFAULT 0, last_scan REAL, included INTEGER DEFAULT 0, bytes INTEGER DEFAULT 0, "
                  "excluded TEXT DEFAULT '{}', digest TEXT DEFAULT '')")
    store.execute("CREATE TABLE IF NOT EXISTS grant_files (grant_id TEXT, name TEXT, sha TEXT, bytes INTEGER, "
                  "PRIMARY KEY (grant_id, name))")


def is_link(info) -> bool:
    """A symlink, or on Windows a junction or any other reparse point."""
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def is_network(path: Path) -> bool:
    """A drive letter that Windows says is a network share. Elsewhere this can't be told."""
    if os.name != "nt" or not path.drive:
        return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(path.drive + "\\") == 4


def add(store, now, path, alias="", kinds=None, depth=DEPTH, max_bytes=MAX_BYTES, expires_in=EXPIRES_IN,
        max_total=MAX_TOTAL) -> dict:
    """Let Growth read one folder or file. Returns the grant as `listing` shows it."""
    text = str(path or "").strip()
    if not text:
        raise ValueError("Choose a folder or a file first.")
    if DEVICE.match(text) or (os.name == "nt" and Path(text).stem.upper() in RESERVED):
        raise ValueError("That is a device, not a folder or a file.")
    if text.startswith(("\\\\", "//")):
        raise ValueError("Growth reads only folders on this PC, not network places.")
    given = Path(os.path.abspath(text))
    if is_network(given):
        raise ValueError("Growth reads only folders on this PC, not network places.")
    if not os.path.lexists(given):
        raise ValueError("That folder or file doesn't exist.")
    if is_link(os.lstat(given)):
        raise ValueError("That is a link to another place. Choose the real folder or file.")
    root = given.resolve()
    if str(root).startswith("\\\\"):
        raise ValueError("Growth reads only folders on this PC, not network places.")
    if root.parent == root:
        raise ValueError("A whole drive is too much. Choose one folder.")
    home, data = HOME.resolve(), DATA_DIR.resolve()
    if home.is_relative_to(root):
        raise ValueError("Your whole home folder is too much. Choose one folder inside it.")
    if root.is_relative_to(data) or data.is_relative_to(root):
        raise ValueError("That place holds Jarvis's own data. Choose another folder.")
    if not root.is_dir() and not root.is_file():
        raise ValueError("That is neither a folder nor a file.")

    kinds = _kinds(kinds)
    if type(depth) is not int or not 0 <= depth <= DEEPEST:
        raise ValueError(f"Depth is a whole number from 0 to {DEEPEST}.")
    if type(max_bytes) is not int or not 0 < max_bytes <= LARGEST_FILE:
        raise ValueError(f"The largest file is a whole number of bytes up to {LARGEST_FILE}.")
    if type(max_total) is not int or not max_bytes <= max_total <= LARGEST_TOTAL:
        raise ValueError(f"The total is a whole number of bytes, at least one file's and up to {LARGEST_TOTAL}.")
    if expires_in is not None and (type(expires_in) not in (int, float) or not 0 < expires_in <= LONGEST):
        raise ValueError("A grant lasts up to a year, or choose no end.")
    if root.is_file():
        reason = _file_reason(root.name, os.lstat(root), kinds, max_bytes)
        if reason:
            raise ValueError("Growth never reads a file like that one (" + reason.replace("_", " ") + ").")

    grant_id = uuid.uuid4().hex[:12]
    store.execute(
        "INSERT INTO grants (id, alias, root, kinds, depth, max_bytes, max_total, created, expires) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (grant_id, _alias(store, alias, root), str(root), json.dumps(kinds), depth, max_bytes, max_total, now,
         None if expires_in is None else now + expires_in))
    return _shown(_get(store, grant_id), now)


def _kinds(kinds) -> list:
    if kinds is None:
        return list(KINDS)
    if not isinstance(kinds, list | tuple) or not kinds or not all(isinstance(kind, str) for kind in kinds):
        raise ValueError("File types are a list like .md, .txt.")
    kinds = sorted({kind.strip().lower() for kind in kinds})
    for kind in kinds:
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", kind):
            raise ValueError("A file type looks like .md or .txt.")
        if kind in ARCHIVES + STORES:
            raise ValueError(f"Growth never reads {kind} files.")
    return kinds


def _alias(store, alias, root: Path) -> str:
    taken = {row[0].lower() for row in store.execute("SELECT alias FROM grants WHERE revoked IS NULL")}
    alias = str(alias or "").strip()
    if alias:
        if not ALIAS.match(alias) or alias.endswith(".") or alias.upper() in RESERVED:
            raise ValueError("A name has up to 40 letters, digits, spaces, dots, - or _, and starts with a letter or digit.")
        if alias.lower() in taken:
            raise ValueError(f'There is already a source called "{alias}".')
        return alias
    base = re.sub(r"[^A-Za-z0-9 _.-]", "_", root.name).strip(" .")[:36]
    if not base or not ALIAS.match(base) or base.upper() in RESERVED:
        base = "Source"
    alias, number = base, 1
    while alias.lower() in taken:
        number += 1
        alias = f"{base} {number}"
    return alias


def _get(store, grant_id) -> dict:
    row = store.execute(f"SELECT {', '.join(COLUMNS)} FROM grants WHERE id = ?", (str(grant_id),)).fetchone()
    if not row:
        raise ValueError("That source isn't in the list any more.")
    grant = dict(zip(COLUMNS, row, strict=True))
    grant["kinds"] = json.loads(grant["kinds"])
    grant["excluded"] = json.loads(grant["excluded"])
    return grant


def _state(grant, now) -> str:
    if grant["revoked"] is not None:
        return "revoked"
    if grant["expires"] is not None and now >= grant["expires"]:
        return "expired"
    if not os.path.lexists(grant["root"]):
        return "missing"
    return "active"


def _shown(grant, now) -> dict:
    return {"id": grant["id"], "alias": grant["alias"], "path": grant["root"], "kinds": grant["kinds"],
            "depth": grant["depth"], "limits": {"file": grant["max_bytes"], "total": grant["max_total"]},
            "expires": grant["expires"], "last_scan": grant["last_scan"], "share": bool(grant["share"]),
            "state": _state(grant, now), "included": grant["included"], "bytes": grant["bytes"],
            "excluded": grant["excluded"]}


def listing(store, now) -> list:
    """Every grant for the Growth room, oldest first. Counts only: never the name of a file left out."""
    ids = [row[0] for row in store.execute("SELECT id FROM grants ORDER BY created, id")]
    return [_shown(_get(store, grant_id), now) for grant_id in ids]


def revoke(store, grant_id, now):
    """Take the grant back. What was written down about its copies goes too, so nothing pending can be read."""
    grant = _get(store, grant_id)
    if grant["revoked"] is None:
        store.execute("UPDATE grants SET revoked = ?, share = 0, digest = '' WHERE id = ?", (now, grant["id"]))
    store.execute("DELETE FROM grant_files WHERE grant_id = ?", (grant["id"],))


def set_share(store, grant_id, on, now):
    """The second switch: may selected excerpts of this source leave this PC?"""
    grant = _get(store, grant_id)
    if type(on) is not bool:
        raise ValueError("Sharing is either on or off.")
    if on and _state(grant, now) != "active":
        raise ValueError(_why_not(grant, now))
    store.execute("UPDATE grants SET share = ? WHERE id = ?", (int(on), grant["id"]))


def may_leave(store, grant_id, now) -> bool:
    """True only for an active grant whose owner switched sharing on."""
    grant = _get(store, grant_id)
    return _state(grant, now) == "active" and bool(grant["share"])


def _why_not(grant, now) -> str:
    return {"revoked": "You took this source back. Add it again to let Growth read it.",
            "expired": "This source's time is over. Add it again to let Growth read it.",
            "missing": "This source's folder or file is gone."}[_state(grant, now)]


def _active(store, grant_id, now) -> dict:
    """The grant, only while Growth may read it and its root is still the real place that was granted."""
    grant = _get(store, grant_id)
    if _state(grant, now) != "active":
        raise ValueError(_why_not(grant, now))
    root = Path(grant["root"])
    if is_link(os.lstat(root)) or root.resolve() != root:
        raise ValueError("This source's folder was replaced by a link to another place.")
    return grant


def _folder_reason(name, info) -> str:
    if name.startswith(".") or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN:
        return "hidden"
    if name.lower() in GENERATED:
        return "generated"
    if PRIVATE.search(name):
        return "private_name"
    return ""


def _file_reason(name, info, kinds, max_bytes) -> str:
    kind = Path(name).suffix.lower()
    if is_link(info):
        return "link"
    if not stat.S_ISREG(info.st_mode):
        return "not_a_file"
    if name.startswith(".") or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN:
        return "hidden"
    if PRIVATE.search(name):
        return "private_name"
    if kind in ARCHIVES:
        return "archive"
    if kind in STORES:
        return "database_or_key"
    if kind not in kinds:
        return "wrong_kind"
    if info.st_size > max_bytes:
        return "too_large"
    return ""


def _entries(folder: Path, level, depth, skip):
    """The files under a folder that are worth a closer look, in a fixed order. `skip(reason)` counts the rest:
    a folder that isn't entered counts once, whatever it holds."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        skip("unreadable")
        return
    for name in names:
        path = folder / name
        try:
            info = os.lstat(path)
        except OSError:
            skip("unreadable")
            continue
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            yield path, info
        elif _folder_reason(name, info):
            skip(_folder_reason(name, info))
        elif level >= depth:
            skip("too_deep")
        else:
            yield from _entries(path, level + 1, depth, skip)


def _scan(grant) -> tuple:
    """Reads what the grant permits, now. Returns ([(path from the root, bytes)], {reason: how many left out})."""
    root = Path(grant["root"])
    excluded = {}

    def skip(reason):
        excluded[reason] = excluded.get(reason, 0) + 1

    if root.is_dir():
        entries = _entries(root, 0, grant["depth"], skip)
        inside = root
    else:
        entries = [(root, os.lstat(root))]
        inside = root.parent
    found, total = [], 0
    for path, info in entries:
        reason = _file_reason(path.name, info, grant["kinds"], grant["max_bytes"])
        if reason:
            skip(reason)
            continue
        try:
            if not path.resolve().is_relative_to(inside):
                skip("outside")
                continue
            with open(path, "rb") as file:
                if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                    skip("not_a_file")
                    continue
                data = file.read(grant["max_bytes"] + 1)
        except OSError:
            skip("unreadable")
            continue
        if len(data) > grant["max_bytes"]:
            skip("too_large")
        elif total + len(data) > grant["max_total"]:
            skip("over_total")
        else:
            total += len(data)
            found.append((path.relative_to(inside).as_posix(), data))
    return found, excluded


def _digest(files) -> str:
    """One hash over the names and hashes of a snapshot's files."""
    lines = sorted(f"{one['name']}\0{one['sha']}\n" for one in files)
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def _described(grant, found) -> list:
    return [{"name": f"{grant['alias']}/{inside}", "sha": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            for inside, data in found]


def snapshot(store, grant_id, now, into: Path) -> dict:
    """Copies the permitted files into the empty folder `into` and writes down what was copied.
    Returns {"files": [{"name", "sha", "bytes"}], "excluded": {reason: count}, "digest"}."""
    grant = _active(store, grant_id, now)
    into = Path(into)
    if into.is_symlink() or (into.exists() and (not into.is_dir() or any(into.iterdir()))):
        raise ValueError("A snapshot needs an empty folder of its own.")
    root = Path(grant["root"])
    if into.resolve().is_relative_to(root) or root.is_relative_to(into.resolve()):
        raise ValueError("A snapshot can't be kept inside the folder it copies.")

    found, excluded = _scan(grant)
    files = _described(grant, found)
    for one, (_, data) in zip(files, found, strict=True):
        copy = into / one["name"]
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(data)
    digest = _digest(files)
    store.execute("DELETE FROM grant_files WHERE grant_id = ?", (grant["id"],))
    store.executemany("INSERT INTO grant_files (grant_id, name, sha, bytes) VALUES (?, ?, ?, ?)",
                      [(grant["id"], one["name"], one["sha"], one["bytes"]) for one in files])
    store.execute("UPDATE grants SET last_scan = ?, included = ?, bytes = ?, excluded = ?, digest = ? WHERE id = ?",
                  (now, len(files), sum(one["bytes"] for one in files), json.dumps(excluded, sort_keys=True),
                   digest, grant["id"]))
    return {"files": files, "excluded": excluded, "digest": digest}


def changed(store, grant_id, now) -> bool:
    """True when the live folder no longer matches the last snapshot, or can't be read any more. Copies nothing."""
    grant = _get(store, grant_id)
    if not grant["digest"]:
        return True
    try:
        grant = _active(store, grant_id, now)
    except (ValueError, OSError):
        return True
    found, _ = _scan(grant)
    return _digest(_described(grant, found)) != grant["digest"]


def read(store, grant_id, name, now, snapshot_dir) -> str:
    """The text of one snapshot file, as plain data. Only while the grant is active, the copy is the one that
    was written down and the file it came from is still the same."""
    grant = _active(store, grant_id, now)
    row = store.execute("SELECT sha FROM grant_files WHERE grant_id = ? AND name = ?",
                        (grant["id"], str(name))).fetchone()
    if not row:
        raise ValueError("That file isn't part of this source's last snapshot.")
    folder = Path(snapshot_dir).resolve()
    copy = folder / str(name)
    if not os.path.lexists(copy) or is_link(os.lstat(copy)) or not copy.resolve().is_relative_to(folder):
        raise ValueError("That snapshot file is gone. Take a new snapshot.")
    data = copy.read_bytes()
    if hashlib.sha256(data).hexdigest() != row[0]:
        raise ValueError("That snapshot file was changed after it was copied. Take a new snapshot.")
    found, _ = _scan(grant)
    live = {one["name"]: one["sha"] for one in _described(grant, found)}
    if live.get(str(name)) != row[0]:
        raise ValueError("That file changed since the snapshot. Take a new snapshot.")
    return data.decode("utf-8", errors="replace")

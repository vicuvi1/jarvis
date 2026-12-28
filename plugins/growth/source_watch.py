"""Did the source Jarvis runs from change? One answer, from the files themselves.

The fingerprint is made of every file the code check would read (source_policy "rules": the same folders,
kinds, sizes and private names), each with its path and the hash of its content, sorted. So a second edit,
a new file that Git doesn't track yet, a removed or renamed file, a stylesheet and Android code all change
it; data, logs, keys and build products never do. Git is not asked.

Looking is cheap: a file whose size and time did not change keeps its hash. Before a review is started
for a change, everything is hashed again (`verify`), so a tool that keeps a file's time can't hide an edit.
A look that could not finish (too many files, a stop) says "unknown" and changes nothing that was known.

Two fingerprints are kept apart (table `source_watch`): the last one observed, with the time it was first
seen, and the last one a review really finished on. Only `observe` moves them, and only the minute timer
calls it: a preview of the schedule reads and never writes. After a restart the wait goes on when the
source is still what it was; when it changed while Jarvis was closed, the wait starts again.
"""
import hashlib
from pathlib import Path

from plugins.growth import source_policy

PURPOSE = "rules"
MOST_FILES = 6000


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS source_watch (id INTEGER PRIMARY KEY CHECK(id=1), observed TEXT, since REAL, "
                  "files INTEGER, looked REAL, complete INTEGER, reviewed TEXT, reviewed_at REAL)")
    store.execute("INSERT OR IGNORE INTO source_watch (id, observed, complete) VALUES (1, '', 1)")


FIELDS = ("observed", "since", "files", "looked", "complete", "reviewed", "reviewed_at")


def state(store) -> dict:
    return dict(zip(FIELDS, store.execute(f"SELECT {', '.join(FIELDS)} FROM source_watch").fetchone(), strict=True))


def fingerprint(root: Path, known: dict | None = None, verify: bool = False, stop=lambda: False) -> dict:
    """{"digest": str or None (unknown), "files": {name: (size, time, hash)}, "complete"}. known: the
    files of the look before, to skip reading what did not change. verify: read every file again."""
    root, known, files = Path(root), known or {}, {}
    rules = source_policy.PURPOSES[PURPOSE]
    for folder in rules["folders"]:
        if not (root / folder).is_dir():
            continue
        for path in sorted((root / folder).rglob("*")):
            if stop() or len(files) >= MOST_FILES:
                return {"digest": None, "files": files, "complete": False}
            if not path.is_file() or not source_policy.allowed(root, path, PURPOSE):
                continue
            name = path.relative_to(root).as_posix()
            try:
                found = path.stat()
                before = known.get(name)
                if not verify and before and before[0] == found.st_size and before[1] == found.st_mtime_ns:
                    files[name] = before
                else:
                    files[name] = (found.st_size, found.st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
            except OSError:  # it went away, or is being written: this look can't say
                return {"digest": None, "files": files, "complete": False}
    whole = hashlib.sha256()
    for name in sorted(files):
        whole.update(f"{name}\0{files[name][2]}\n".encode())
    return {"digest": whole.hexdigest(), "files": files, "complete": True}


class SourceWatch:
    """The minute timer's look at the source. Keeps the file facts of the last look in memory."""

    def __init__(self):
        self.known, self.root = {}, None

    def observe(self, store, now: float, root, verify: bool = False, stop=lambda: False) -> dict:
        """One look. Returns the state afterwards plus "changed" (it differs from the look before)."""
        if root is None:
            self.known, self.root = {}, None
            store.execute("UPDATE source_watch SET observed='', since=NULL, files=0, looked=?, complete=1", (now,))
            return state(store) | {"changed": False}
        if self.root != str(root):  # another folder: nothing known about it carries over
            self.known, self.root = {}, str(root)
        seen = fingerprint(Path(root), self.known, verify, stop)
        before = state(store)
        if not seen["complete"]:
            store.execute("UPDATE source_watch SET looked=?, complete=0", (now,))
            return state(store) | {"changed": False}
        self.known = seen["files"]
        changed = seen["digest"] != before["observed"]
        store.execute("UPDATE source_watch SET observed=?, since=?, files=?, looked=?, complete=1",
                      (seen["digest"], now if changed or before["since"] is None else before["since"], len(seen["files"]), now))
        return state(store) | {"changed": changed}


def reviewed(store, now: float, digest: str):
    """A review finished on the source with this fingerprint (the one observed when it began)."""
    if digest:
        store.execute("UPDATE source_watch SET reviewed=?, reviewed_at=?", (digest, now))


def again(store, now: float):
    """A review of the change could not finish. The wait starts again, so it is tried once more."""
    store.execute("UPDATE source_watch SET since=? WHERE observed != ''", (now,))


def pending(store) -> tuple[str, float | None]:
    """(the fingerprint that waits for a review, since when), or ("", None): nothing changed since the last
    review, the last look could not finish, or no review ever finished (the first review does that)."""
    at = state(store)
    if not at["complete"] or not at["observed"] or not at["reviewed"] or at["observed"] == at["reviewed"]:
        return "", None
    return at["observed"], at["since"]


def shown(store) -> dict:
    """For the room: which source is being watched, without a path."""
    at = state(store)
    return {"observed": (at["observed"] or "")[:12], "since": at["since"], "files": at["files"] or 0, "looked": at["looked"],
            "unknown": not at["complete"], "reviewed": (at["reviewed"] or "")[:12], "reviewed_at": at["reviewed_at"],
            "waiting": bool(pending(store)[0])}

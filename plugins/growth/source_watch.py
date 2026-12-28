"""Which source Growth is looking at, told by its content.

A checkout's identity used to be its commit plus "+" for uncommitted changes: a second edit, a new file
or a deleted one looked the same as the first. Here it is a fingerprint of the files a review may read
(source_policy.py, purpose "rules": the same list the code check reads), whether git knows them or not.
Only changed files are hashed again; the walk itself is done outside every lock (Watcher.scan_source).

Three things are kept apart, in the table source_watch (one row), so they outlive a restart:
  seen      the fingerprint at the last look, and since when it has been this one
  stable    it is stable when it stayed the same for the planner's digest_stable_mins
  reviewed  the fingerprint whose review got to its end with every check done
A fingerprint that comes back (A -> B -> A) is a new generation: what was said about B is not about A.
"""
import hashlib
from pathlib import Path

from plugins.growth import source_policy

PURPOSE = "rules"
MOST_FILES = 6000
STATE = ("seen", "since", "generation", "reviewed", "reviewed_at", "files", "looked")


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS source_watch (id INTEGER PRIMARY KEY CHECK(id=1), seen TEXT, since REAL, "
                  "generation INTEGER, reviewed TEXT, reviewed_at REAL, files INTEGER, looked REAL)")
    store.execute("INSERT OR IGNORE INTO source_watch VALUES (1, '', NULL, 0, '', NULL, 0, NULL)")


def state(store) -> dict:
    return dict(zip(STATE, store.execute(f"SELECT {', '.join(STATE)} FROM source_watch").fetchone(), strict=True))


def fingerprint(root: Path, cache: dict) -> tuple[str, int]:
    """(fingerprint, how many files) of what a review may read under root. cache: {path: (size, time,
    hash)} from the look before, changed in place; a file is read again only when its size or time moved.
    An added, deleted, renamed or untracked file changes the fingerprint; a file outside the policy doesn't."""
    root = Path(root)
    lines, seen = [], set()
    for folder in source_policy.PURPOSES[PURPOSE]["folders"]:
        start = root / folder
        for file in sorted(start.rglob("*")) if start.is_dir() else []:
            if len(lines) >= MOST_FILES or not source_policy.allowed(root, file, PURPOSE):
                continue
            name = file.relative_to(root).as_posix()
            try:
                found = file.stat()
                known = cache.get(name)
                if not known or known[:2] != (found.st_size, found.st_mtime_ns):
                    known = cache[name] = (found.st_size, found.st_mtime_ns, hashlib.sha256(file.read_bytes()).hexdigest()[:16])
            except OSError:
                continue  # it went away while we looked: the next look sees that
            seen.add(name)
            lines.append(f"{name}:{known[2]}")
    for name in set(cache) - seen:
        del cache[name]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16] if lines else "", len(lines)


def observe(store, now: float, digest: str, files: int) -> dict:
    """Notes one look. Another fingerprint than before starts the wait for stability again and is a new
    generation; the same one keeps its time, also across a restart or a sleep. Returns the state."""
    at = state(store)
    if digest != at["seen"]:
        store.execute("UPDATE source_watch SET seen=?, since=?, generation=generation+1, files=?, looked=?",
                      (digest, now, files, now))
    else:
        store.execute("UPDATE source_watch SET looked=?, since=COALESCE(since, ?)", (now, now))
    return state(store)


def mark_reviewed(store, now: float, digest: str) -> bool:
    """A review of exactly this fingerprint got to its end. False (nothing noted) when the source moved on
    meanwhile: that review was about files that are not there any more."""
    if not digest or state(store)["seen"] != digest:
        return False
    store.execute("UPDATE source_watch SET reviewed=?, reviewed_at=?", (digest, now))
    return True


def forget(store):
    """The owner named another source folder, or took it away: nothing seen so far is about it."""
    store.execute("UPDATE source_watch SET seen='', since=NULL, reviewed='', reviewed_at=NULL, files=0")

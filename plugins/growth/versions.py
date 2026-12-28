"""Every version has a story and a way back.

A Git commit, a downloaded installer and the version that is really running are three different facts,
and each gets its own date here. Three channels:

  Official       the releases the owner installed. This file only writes them down.
  Experiment     a base plus a patch. Written down, never made active.
  Managed local  a pack: a few spacing numbers and a few sentences from two fixed lists (TOKENS, STRINGS),
                 read by Jarvis's own page code. No JavaScript, CSS text, HTML, address, script or prompt
                 is ever taken, and a pack with anything else in it is refused whole.

The story is table `versions` in Growth's store. Rows are only added: a later fact (activated, running,
undone) is a new row, and a rollback is a row of kind "rollback". Nothing here changes or deletes a row.

A pack becomes active in steps, each written to `journal.json` in the managed folder before the next:

  staged          the file is in `staged/`, checked after writing. Nothing is active yet.
  activating      the pointer `active.json` is being swapped.
  pending_health  the pointer names the pack; it has 120 s and one start to report that it works.
  verified        the fresh start reported the same digest and all three checks.
  idle            no pack.

`recover` runs at every start, before the pack is trusted. Whatever was cut, the result is the whole old
version or the whole new one. A pack that doesn't report in time is undone and that is written down.
The time is handed in as `now`; nothing here asks the clock, the network or a model.
"""
import contextlib
import hashlib
import json
import math
import os
import re
import unicodedata
from pathlib import Path

from core import change_lock

SCHEMA = 1
MAX_BYTES = 4096
MAX_CHANGES = 8
# name: (smallest, largest, what the page uses today), in px
TOKENS = {
    "growth-card-pad": (8, 24, 14),
    "growth-card-gap": (4, 16, 6),
    "growth-section-gap": (8, 28, 14),
    "growth-choice-gap": (4, 16, 8),
}
# key: longest text. Only words outside safety surfaces: never a yes card, a price or a warning.
STRINGS = {
    "growth.empty.title": 80,
    "growth.quiet.note": 160,
}
FORBIDDEN = ("<", ">", "{", "}", "\\", "http", "url(", "javascript:", "@import")
PACK_FIELDS = ("schema", "parent", "tokens", "strings")
BUILD_ID = re.compile(r"[A-Za-z0-9.+_-]{1,40}")
DIGEST = re.compile(r"[0-9a-f]{64}")

KINDS = ("official", "experiment", "pack", "rollback")
OWNER = "desktop"  # the only place a yes may come from: a click in the window on this PC
STATES = ("idle", "staged", "activating", "pending_health", "verified")
PENDING = ("activating", "pending_health")
CHECKS = ("rendered", "health", "recovery")
HEALTH_SECS = 120
MAX_STARTS = 2
LOCK_SECS = 600
MIN_FREE = 1_000_000

JOURNAL, ACTIVE, GOOD, LOCK, STAGED = "journal.json", "active.json", "last_good.json", change_lock.NAME, "staged"
LEFT = "recovered.json"  # what the start-up check undid before Growth could write it down

NO_DATA = "No data is changed."
CANNOT_WRITE = ("Jarvis could not write to its versions folder. The old version stays, "
                "and it is checked again at the next start.")
DAMAGED = "The file of that version is damaged or missing."
SAID_NO = "You said no to this change. It is not tried again."
NOT_IN_TIME = "The new version did not report in time that it works."
TWO_STARTS = "Jarvis started twice without the new version reporting that it works."
HALF_UNDONE = "Jarvis closed while the change was being undone."
NO_NOTES = "Jarvis's notes about the change could not be read."

TEXT = ("version", "kind", "parent", "revision", "base", "tree_digest", "patch_digest", "artifact_digest",
        "summary", "reason", "finding", "bundle_hash", "token_report", "revert_reason", "health", "back_to")
LISTS = ("files", "roles", "decisions", "evidence")  # kept as JSON
WHOLE = ("pack_schema", "artifact_size", "changed_lines", "active_ms", "waiting_ms", "elapsed_ms", "held",
         "cost", "restart", "observe_secs")
DATES = ("approved_at", "staged_at", "activated_at", "running_at", "verified_at", "reverted_at")
FIELDS = TEXT + LISTS + WHOLE + DATES
ONLY_AT_START = ("running_at", "verified_at")
APPROVAL = ("id", "ts", "version", "digest", "parent", "bundle_hash", "policy", "owner", "expires")


def create(store):
    store.executescript(f"""
        CREATE TABLE IF NOT EXISTS versions (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, local INTEGER,
            {', '.join(f'{name} TEXT' for name in TEXT + LISTS)},
            {', '.join(f'{name} INTEGER' for name in WHOLE)},
            {', '.join(f'{name} REAL' for name in DATES)});
        CREATE TRIGGER IF NOT EXISTS versions_keep BEFORE UPDATE ON versions
            BEGIN SELECT RAISE(ABORT, 'A version row is never changed.'); END;
        CREATE TRIGGER IF NOT EXISTS versions_stay BEFORE DELETE ON versions
            BEGIN SELECT RAISE(ABORT, 'A version row is never deleted.'); END;
        CREATE TABLE IF NOT EXISTS version_approvals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, version TEXT, digest TEXT, parent TEXT,
            bundle_hash TEXT, policy TEXT, owner TEXT, expires REAL);
        CREATE TABLE IF NOT EXISTS version_declined (digest TEXT PRIMARY KEY, ts REAL);
    """)


# A. The pack

def validate(pack) -> dict:
    """The pack with nothing but allowed numbers and words in it, or the first problem as a sentence."""
    if type(pack) is not dict:
        raise ValueError("A pack is a set of named values.")
    for field in pack:
        if field not in PACK_FIELDS:
            raise ValueError(f"A pack may not hold \"{str(field)[:40]}\". Only spacing and words are taken.")
    try:
        size = len(json.dumps(pack).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        raise ValueError("A pack holds only numbers and words.") from None
    if size > MAX_BYTES:
        raise ValueError("A pack may not be larger than 4 KB.")
    schema = pack.get("schema")
    if type(schema) is not int:
        raise ValueError("A pack must say which schema it uses.")
    if schema < SCHEMA:
        raise ValueError(f"This pack was made for an older Jarvis (schema {schema}).")
    if schema > SCHEMA:
        raise ValueError(f"This pack was made for a newer Jarvis (schema {schema}).")
    parent = pack.get("parent")
    if type(parent) is not str or not BUILD_ID.fullmatch(parent):
        raise ValueError("A pack must name the build it was made for.")
    tokens, strings = pack.get("tokens", {}), pack.get("strings", {})
    if type(tokens) is not dict or type(strings) is not dict:
        raise ValueError("Spacing and words must each be a set of named values.")
    if not tokens and not strings:
        raise ValueError("A pack must change something.")
    if len(tokens) + len(strings) > MAX_CHANGES:
        raise ValueError(f"A pack may change at most {MAX_CHANGES} things.")
    return {"schema": SCHEMA, "parent": parent,
            "tokens": {name: spacing(name, tokens[name]) for name in sorted(tokens, key=str)},
            "strings": {key: words(key, strings[key]) for key in sorted(strings, key=str)}}


def spacing(name, value):
    """One spacing value: a known name and a plain number of px inside its bounds."""
    if name not in TOKENS:
        raise ValueError(f"\"{str(name)[:40]}\" is not a spacing Jarvis lets a pack change.")
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a plain number.")
    low, high, _ = TOKENS[name]
    if not low <= value <= high:
        raise ValueError(f"{name} must be from {low} to {high}.")
    return int(value) if value == int(value) else round(value, 2)


def words(key, text):
    """One sentence for the page: a known key, short enough, and nothing a page could run or load."""
    if key not in STRINGS:
        raise ValueError(f"\"{str(key)[:40]}\" is not a text Jarvis lets a pack change.")
    if type(text) is not str or not text.strip():
        raise ValueError(f"{key} must be words.")
    if len(text) > STRINGS[key]:
        raise ValueError(f"{key} may have at most {STRINGS[key]} characters.")
    for piece in FORBIDDEN:
        if piece in text.lower():
            raise ValueError(f"{key} may not contain {piece}")
    if any(unicodedata.category(letter).startswith("C") for letter in text):
        raise ValueError(f"{key} may not contain control characters.")
    return text


def canonical(pack) -> str:
    """The one way a pack is written, so the same pack always has the same digest."""
    return json.dumps(validate(pack), sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(pack) -> str:
    return hashlib.sha256(canonical(pack).encode("utf-8")).hexdigest()


def as_css_vars(pack) -> dict:
    """The spacing as CSS variables. Names come from TOKENS and values from checked numbers, never pack text."""
    tokens = validate(pack)["tokens"]
    return {f"--{name}": f"{tokens[name]:g}px" for name in TOKENS if name in tokens}


def changes(pack) -> list[str]:
    """What a pack changes, in the owner's words. A text is named, never quoted."""
    pack = validate(pack)
    told = [f"{name}: {TOKENS[name][2]} px to {value:g} px" for name, value in pack["tokens"].items()]
    return told + [f"{key}: other words" for key in pack["strings"]]


# B. The story

def record(store, now, fields) -> int:
    """Adds one row to the story. That a version runs or was verified is never taken from here:
    only `running`, called by the start of Jarvis, writes those two dates."""
    if type(fields) is not dict:
        raise ValueError("A version record is a set of named values.")
    for name in fields:
        if name in ONLY_AT_START:
            raise ValueError("Only the start of Jarvis may say that a version runs.")
    return _add(store, now, fields)


def _add(store, now, fields) -> int:
    for name in fields:
        if name not in FIELDS:
            raise ValueError(f"A version record has no \"{str(name)[:40]}\".")
    if fields.get("kind") not in KINDS:
        raise ValueError("A version is official, an experiment, a pack or a rollback.")
    if type(fields.get("version")) is not str or not fields["version"].strip():
        raise ValueError("A version needs a name.")
    row = {}
    for name, value in fields.items():
        if value is None:
            continue
        if name in LISTS:
            value = json.dumps(value)
        elif name in TEXT and type(value) is not str:
            raise ValueError(f"{name} must be text.")
        elif name in WHOLE and type(value) not in (int, bool):
            raise ValueError(f"{name} must be a whole number.")
        elif name in DATES and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError(f"{name} must be a time.")
        row[name] = int(value) if name in WHOLE else value
    # A build known only by its digest was made on this PC; a published one has a source revision
    row["local"] = int(row["kind"] != "official" or not row.get("revision"))
    marks = ", ".join("?" for _ in row)
    return store.execute(f"INSERT INTO versions (ts, {', '.join(row)}) VALUES (?, {marks})",
                         (now, *row.values())).lastrowid


def records(store) -> list[dict]:
    """The whole story, newest first."""
    names = ("id", "ts", "local", *FIELDS)
    rows = [dict(zip(names, row, strict=True))
            for row in store.execute(f"SELECT {', '.join(names)} FROM versions ORDER BY id DESC")]
    for row in rows:
        for name in LISTS:
            row[name] = json.loads(row[name]) if row[name] else None
    return rows


def pinned(store, build_id) -> dict:
    """"Running now" and "Last known good" for this build: the newest pack that reported running, and the
    newest one that was verified, each unless it was undone since. Without one, the official build itself."""
    official = {"kind": "official", "version": build_id, "base": build_id}
    running_now = last_good = None
    undone = set()
    for row in records(store):
        if row["kind"] == "official" and row["base"] == build_id and "id" not in official:
            official = row
        if row["parent"] != build_id:
            continue
        if row["kind"] == "rollback":
            undone.add(row["artifact_digest"])
        elif row["kind"] == "pack" and row["artifact_digest"] not in undone:
            if row["running_at"] and running_now is None:
                running_now = row
            if row["verified_at"] and last_good is None:
                last_good = row
    return {"running": running_now or official, "last_good": last_good or official}


def _story(store, name) -> dict:
    """What is known of the pack with this digest so far, to carry into its next row."""
    for row in records(store):
        if row["kind"] == "pack" and row["artifact_digest"] == name:
            return {field: row[field] for field in FIELDS if row[field] is not None}
    return {"version": f"pack-{name[:12] or 'unknown'}", "kind": "pack", "artifact_digest": name}


# C. The owner's yes and no

def approve(store, now, version_id, name, parent, bundle_hash, policy_revision, owner, ttl=3600) -> dict:
    """The owner's yes to exactly this digest, for this parent, test bundle and policy, for a while."""
    if owner != OWNER or type(owner) is not str:
        raise ValueError("Only a click in the Jarvis window on this PC can approve a version.")
    if type(name) is not str or not DIGEST.fullmatch(name):
        raise ValueError("An approval needs the digest of the version.")
    for value in (version_id, parent, bundle_hash, policy_revision):
        if type(value) is not str or not value.strip():
            raise ValueError("An approval names the version, its parent, its tests and the policy.")
    if type(ttl) not in (int, float) or not 0 < ttl <= 86400:
        raise ValueError("An approval lasts at most a day.")
    if declined(store, name):
        raise ValueError(SAID_NO)
    values = (now, version_id, name, parent, bundle_hash, policy_revision, owner, now + ttl)
    row = store.execute("INSERT INTO version_approvals (ts, version, digest, parent, bundle_hash, policy, owner, "
                        "expires) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", values).lastrowid
    return dict(zip(APPROVAL, (row, *values), strict=True))


def approved(store, now, version_id, name, parent, bundle_hash, policy_revision) -> bool:
    """True only while a yes for exactly these five is in time. Anything that changed needs a new yes."""
    if declined(store, name):
        return False
    return store.execute(
        "SELECT 1 FROM version_approvals WHERE version=? AND digest=? AND parent=? AND bundle_hash=? AND policy=? "
        "AND owner=? AND ts <= ? AND expires > ?",
        (version_id, name, parent, bundle_hash, policy_revision, OWNER, now, now)).fetchone() is not None


def decline(store, now, name):
    """The owner said no. The same change is not brought back."""
    if type(name) is not str or not DIGEST.fullmatch(name):
        raise ValueError("A no needs the digest of the version.")
    store.execute("INSERT OR IGNORE INTO version_declined (digest, ts) VALUES (?, ?)", (name, now))


def declined(store, name) -> bool:
    return store.execute("SELECT 1 FROM version_declined WHERE digest=?", (name,)).fetchone() is not None


# D. Files in the managed folder

def _write(path: Path, data: bytes):
    """Whole or not at all: a temp file that is surely on the disk, then one rename on the same volume."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise


def _read(path: Path) -> dict | None:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return found if type(found) is dict else None


def _journal(folder: Path) -> dict:
    """The journal with every value of the kind it should be. One that can't be read has state "broken"."""
    path = folder / JOURNAL
    found = _read(path)
    if found is None:
        return {"state": "broken" if path.exists() else "idle", "digest": "", "previous": "",
                "deadline": 0, "starts": 0, "attempts": 0}
    state = found.get("state")
    number = {key: found.get(key) if type(found.get(key)) in (int, float) else 0
              for key in ("deadline", "starts", "attempts")}
    text = {key: found.get(key) if type(found.get(key)) is str else "" for key in ("digest", "previous")}
    return {"state": state if state in STATES else "broken", **text, **number}


def _note(folder: Path, now, state, **values):
    _write(folder / JOURNAL, json.dumps({"v": 1, "state": state, "ts": now, **values}).encode("utf-8"))


def _staged(folder: Path, name) -> dict | None:
    """The staged pack with this digest, or None when its file is missing or isn't what its name says."""
    if type(name) is not str or not DIGEST.fullmatch(name):
        return None
    try:
        raw = (folder / STAGED / f"{name}.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != name:
            return None
        pack = validate(json.loads(raw))
    except (OSError, ValueError):
        return None
    return pack if canonical(pack).encode("utf-8") == raw else None


def _pointed(folder: Path) -> str:
    """The digest `active.json` names, or "" when there is none or it can't be read."""
    name = (_read(folder / ACTIVE) or {}).get("digest")
    return name if type(name) is str else ""


def _point(folder: Path, now, name, previous=""):
    """Makes `name` the active pack in one step, or no pack when it is empty."""
    path = folder / ACTIVE
    if not name:
        path.unlink(missing_ok=True)
        return
    pack = _staged(folder, name)
    pointer = {"digest": name, "previous": previous, "parent": pack["parent"], "ts": now}
    _write(path, json.dumps(pointer).encode("utf-8"))


def active(folder: Path, build_id) -> dict | None:
    """What the page may apply now: the active pack's digest, CSS variables and words. None when there
    is no pack, when it was made for another build, or when its file doesn't check out."""
    name = _pointed(folder)
    pack = _staged(folder, name)
    if pack is None or pack["parent"] != build_id:
        return None
    journal = _journal(folder)
    return {"digest": name, "css": as_css_vars(pack), "strings": dict(pack["strings"]),
            "pending": journal["state"] == "pending_health" and journal["digest"] == name}


def lock(folder: Path, owner, now) -> bool:
    """One lock for an official update and a Growth change (core/change_lock.py): a file with its owner
    and time. One that is older than ten minutes was left by something that crashed."""
    return change_lock.take(owner, now, folder)


def unlock(folder: Path, owner) -> bool:
    return change_lock.give_back(owner, folder)


# D. The steps

def preflight(store, now, folder: Path, pack, parent, running_build, busy, free_bytes, approved=False,
              owner="growth") -> list[str]:
    """Every reason not to try this pack now, as sentences. An empty list means go on. It changes nothing."""
    problems = []
    try:
        pack = validate(pack)
    except ValueError as error:
        return [str(error)]
    name = digest(pack)
    if pack["parent"] != running_build or parent != running_build:
        problems.append("This change was made for another build of Jarvis than the one that runs.")
    if declined(store, name):
        problems.append(SAID_NO)
    if not approved:
        problems.append("This change has no approval of yours that is still in time.")
    pointer = folder / ACTIVE
    if pointer.exists() and _staged(folder, _pointed(folder)) is None:
        problems.append("The version to go back to is missing, so nothing new is tried.")
    if type(free_bytes) not in (int, float) or free_bytes < MIN_FREE:
        problems.append("There is not enough free disk space to keep a way back. Nothing kept is deleted for it.")
    if busy:
        doing = ", ".join(str(thing)[:60] for thing in busy)
        problems.append(f"Jarvis is busy ({doing}). The change waits; nothing is stopped for it.")
    if _journal(folder)["state"] in PENDING:
        problems.append("Another change is still waiting for its health check.")
    held = _read(folder / LOCK)
    ts = held.get("ts") if held else None
    if held and held.get("owner") != owner and type(ts) in (int, float) and abs(now - ts) <= LOCK_SECS:
        problems.append("An update of Jarvis is in progress.")
    return problems


def stage(store, now, folder: Path, pack, fields=None) -> dict:
    """Writes the pack into `staged/` and checks the file after writing. Nothing becomes active, and
    nothing outside the managed folder is touched. `fields` adds to its story (summary, finding, roles)."""
    pack = validate(pack)
    name = digest(pack)
    if declined(store, name):
        raise ValueError(SAID_NO)
    if _journal(folder)["state"] in PENDING:
        raise ValueError("Another change is still waiting for its health check.")
    previous = _pointed(folder)
    if previous == name:
        raise ValueError("This change is already active.")
    raw = canonical(pack).encode("utf-8")
    story = {"version": f"pack-{name[:12]}", "summary": "; ".join(changes(pack)), **(fields or {}),
             "kind": "pack", "parent": pack["parent"], "base": pack["parent"], "pack_schema": SCHEMA,
             "artifact_digest": name, "artifact_size": len(raw), "staged_at": now,
             "health": "staged", "restart": 0}
    if any(field in ONLY_AT_START or field not in FIELDS for field in story):
        raise ValueError("The story of a staged change can't say that it runs.")
    path = folder / STAGED / f"{name}.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if _staged(folder, name) is None:
            _write(path, raw)
        if _staged(folder, name) != pack:
            path.unlink(missing_ok=True)
            raise ValueError("The staged file is not what was written. Nothing was changed.")
        _note(folder, now, "staged", digest=name, previous=previous)
    except OSError as error:
        raise ValueError(CANNOT_WRITE) from error
    record(store, now, story)
    return {"digest": name, "previous": previous, "staged_at": now}


def activate(store, now, folder: Path, name) -> dict:
    """Swaps the pointer to the staged pack. From here it is "pending health check" until `running`."""
    journal = _journal(folder)
    if journal["state"] != "staged" or journal["digest"] != name:
        raise ValueError("Stage this change first.")
    if declined(store, name):
        raise ValueError(SAID_NO)
    if _staged(folder, name) is None:
        raise ValueError(DAMAGED + " Nothing was changed.")
    previous = journal["previous"]
    tried = store.execute("SELECT COUNT(*) FROM versions WHERE kind='pack' AND artifact_digest=? AND "
                          "health='pending'", (name,)).fetchone()[0]
    waiting = {"digest": name, "previous": previous, "deadline": now + HEALTH_SECS, "attempts": tried + 1}
    try:
        _note(folder, now, "activating", digest=name, previous=previous)
        _point(folder, now, name, previous)
        _note(folder, now, "pending_health", starts=0, **waiting)
    except OSError as error:
        with contextlib.suppress(OSError):
            _undo_activating(folder, now, name, previous)
        raise ValueError(CANNOT_WRITE) from error
    yes = store.execute("SELECT MAX(ts) FROM version_approvals WHERE digest=?", (name,)).fetchone()[0]
    _add(store, now, {**_story(store, name), "activated_at": now, "approved_at": yes, "health": "pending"})
    return {"state": "pending_health", **waiting}


def _undo_activating(folder: Path, now, name, previous):
    """An activation that was cut: back to the whole old version, with the pack still staged."""
    if _pointed(folder) == name:
        back = _pointed_before(folder, name, previous)
        _point(folder, now, back)
    _note(folder, now, "staged", digest=name, previous=previous)


def _pointed_before(folder: Path, name, previous) -> str:
    """The pack to go back to: the one before, when its file still checks out, else none."""
    return previous if previous != name and _staged(folder, previous) else ""


def running(store, now, folder: Path, name, checks) -> bool:
    """For the trusted start code only: the fresh process reports the digest it really loaded and that
    the page rendered, health is fine and the way back works. All of it, in time, or it stays pending."""
    journal = _journal(folder)
    if journal["state"] != "pending_health" or journal["digest"] != name:
        raise ValueError("That is not the version waiting for its health check.")
    if _pointed(folder) != name or _staged(folder, name) is None:
        raise ValueError(DAMAGED)
    if type(checks) is not dict or any(checks.get(check) is not True for check in CHECKS):
        return False
    if now > journal["deadline"]:
        return False
    try:
        _write(folder / GOOD, json.dumps({"digest": name, "ts": now}).encode("utf-8"))
        _note(folder, now, "verified", digest=name, previous=journal["previous"])
    except OSError as error:
        raise ValueError(CANNOT_WRITE) from error
    _add(store, now, {**_story(store, name), "running_at": now, "verified_at": now, "health": "ok"})
    return True


def recover(store, now, folder: Path) -> dict:
    """At every start, before the pack is used. Finishes or undoes what was cut, and undoes a pack that
    didn't report in time or in two starts. `disable_auto` asks the caller to stop trying changes by itself.
    Without a store (the start-up check, core/growth_start.py) only the files are put right; `adopt` writes
    it down later."""
    try:
        return _recover(store, now, folder)
    except OSError:
        return {"state": "stuck", "reverted": False, "disable_auto": True, "reason": CANNOT_WRITE, "back_to": ""}


def _recover(store, now, folder: Path) -> dict:
    journal = _journal(folder)
    state, name, previous = journal["state"], journal["digest"], journal["previous"]
    if state == "activating":
        if _pointed(folder) == name and _staged(folder, name):
            _note(folder, now, "pending_health", digest=name, previous=previous, deadline=now + HEALTH_SECS,
                  attempts=journal["attempts"] or 1, starts=1)
            return _nothing("pending_health")
        _undo_activating(folder, now, name, previous)
        state = "staged"
    if state == "pending_health":
        starts = journal["starts"] + 1
        reason = ""
        if not name:
            name, previous = _pointed(folder), (_read(folder / ACTIVE) or {}).get("previous", "")
            reason = NO_NOTES
        elif _pointed(folder) != name:
            reason = HALF_UNDONE
        elif _staged(folder, name) is None:
            reason = DAMAGED
        elif not now <= journal["deadline"] <= now + HEALTH_SECS:
            reason = NOT_IN_TIME
        elif starts >= MAX_STARTS:
            reason = TWO_STARTS
        if reason:
            return _revert(store, now, folder, name, previous, reason, auto=True)
        _note(folder, now, "pending_health", digest=name, previous=previous, deadline=journal["deadline"],
              attempts=journal["attempts"], starts=starts)
        return _nothing("pending_health")
    pointer = _read(folder / ACTIVE) or {}
    pointed = _pointed(folder)
    if (folder / ACTIVE).exists() and _staged(folder, pointed) is None:
        return _revert(store, now, folder, pointed, pointer.get("previous", ""), DAMAGED, auto=True)
    if state == "broken":
        if pointed and (_read(folder / GOOD) or {}).get("digest") != pointed:
            return _revert(store, now, folder, pointed, pointer.get("previous", ""), NO_NOTES, auto=True)
        state = "verified" if pointed else "idle"
        _note(folder, now, state, digest=pointed, previous="")
    return _nothing(state)


def _nothing(state) -> dict:
    return {"state": state, "reverted": False, "disable_auto": False, "reason": "", "back_to": ""}


def _revert(store, now, folder: Path, name, previous, reason, auto) -> dict:
    """The pointer goes back to the pack before (or to no pack), then the journal, then the story."""
    back = _pointed_before(folder, name, previous)
    _point(folder, now, back)
    state = "verified" if back else "idle"
    _note(folder, now, state, digest=back, previous="")
    if (_read(folder / GOOD) or {}).get("digest") == name:
        if back:
            _write(folder / GOOD, json.dumps({"digest": back, "ts": now}).encode("utf-8"))
        else:
            (folder / GOOD).unlink(missing_ok=True)
    if store is None:
        _leave(folder, {"digest": name, "back_to": back, "reason": reason, "ts": now})
    else:
        _add(store, now, {**_story(store, name), "kind": "rollback", "back_to": back, "reverted_at": now,
                          "revert_reason": reason, "health": "reverted", "restart": 0})
    return {"state": state, "reverted": True, "disable_auto": auto, "reason": reason, "back_to": back}


def _leave(folder: Path, undone: dict):
    """The start-up check has no story to write in: it leaves a note that `adopt` turns into rows."""
    waiting = (_read(folder / LEFT) or {}).get("undone") or []
    _write(folder / LEFT, json.dumps({"undone": [*waiting, undone][-20:]}).encode("utf-8"))


def adopt(store, now, folder: Path) -> list[dict]:
    """Writes down what the start-up check undid while Growth was not open yet. Each note once."""
    waiting = (_read(folder / LEFT) or {}).get("undone") or []
    kept = []
    for one in waiting:
        if type(one) is not dict or type(one.get("digest")) is not str:
            continue
        _add(store, now, {**_story(store, one["digest"]), "kind": "rollback", "back_to": str(one.get("back_to") or ""),
                          "reverted_at": one.get("ts") if type(one.get("ts")) in (int, float) else now,
                          "revert_reason": str(one.get("reason") or "")[:300], "health": "reverted", "restart": 0})
        kept.append(one)
    with contextlib.suppress(OSError):
        (folder / LEFT).unlink(missing_ok=True)
    return kept


def rollback(store, now, folder: Path, reason) -> dict:
    """The owner's undo: the pointer goes back to the pack before, or to none. Only the look goes back;
    no settings, conversations or other data are restored for it. Works without a store too (the tray)."""
    if type(reason) is not str or not reason.strip():
        raise ValueError("Say why the change is undone.")
    if not (folder / ACTIVE).exists():
        raise ValueError("There is no change to undo.")
    pointer = _read(folder / ACTIVE) or {}
    try:
        return _revert(store, now, folder, _pointed(folder), pointer.get("previous", ""), reason[:300], auto=False)
    except OSError as error:
        raise ValueError(CANNOT_WRITE) from error


def rollback_preview(store, folder: Path) -> dict | None:
    """What an undo would change, before it is done: each value now and what it goes back to
    (for words, None means Jarvis's own). None when there is nothing to undo."""
    if not (folder / ACTIVE).exists():
        return None
    name = _pointed(folder)
    pointer = _read(folder / ACTIVE) or {}
    back = _pointed_before(folder, name, pointer.get("previous", ""))
    here = _staged(folder, name) or {"tokens": {}, "strings": {}, "parent": ""}
    there = _staged(folder, back) or {"tokens": {}, "strings": {}, "parent": here["parent"]}
    tokens = {}
    for token in TOKENS:
        value, before = (pack["tokens"].get(token, TOKENS[token][2]) for pack in (here, there))
        if value != before:
            tokens[token] = {"now": value, "back_to": before}
    strings = {}
    for key in STRINGS:
        value, before = (pack["strings"].get(key) for pack in (here, there))
        if value != before:
            strings[key] = {"now": value, "back_to": before}
    return {"from": name, "to": back, "summary": _story(store, name).get("summary", ""), "tokens": tokens,
            "strings": strings, "compatible": there["parent"] == here["parent"], "data": NO_DATA,
            "restart": False}


def prune(folder: Path, keep=5) -> list[str]:
    """Deletes the oldest staged files beyond `keep`. Never the active one, the one before it, the last
    known good one or the one the journal is working on: the way back is not given up for space."""
    if type(keep) is not int or keep < 2:
        raise ValueError("Keep at least two versions.")
    journal, pointer = _journal(folder), _read(folder / ACTIVE) or {}
    needed = {journal["digest"], journal["previous"], pointer.get("digest"), pointer.get("previous"),
              (_read(folder / GOOD) or {}).get("digest")}
    files = sorted((folder / STAGED).glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    spare = [path for path in files if path.stem not in needed]
    room = max(keep - (len(files) - len(spare)), 0)
    removed = []
    for path in spare[room:]:
        path.unlink()
        removed.append(path.stem)
    return removed

"""A candidate is a disposable experiment: a small change somebody else's program proposed, kept for
the owner to look at. This file is its bookkeeping, with the time handed in.

Who is trusted: this code (the coordinator) owns the plan, the policy, the snapshot of the input and the
budget. The worker is not trusted. What it hands back is text: a patch and what it says about it. Nothing
it returns is run on this PC, and nothing here makes a pull request, a push or a commit.

How a change gets in: the coordinator takes the exact commit the project is on (`base`; edits that aren't
committed stay where they are and are counted as left out), packs it without history or private files
(runner.snapshot) and lists what is shared (`manifest`). A worker gets one permit (`permit`), good once.
What comes back goes through `submit`: the patch is read as text, checked against the permit and the
rules below, and rebuilt by our own code against a second clean copy. A refusal is kept with its reason
and only the patch's fingerprint. First candidates are small and "for review": three files, 120 lines.

Running anything a worker made needs a place that really is closed off (`backend`). On Windows a Python
process, a Job Object, a prompt or a check of paths is not that. Without one, everything stays text.
"""
import fnmatch
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
from pathlib import Path

from plugins.growth import patches, runner

DAY = 86400
KEPT_SECS = 7 * DAY
MOST_FILES = 3
MOST_CHANGED = 120
MOST_TTL = 7 * DAY
REVISIONS = 1
STATUSES = ("proposed", "rejected", "evaluated", "expired", "withdrawn")
MARKS = ("evaluated", "withdrawn", "exported")
ID = re.compile(r"c-[0-9a-f]{12}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
GLOB = re.compile(r"[A-Za-z0-9_*?][A-Za-z0-9_.*?/-]*\Z")
EXPORT_ONLY = "Nothing a worker returns is run, and the connector only exports."
INTERRUPTED = "Jarvis closed while this was being collected. It was not checked and is not approved."
# Never shared, on top of runner.LEFT_OUT: history, other tools' own folders and keys by their names.
ALSO_LEFT_OUT = re.compile(
    r"(^|/)\.(git|ssh|gnupg|aws|vscode|idea)(/|$)|(^|/)(id_rsa|id_ed25519|id_ecdsa)[^/]*$"
    r"|\.(jks|keystore|kdbx|crt|cer)$|(^|/)settings\.local\.json$", re.IGNORECASE)
NOT_SHARED = ("history (.git)", "files Git ignores", "edits that aren't committed", "links", ".env files",
              "signing keys", "recordings", "databases", "personal settings")

WHY = {
    "PERMIT": "The permit for this work is unknown, used or too old.",
    "STALE_BASE": "It was made for another version of the project than the permit names.",
    "OTHER_COPY": "The clean copy isn't the one this permit was made for.",
    "LINK": "The clean copy holds a link. A candidate is only rebuilt from plain files.",
    "ESCAPES": "It names a path outside the project.",
    "ALIAS": "It names a file that differs from an existing one only in capital letters.",
    "RESERVED": "It uses a name Windows keeps for devices.",
    "STREAM": "It names a hidden stream of a file (a colon in the name).",
    "BINARY": "It holds a binary file. A candidate is plain text.",
    "MODE": "It changes what kind of file something is, or its rights.",
    "CREDENTIAL": "It adds what looks like private data.",
    "UNDECLARED": "It changes a file the worker didn't say it would change.",
    "OUT_OF_SCOPE": "It changes a file this permit doesn't cover.",
    "TOO_MANY_FILES": f"It changes more than {MOST_FILES} files. First candidates are small.",
    "TOO_MANY_LINES": f"It adds and removes more than {MOST_CHANGED} lines. First candidates are small.",
    "TOO_LARGE": "The patch is larger than this permit allows.",
}
FIELDS = ("id", "run", "parent", "patch", "inventory", "agent", "agent_version", "model", "files", "divergence",
          "decision", "rule", "why", "status", "checked", "interrupted", "revisions", "made", "changed",
          "exported", "cleanup")
PERMIT = ("id", "run", "role", "base", "manifest", "reads", "writes", "tools", "max_bytes", "max_spend", "made",
          "expires", "used")


class Blocked(Exception):
    """This patch is not kept as a candidate. rule is a name in WHY or in patches.WHY."""

    def __init__(self, rule: str, detail: str = ""):
        super().__init__(rule)
        self.rule, self.detail, self.found = rule, detail, {}


def create(store):
    store.executescript("""
        CREATE TABLE IF NOT EXISTS permits (
            id TEXT PRIMARY KEY, run TEXT, role TEXT, base TEXT, manifest TEXT, reads TEXT, writes TEXT,
            tools TEXT, max_bytes INTEGER, max_spend INTEGER, made REAL, expires REAL, used REAL);
        CREATE TABLE IF NOT EXISTS candidates (
            id TEXT PRIMARY KEY, permit TEXT, run TEXT, parent TEXT, patch TEXT, inventory TEXT, agent TEXT,
            agent_version TEXT, model TEXT, files TEXT, divergence TEXT, decision TEXT, rule TEXT, why TEXT,
            status TEXT, checked INTEGER, interrupted INTEGER, revisions INTEGER, stage TEXT, folders TEXT,
            tree TEXT, made REAL, changed REAL, exported REAL, cleanup TEXT);
    """)


# ---- where code could run, and what it would start from

def backend(docker=None) -> dict:
    """Is there a closed-off place to run what a worker made? Only a ready, isolating Docker counts."""
    docker = docker or runner.Docker()
    missing = docker.ready()
    if missing is None and getattr(docker, "isolated", False) is True:
        return {"verified": True, "kind": "docker", "why": ""}
    missing = missing or "That place doesn't keep code away from this PC."
    return {"verified": False, "kind": "", "why": f"{missing} {EXPORT_ONLY}"}


def base(repo: Path) -> dict:
    """The clean start: the exact commit the project is on. Edits that aren't committed are counted
    and left where they are. Only reads: nothing is stashed, reset, checked out or written."""
    try:
        commit = runner.head(Path(repo))
        changed = runner.git(Path(repo), "--no-optional-locks", "status", "--porcelain", "-z",
                             "--untracked-files=all")
    except (runner.Unavailable, OSError) as error:
        raise ValueError("That folder isn't a Git project with a commit.") from error
    excluded = len([entry for entry in changed.split(b"\0") if entry])
    return {"commit": commit, "dirty": excluded > 0, "excluded": excluded}


def is_link(path: Path) -> bool:
    """A symbolic link, a junction or any other reparse point."""
    try:
        found = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(found.st_mode) or bool(
        getattr(found, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def manifest(tree: Path, left_out=()) -> dict:
    """What a folder shares: {"files": [{"path", "sha256", "bytes"}], "digest", "not_exported": [{"path",
    "why"}], "never": NOT_SHARED}. `left_out` is what runner.snapshot already kept back."""
    tree = Path(tree)
    if not tree.is_dir() or is_link(tree):
        raise ValueError("A manifest needs a plain folder.")
    files, kept_back = [], [{"path": name, "why": "private or not source"} for name in left_out]
    waiting = [tree]
    while waiting:
        folder = waiting.pop()
        for path in sorted(folder.iterdir()):
            name = path.relative_to(tree).as_posix()
            if is_link(path):
                kept_back.append({"path": name, "why": "a link"})
            elif runner.LEFT_OUT.search(name) or ALSO_LEFT_OUT.search(name):
                kept_back.append({"path": name, "why": "private or not source"})
            elif path.is_dir():
                waiting.append(path)
            elif path.is_file():
                raw = path.read_bytes()
                files.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
    files.sort(key=lambda one: one["path"])
    whole = hashlib.sha256()
    for one in files:
        whole.update(f"{one['path']}\0{one['sha256']}\n".encode())
    return {"files": files, "digest": whole.hexdigest(), "never": list(NOT_SHARED),
            "not_exported": sorted(kept_back, key=lambda one: one["path"])}


# ---- permits: one piece of work, once

def globs(value, what: str) -> list:
    if not isinstance(value, (list, tuple)) or any(
            not isinstance(one, str) or not GLOB.match(one) or ".." in one.split("/") for one in value):
        raise ValueError(f"The {what} need plain paths inside the project.")
    return list(value)


def permit(store, now, run_id, role, base_commit, manifest_digest, read_globs, write_globs, tools, max_bytes,
           max_spend_micro, ttl) -> dict:
    """Allow one worker one piece of work on one exact snapshot. Nothing in it changes afterwards."""
    for text, what in ((run_id, "run"), (role, "role")):
        if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", text):
            raise ValueError(f"A permit needs a plain name for its {what}.")
    if not isinstance(base_commit, str) or not runner.COMMIT.match(base_commit):
        raise ValueError("A permit needs the full id of one commit.")
    if not isinstance(manifest_digest, str) or not DIGEST.match(manifest_digest):
        raise ValueError("A permit needs the fingerprint of what was shared.")
    reads, writes = globs(read_globs, "files to read"), globs(write_globs, "files to change")
    if not writes:
        raise ValueError("A permit needs at least one file the worker may change.")
    closed = [one for one in writes if patches.protected(one)]
    if closed:
        raise ValueError(f"{closed[0]} is never changed by a candidate.")
    if not isinstance(tools, (list, tuple)) or any(
            not isinstance(one, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,40}", one) for one in tools):
        raise ValueError("The tools need plain names.")
    if type(max_bytes) is not int or not 0 < max_bytes <= patches.MOST_BYTES:
        raise ValueError(f"A patch can be at most {patches.MOST_BYTES} bytes.")
    if type(max_spend_micro) is not int or max_spend_micro < 0:
        raise ValueError("A permit needs a highest cost, in whole millionths of a dollar.")
    if type(ttl) not in (int, float) or not 0 < ttl <= MOST_TTL:
        raise ValueError("A permit lasts from a moment to seven days.")
    permit_id = "p-" + secrets.token_hex(8)
    store.execute("INSERT INTO permits VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                  (permit_id, run_id, role, base_commit, manifest_digest, json.dumps(reads), json.dumps(writes),
                   json.dumps(list(tools)), max_bytes, max_spend_micro, now, now + ttl))
    return read_permit(store, permit_id)


def read_permit(store, permit_id) -> dict | None:
    row = store.execute(f"SELECT {', '.join(PERMIT)} FROM permits WHERE id=?", (str(permit_id),)).fetchone()
    if not row:
        return None
    found = dict(zip(PERMIT, row, strict=True))
    for key in ("reads", "writes", "tools"):
        found[key] = json.loads(found[key])
    return found


def use_permit(store, permit_id, now) -> dict:
    """Take the permit, which works exactly once. An unknown, used or expired one is refused."""
    taken = store.execute("UPDATE permits SET used=? WHERE id=? AND used IS NULL AND expires > ?",
                          (now, str(permit_id), now))
    if taken.rowcount != 1:
        found = read_permit(store, permit_id)
        if not found:
            raise ValueError("That permit isn't known.")
        raise ValueError("That permit was already used." if found["used"] is not None
                         else "That permit is too old.")
    return read_permit(store, permit_id)


# ---- what a worker hands back

def path_problem(path: str) -> str | None:
    """Which rule a path in a patch breaks, before anything else looks at it."""
    parts = re.split(r"[/\\]", path)
    if path.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", path) or ".." in parts:
        return "ESCAPES"
    if ":" in path:
        return "STREAM"
    if any(part.strip(" .").split(".")[0].lower() in patches.RESERVED for part in parts):
        return "RESERVED"
    return None


def first_look(text: str):
    """What the raw text already shows, so the reason is a plain one: paths, binary parts, modes."""
    if "\x00" in text:
        raise Blocked("BINARY")
    for line in text.split("\n"):
        named = re.match(r"diff --git a/(.*?) b/(.*)\Z", line)
        if named:
            for path in named.groups():
                problem = path_problem(path)
                if problem:
                    raise Blocked(problem)
        elif line == "GIT binary patch" or line.startswith("Binary files "):
            raise Blocked("BINARY")
        elif line.startswith(("old mode ", "new mode ", "deleted file mode ")) or (
                line.startswith("new file mode ") and line != "new file mode 100644"):
            raise Blocked("MODE")


def aliases(paths, tree: Path) -> list:
    """Paths that meet an existing file or folder only when capital letters don't count."""
    there = {}
    for name in patches.files_of(tree):
        parts = name.split("/")
        for count in range(1, len(parts) + 1):
            there["/".join(parts[:count]).lower()] = "/".join(parts[:count])
    found = []
    for path in paths:
        parts = path.split("/")
        for count in range(1, len(parts) + 1):
            prefix = "/".join(parts[:count])
            if there.get(prefix.lower(), prefix) != prefix:
                found.append(path)
                break
    return found


def covered(path: str, writes) -> bool:
    return any(fnmatch.fnmatchcase(path, one) for one in writes)


def the_job(allowed: dict) -> dict:
    """The permit as patches.py reads a job. A permit that names one new test asks for that test."""
    tests = [one for one in allowed["writes"] if patches.NEW_TEST.match(one)]
    job = {"new_test": tests[0] if len(tests) == 1 else "", "allowed_source": []}
    if not job["new_test"]:
        job["category"] = "simplify"
    return job


def examine(allowed: dict, text, declared: dict, base_tree: Path, into: Path) -> dict:
    """Every check, then our own rebuild of the change in the new folder `into`. Raises Blocked."""
    if not isinstance(text, str):
        raise Blocked("MALFORMED")
    if declared.get("base") != allowed["base"]:
        raise Blocked("STALE_BASE")
    shared = manifest(base_tree)
    if any(one["why"] == "a link" for one in shared["not_exported"]):
        raise Blocked("LINK")
    if shared["digest"] != allowed["manifest"]:
        raise Blocked("OTHER_COPY")
    if len(text.encode("utf-8", "replace")) > allowed["max_bytes"]:
        raise Blocked("TOO_LARGE")
    first_look(text)
    try:
        changes = patches.read(text)
    except patches.Rejected as no:
        raise Blocked(no.code) from None
    found = {"files": [{"path": one.path, "added": one.added, "removed": one.removed} for one in changes]}
    paths = [one.path for one in changes]
    claimed = declared.get("files")
    claimed = {one for one in claimed if isinstance(one, str)} if isinstance(claimed, list) else set()
    found["divergence"] = {"undeclared": sorted(set(paths) - claimed),
                           "not_changed": sorted(one for one in claimed - set(paths) if patches.safe(one))}
    try:
        if aliases(paths, base_tree):
            raise Blocked("ALIAS")
        closed = [path for path in paths if patches.protected(path)]
        if closed:
            raise Blocked("PROTECTED", closed[0])
        if len(changes) > MOST_FILES:
            raise Blocked("TOO_MANY_FILES")
        if sum(one.added + one.removed for one in changes) > MOST_CHANGED:
            raise Blocked("TOO_MANY_LINES")
        if any(runner.private_marks("\n".join(one.lines)) for one in changes):
            raise Blocked("CREDENTIAL")
        job = the_job(allowed)
        outside = [path for path in paths if not covered(path, allowed["writes"]) and not path.startswith("tests/")]
        if outside:
            raise Blocked("OUT_OF_SCOPE", outside[0])
        if found["divergence"]["undeclared"]:
            raise Blocked("UNDECLARED", found["divergence"]["undeclared"][0])
        job["allowed_source"] = [path for path in paths if path != job["new_test"]]
        try:
            made = patches.materialize(text, job, base_tree, into)
        except patches.Rejected as no:
            raise Blocked(no.code, no.detail if patches.safe(no.detail) else "") from None
    except Blocked as no:
        no.found = found
        raise
    return found | {"tree": made["tree"]}


def said(value) -> str:
    """A short label a worker gave (its name, its version, its model), never anything private."""
    text = " ".join(str(value or "").split())[:80]
    return "" if runner.private_marks(text) or not re.fullmatch(r"[\w .:/@()+-]*", text) else text


def plain_folder(declared, base_tree: Path, into: Path):
    """What the coordinator itself must hand in: the worker's fields, a clean copy to read and a new
    place to write."""
    if not isinstance(declared, dict) or not Path(base_tree).is_dir():
        raise ValueError("A candidate needs what the worker says about it, as fields, and the clean copy.")
    into = Path(into)
    if not patches.SEGMENT.match(into.name) or not into.parent.is_dir():
        raise ValueError("A candidate needs a plainly named folder inside the candidates folder.")
    if into.exists() or is_link(into):
        raise ValueError("A candidate needs a new folder. Nothing that exists is written over.")


def collect(store, now, candidate_id, allowed, patch_text, declared, base_tree, into, no_permit=""):
    """Check one patch for one candidate row and write down how it ended."""
    into = Path(into)
    folders = json.loads(store.execute("SELECT folders FROM candidates WHERE id=?", (candidate_id,)).fetchone()[0])
    digest = patches.digest(patch_text) if isinstance(patch_text, str) else ""
    change(store, candidate_id, stage="collecting", checked=0, interrupted=0, patch=digest, changed=now,
           folders=json.dumps([*folders, into.name]), agent=said(declared.get("agent")),
           agent_version=said(declared.get("version")), model=said(declared.get("model")), cleanup=None)
    kept = into.parent / f"{candidate_id}.patch"
    try:
        if allowed is None:
            raise Blocked("PERMIT")
        found = examine(allowed, patch_text, declared, Path(base_tree), into)
    except Blocked as no:
        gone = [name for name in (into.name, kept.name) if remove(into.parent, name)]
        why = WHY.get(no.rule) or patches.WHY.get(no.rule, "It was refused.")
        if no.rule == "PERMIT" and no_permit:
            why = no_permit
        elif no.detail:
            why = f"{why} ({no.detail})"
        change(store, candidate_id, status="rejected", decision="blocked", rule=no.rule, why=why, stage="kept",
               files=json.dumps(no.found.get("files", [])), divergence=json.dumps(no.found.get("divergence", {})),
               tree="", cleanup=json.dumps({"at": now, "removed": gone}))
    else:
        kept.write_text(patch_text, encoding="utf-8", newline="\n")
        change(store, candidate_id, status="proposed", decision="for review", rule="", stage="kept", checked=1,
               why="It fits the permit and the rules. It was not run.", files=json.dumps(found["files"]),
               divergence=json.dumps(found["divergence"]), tree=found["tree"])
    return candidate(store, candidate_id)


def submit(store, now, permit_id, patch_text, declared: dict, base_tree: Path, into: Path) -> dict:
    """Take what a worker hands back for its permit. Gives the candidate's row: "proposed" when our own
    rebuild in the new folder `into` worked, else "rejected" with the reason. The patch is kept beside
    `into` as <candidate id>.patch only when it was accepted."""
    plain_folder(declared, base_tree, into)
    allowed, no_permit = None, ""
    try:
        allowed = use_permit(store, permit_id, now)
    except ValueError as error:
        no_permit = str(error)
    known = allowed or read_permit(store, permit_id) or {}
    candidate_id = "c-" + secrets.token_hex(6)
    store.execute(
        "INSERT INTO candidates (id, permit, run, parent, inventory, status, checked, interrupted, revisions, "
        "stage, folders, made, changed, files, divergence, decision, rule, why) "
        "VALUES (?, ?, ?, ?, ?, 'proposed', 0, 0, 0, 'collecting', '[]', ?, ?, '[]', '{}', 'not checked', '', '')",
        (candidate_id, known.get("id", ""), known.get("run", ""), known.get("base", ""), known.get("manifest", ""),
         now, now))
    return collect(store, now, candidate_id, allowed, patch_text, declared, base_tree, into, no_permit)


def revise(store, now, candidate_id, patch_text, declared: dict, base_tree: Path, into: Path) -> dict:
    """The one explicit second try for a candidate, under the same permit. There is no third."""
    row = store.execute("SELECT permit, status, revisions FROM candidates WHERE id=?", (str(candidate_id),)).fetchone()
    if not row:
        raise ValueError("That candidate isn't known.")
    if row[1] not in ("proposed", "rejected"):
        raise ValueError("That candidate is closed.")
    if row[2] >= REVISIONS:
        raise ValueError("A candidate can be revised once. Start a new one for another try.")
    plain_folder(declared, base_tree, into)
    store.execute("UPDATE candidates SET revisions = revisions + 1 WHERE id=?", (candidate_id,))
    allowed = read_permit(store, row[0])
    if allowed and allowed["expires"] <= now:
        allowed = None
    return collect(store, now, candidate_id, allowed, patch_text, declared, base_tree, into,
                   "That permit is too old." if read_permit(store, row[0]) else "That permit isn't known.")


def change(store, candidate_id, **values):
    store.execute(f"UPDATE candidates SET {', '.join(f'{key}=?' for key in values)} WHERE id=?",
                  (*values.values(), candidate_id))


def candidate(store, candidate_id) -> dict | None:
    """One row as the window shows it: no patch body and no path of this PC."""
    row = store.execute(f"SELECT {', '.join(FIELDS)} FROM candidates WHERE id=?", (str(candidate_id),)).fetchone()
    if not row:
        return None
    found = dict(zip(FIELDS, row, strict=True))
    for key in ("files", "divergence", "cleanup"):
        found[key] = json.loads(found[key]) if found[key] else None
    return found


def mark(store, now, candidate_id, what: str) -> dict:
    """The coordinator's own word on a candidate: "evaluated", "withdrawn" or "exported"."""
    found = candidate(store, candidate_id)
    if what not in MARKS or not found:
        raise ValueError("That candidate or that mark isn't known.")
    if what == "withdrawn":
        if found["status"] not in ("proposed", "evaluated"):
            raise ValueError("That candidate is closed.")
        change(store, candidate_id, status="withdrawn", changed=now)
    elif not found["checked"] or found["interrupted"] or found["status"] not in ("proposed", "evaluated"):
        raise ValueError("Only a candidate that passed its checks can be evaluated or exported.")
    elif what == "evaluated":
        change(store, candidate_id, status="evaluated", changed=now)
    else:
        change(store, candidate_id, exported=now, changed=now)
    return candidate(store, candidate_id)


def diff(store, candidate_id, folder: Path) -> str:
    """The kept patch of an accepted candidate, to show on this PC only. It is never run or sent."""
    row = store.execute("SELECT patch, checked FROM candidates WHERE id=?", (str(candidate_id),)).fetchone()
    if not row or not ID.match(str(candidate_id)):
        raise ValueError("That candidate isn't known.")
    kept = Path(folder) / f"{candidate_id}.patch"
    if not row[1] or is_link(kept) or not kept.is_file():
        raise ValueError("No patch is kept for that candidate.")
    text = kept.read_bytes().decode("utf-8", "replace")
    if patches.digest(text) != row[0]:
        raise ValueError("The kept patch isn't the one that was checked.")
    return text


# ---- tidying up

def remove(folder: Path, name: str) -> bool:
    """Take one of our own copies away. A link is only unlinked, never followed."""
    path = folder / name
    if not patches.SEGMENT.match(name) or not (path.exists() or is_link(path)):
        return False
    if path.is_dir() and not is_link(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        for take_away in (path.unlink, path.rmdir):
            try:
                take_away()
                break
            except OSError:
                continue
    return not path.exists() and not is_link(path)


def cleanup(store, now, folder: Path, ttl=KEPT_SECS) -> dict:
    """Remove the temporary copies in the candidates folder that are no longer needed: after an export,
    a withdrawal, a refusal, a closed Jarvis or `ttl`. Only names this file wrote down are touched, and
    each row keeps what was removed. Gives {"removed": [names], "expired": [ids]}."""
    folder = Path(folder)
    removed, expired = [], []
    rows = store.execute("SELECT id, status, checked, interrupted, stage, folders, made, exported, cleanup "
                         "FROM candidates").fetchall()
    for candidate_id, status, checked, interrupted, stage, folders, made, exported, done in rows:
        folders = json.loads(folders or "[]")
        old = made + ttl <= now
        if old and status == "proposed":
            change(store, candidate_id, status="expired", changed=now)
            expired.append(candidate_id)
        live = (status in ("proposed", "evaluated") and checked and not interrupted and stage == "kept"
                and exported is None and not old)
        names = folders[:-1] if live else [*folders, f"{candidate_id}.patch"]
        gone = [name for name in dict.fromkeys(names) if remove(folder, name)]
        if gone or (not live and done is None):
            before = json.loads(done)["removed"] if done else []
            change(store, candidate_id, cleanup=json.dumps({"at": now, "removed": [*before, *gone]}))
        removed += gone
    return {"removed": removed, "expired": expired}


def recover(store, now) -> list:
    """After a restart: what was in the middle of being collected stays unapproved. It can be revised
    once or withdrawn; it is never taken as checked. Gives the ids."""
    ids = [row[0] for row in store.execute("SELECT id FROM candidates WHERE stage='collecting'")]
    for candidate_id in ids:
        change(store, candidate_id, stage="interrupted", interrupted=1, checked=0, status="proposed",
               decision="not checked", rule="INTERRUPTED", why=INTERRUPTED, changed=now)
    return ids


def listing(store) -> list:
    """Every candidate for the window, newest first."""
    ids = store.execute("SELECT id FROM candidates ORDER BY made DESC, rowid DESC").fetchall()
    return [candidate(store, row[0]) for row in ids]


def side_by_side(store) -> dict:
    """One accepted and one blocked candidate, the newest of each, to show what the rules do."""
    rows = listing(store)
    accepted = [one for one in rows if one["checked"] and one["status"] in ("proposed", "evaluated")]
    blocked = [one for one in rows if one["status"] == "rejected"]
    return {"accepted": accepted[0] if accepted else None, "blocked": blocked[0] if blocked else None}

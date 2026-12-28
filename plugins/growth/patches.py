"""The workshop's rules for a proposed patch. Trusted code: it reads the patch as text, checks
it against the job and the clean source, and puts the result into a new folder. It never runs it."""
import ast
import hashlib
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

POLICY_REVISION = "patches-1"
MOST_BYTES = 256 * 1024
MOST_LINES = 300
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# This PC's own line-end setting must not rewrite what a patch says.
GIT_APPLY = ("git", "-c", "core.autocrlf=false", "apply")

# Never changed by the workshop, whatever a job allows. A name ending in "/" is a whole folder.
PROTECTED = (
    "brain/confirm.py", "brain/tool_bridge.py", "brain/intelligence.py", "core/approvals.py", "core/actions.py",
    "core/secrets.py", "core/usage.py", "core/privacy.py", "core/phone_pin.py", "core/providers.py", "core/llm.py",
    "core/manifest.py", "core/build.py", "core/change_lock.py", "core/growth_start.py", "plugins/updates/", "plugins/growth/", ".github/", "CLAUDE.md",
    "tests/conftest.py", "tests/test_approval_paths.py", "tests/fixtures/", "tests/routing_harness.py",
    "scripts/", "installer/", "packaging/", "build.ps1", "jarvis.spec", "pyproject.toml", "requirements.txt", "requirements.lock",
    "setup.py", "setup.cfg", "pytest.ini", "tox.ini", "ruff.toml", "MANIFEST.in",
)
PROTECTED_NAMES = ("conftest.py", "plugin.json", "__main__.py", "sitecustomize.py", "usercustomize.py")
RESERVED = {"con", "prn", "aux", "nul"} | {f"{name}{n}" for name in ("com", "lpt") for n in range(1, 10)}
SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*\Z")
NEW_TEST = re.compile(r"tests/test_growth_[a-z0-9_]{1,60}\.py\Z")
HEADERS = ("index ", "--- ", "+++ ", "new file mode 100644")
TEST_MODULES = {"pytest", "math", "datetime", "decimal", "fractions", "json", "re", "itertools", "collections",
                "dataclasses", "string", "textwrap", "enum", "typing"}
NO_NETWORK = {"socket", "urllib", "http", "requests", "httpx", "aiohttp", "subprocess", "ctypes", "ftplib",
              "smtplib", "telnetlib", "websockets", "multiprocessing"}
NOT_IN_A_TEST = {"skip", "skipif", "xfail", "importorskip", "exit", "eval", "exec", "compile", "__import__", "open",
                 "input", "breakpoint", "globals", "setattr", "delattr", "collect_ignore", "collect_ignore_glob",
                 "pytest_plugins", "usefixtures"}
PROFILE = re.compile(r"APPDATA|USERPROFILE|expanduser|Path\.home|\.claude|keyring|\.ssh|getpass", re.IGNORECASE)


class Rejected(Exception):
    """The patch may not be used. code is one of the names in WHY."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


WHY = {
    "TOO_LARGE": "The patch is larger than the workshop reads.",
    "MALFORMED": "The patch isn't a plain text diff the workshop can read.",
    "NOT_PLAIN": "It changes more than the text of ordinary files (a rename, a link, a mode or a binary file).",
    "BAD_PATH": "It names a path that isn't a plain file inside the project.",
    "PROTECTED": "It touches a file the workshop may never change.",
    "OUTSIDE_JOB": "It changes a file this job doesn't cover.",
    "OLD_TEST": "It changes a test that already exists. The workshop may only add its one new test.",
    "TOO_MANY_LINES": "It adds and removes more than 300 lines.",
    "NEW_DEPENDENCY": "It needs a package the project doesn't use yet. That is for you to review first.",
    "EMPTY_TEST": "Its test can't fail: no real check in it, or it is skipped.",
    "TEST_REACHES_OUT": "Its test uses something a test of this kind may not use.",
    "NETWORK": "It adds code that reaches the network or starts programs.",
    "PROFILE": "It adds code that looks into your user folder or your keys.",
    "DOES_NOT_APPLY": "It doesn't fit the clean source it was made for.",
    "DIFFERENT_RESULT": "Applying it changed something other than what it says.",
}


@dataclass(frozen=True)
class Change:
    path: str
    new: bool
    added: int
    removed: int
    lines: tuple  # the added lines, without the "+"


def protected(path: str) -> bool:
    low = path.lower()
    for name in PROTECTED:
        if low == name.lower() or (name.endswith("/") and low.startswith(name.lower())):
            return True
    return low.rsplit("/", 1)[-1] in PROTECTED_NAMES


def safe(path: str) -> bool:
    """A plain relative path of plain names: nothing absolute, hidden, upward or odd."""
    if not path or len(path) > 200 or path != path.strip():
        return False
    parts = path.split("/")
    return all(SEGMENT.match(part) and not part.endswith(".") and part.split(".")[0].lower() not in RESERVED
               for part in parts)


def read(text: str) -> list[Change]:
    """The files a diff changes, or Rejected. Only "diff --git" patches of text files."""
    if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > MOST_BYTES:
        raise Rejected("TOO_LARGE")
    if not text.strip() or "\x00" in text or "\r" in text:
        raise Rejected("MALFORMED")
    changes, current, in_hunk = [], None, False
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            match = re.fullmatch(r"diff --git a/(\S+) b/(\S+)", line)
            if not match:
                raise Rejected("BAD_PATH")
            if match[1] != match[2]:
                raise Rejected("NOT_PLAIN", "a rename")
            current = {"path": match[1], "new": False, "added": 0, "removed": 0, "lines": []}
            changes.append(current)
            in_hunk = False
        elif current is None:
            if line.strip():
                raise Rejected("MALFORMED")
        elif line.startswith("@@ "):
            in_hunk = True
        elif not in_hunk:
            if not line.startswith(HEADERS):
                raise Rejected("NOT_PLAIN", line.split(" ")[0][:20])
            if line.startswith("new file mode"):
                current["new"] = True
            if line.startswith(("--- ", "+++ ")) and line[4:] not in ("/dev/null", "a/" + current["path"],
                                                                      "b/" + current["path"]):
                raise Rejected("NOT_PLAIN", "a rename")
        elif line.startswith("+"):
            current["added"] += 1
            current["lines"].append(line[1:])
        elif line.startswith("-"):
            current["removed"] += 1
        elif line and not line.startswith((" ", "\\ No newline")):
            raise Rejected("MALFORMED")
    if not changes or any(one["added"] + one["removed"] == 0 for one in changes):
        raise Rejected("MALFORMED")
    paths = [one["path"] for one in changes]
    if not all(safe(path) for path in paths) or len({path.lower() for path in paths}) != len(paths):
        raise Rejected("BAD_PATH")
    return [Change(one["path"], one["new"], one["added"], one["removed"], tuple(one["lines"])) for one in changes]


def files_of(tree: Path) -> dict[str, Path]:
    return {path.relative_to(tree).as_posix(): path for path in sorted(tree.rglob("*")) if path.is_file()}


def allowed_problem(paths, new_test: str) -> str | None:
    """Why a job itself may not be made: its own list can't open what is always closed."""
    if not NEW_TEST.match(new_test) or protected(new_test):
        return "The new test needs a name like tests/test_growth_<what>.py."
    if not paths or len(paths) > 5:
        return "Name one to five source files."
    for path in paths:
        if not isinstance(path, str) or not safe(path):
            return "A source file needs a plain path inside the project."
        if protected(path) or path.startswith("tests/"):
            return f"{path} is never changed by the workshop."
    return None


def check(changes: list[Change], job: dict, base: Path):
    """Is every change inside the job, outside what is always closed, and small enough?"""
    there = files_of(base)
    low = {path.lower(): path for path in there}
    for change in changes:
        path = change.path
        if protected(path):
            raise Rejected("PROTECTED", path)
        if path == job["new_test"]:
            if not change.new or path.lower() in low:
                raise Rejected("OLD_TEST", path)
            continue
        if path.startswith("tests/") or path.rsplit("/", 1)[-1].startswith("test_"):
            raise Rejected("OLD_TEST", path)
        if path not in job["allowed_source"]:
            raise Rejected("OUTSIDE_JOB", path)
        if change.new or low.get(path.lower()) != path or there[path].is_symlink():
            raise Rejected("BAD_PATH", path)
        for part in Path(path).parents:
            if (base / part).is_symlink():
                raise Rejected("BAD_PATH", path)
    if sum(change.added + change.removed for change in changes) > MOST_LINES:
        raise Rejected("TOO_MANY_LINES")
    for change in changes:
        text = "\n".join(change.lines)
        if PROFILE.search(text):
            raise Rejected("PROFILE", change.path)
        if change.path != job["new_test"]:
            check_source(change, base)


def imported(text: str) -> set[str]:
    """The top-level names a piece of Python imports; lines that don't parse are read as text."""
    found = set()
    for line in text.split("\n"):
        match = re.match(r"\s*(?:from\s+([A-Za-z_][\w.]*)\s+import|import\s+([A-Za-z_][\w.]*(?:\s*,\s*[A-Za-z_][\w.]*)*))", line)
        if match:
            names = [match[1]] if match[1] else re.split(r"\s*,\s*", match[2])
            found |= {name.split(".")[0] for name in names}
    return found


def check_source(change: Change, base: Path):
    new = imported("\n".join(change.lines)) - imported((base / change.path).read_text("utf-8", "replace"))
    if new & NO_NETWORK:
        raise Rejected("NETWORK", ", ".join(sorted(new & NO_NETWORK)))
    unknown = sorted(name for name in new if name not in sys.stdlib_module_names
                     and not (base / name).is_dir() and not (base / f"{name}.py").is_file())
    if unknown:
        raise Rejected("NEW_DEPENDENCY", ", ".join(unknown))


def check_test(source: str, base: Path):
    """A new test must be able to fail: real checks, nothing skipped, nothing reaching out."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        raise Rejected("EMPTY_TEST", "it doesn't parse") from None
    tests = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]
    if not tests or any(not isinstance(node, (ast.FunctionDef, ast.Import, ast.ImportFrom, ast.Expr, ast.Assign))
                        for node in tree.body):
        raise Rejected("EMPTY_TEST", "no plain test functions")
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name.split(".")[0] for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or ".").split(".")[0]] if not node.level else ["."]
        for name in names:
            ours = (base / name).is_dir() or (base / f"{name}.py").is_file()
            if name in NO_NETWORK or not (name in TEST_MODULES or ours):
                raise Rejected("TEST_REACHES_OUT", name)
        word = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else (
            node.name if isinstance(node, ast.FunctionDef) else "")
        if word in NOT_IN_A_TEST or word.startswith("pytest_") or (word.startswith("__") and word != "__name__"):
            raise Rejected("EMPTY_TEST" if word in ("skip", "skipif", "xfail") else "TEST_REACHES_OUT", word)
    for test in tests:
        checks = [node for node in ast.walk(test) if isinstance(node, ast.Assert)]
        if not checks or any(isinstance(node.test, ast.Constant) for node in checks) or test.decorator_list and any(
                "parametrize" not in ast.unparse(mark) for mark in test.decorator_list):
            raise Rejected("EMPTY_TEST", test.name)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tree_digest(tree: Path) -> str:
    """One fingerprint of every file under a folder."""
    whole = hashlib.sha256()
    for name, path in files_of(tree).items():
        if "__pycache__" not in name and ".pytest_cache" not in name:
            whole.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return whole.hexdigest()


def git_counts(text: str, folder: Path) -> dict[str, tuple]:
    """What git itself reads in the patch: {path: (added, removed)}. The second reader."""
    done = subprocess.run(check=False, args=[*GIT_APPLY, "--numstat", "-"], input=text.encode("utf-8"), cwd=folder,
                          capture_output=True, timeout=30, creationflags=NO_WINDOW)
    if done.returncode:
        raise Rejected("MALFORMED")
    counts = {}
    for line in done.stdout.decode("utf-8", "replace").splitlines():
        added, removed, path = line.split("\t", 2)
        if not added.isdigit():
            raise Rejected("NOT_PLAIN", "a binary file")
        counts[path] = (int(added), int(removed))
    return counts


def materialize(text: str, job: dict, base: Path, into: Path) -> dict:
    """Check the patch and put base + patch into the new folder `into`. Gives the manifest:
    {"digest", "tree", "files": {path: {"added", "removed", "new"}}}. Raises Rejected."""
    changes = read(text)
    check(changes, job, base)
    if git_counts(text, base) != {one.path: (one.added, one.removed) for one in changes}:
        raise Rejected("MALFORMED", "two readers disagree")
    shutil.copytree(base, into, symlinks=False)
    done = subprocess.run(check=False, args=[*GIT_APPLY, "--whitespace=nowarn", "-"], input=text.encode("utf-8"), cwd=into,
                          capture_output=True, timeout=30, creationflags=NO_WINDOW)
    if done.returncode:
        raise Rejected("DOES_NOT_APPLY")
    before, after = files_of(base), files_of(into)
    differs = {name for name in before.keys() | after.keys()
               if name not in before or name not in after or before[name].read_bytes() != after[name].read_bytes()}
    if differs != {one.path for one in changes} or any(after[name].is_symlink() for name in differs if name in after):
        raise Rejected("DIFFERENT_RESULT")
    if job["new_test"] in differs:
        check_test(after[job["new_test"]].read_text("utf-8"), base)
    elif job.get("category") != "simplify":
        raise Rejected("EMPTY_TEST", "no new test")
    return {"digest": digest(text), "tree": tree_digest(into),
            "files": {one.path: {"added": one.added, "removed": one.removed, "new": one.new} for one in changes}}

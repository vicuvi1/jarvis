"""What a review may look at, and what a built app knows about its own source.

A source checkout is read through one list (`allowed`): Jarvis's own code folders and file kinds, never
data, logs, keys, build products or links. Nothing here clones, downloads or looks elsewhere on the PC.

An installed app has no source. When it is built from a trusted checkout, `write` (scripts/review_manifest.py,
jarvis.spec) puts a small file next to BUILD: which files there were (path and a hash, no text), their public
names, the rule ids and the findings of the checks at build time, and the exact build it belongs to. At run
time `usable` says whether that file is this build's; what it holds is shown as build evidence, never as a
fresh look at the source.
"""
import ast
import hashlib
import json
import re
import sys
import time
from pathlib import Path

from core import build

VERSION = 1
NAME = "REVIEW.json"
FOLDERS = ("core", "brain", "voice", "ui", "plugins", "tests", "scripts", "android/app/src")
FILES = ("pyproject.toml", "jarvis.spec", "jarvis.pyw")
KINDS = (".py", ".js", ".css", ".html", ".json", ".kt", ".toml", ".spec", ".xml")
NEVER = ("__pycache__", "node_modules", "build", "data", "logs", "phone", "fonts", "models")
PRIVATE = re.compile(r"secret|credential|token|password|keystore|\.env|\.pem|\.key", re.IGNORECASE)
LARGEST = 400_000  # bytes: larger files are data, not code
MOST_FILES = 6000
RUNNING_FROM = None if getattr(sys, "frozen", False) else build.ROOT  # a run from source is its own checkout

FINDING = ("rule", "component", "build", "kind", "where", "observed", "consequence", "confidence", "proposal",
           "test", "fingerprint", "evidence")
FINDING_KINDS = ("code", "ui", "design", "conversation")
CONFIDENCE = ("verified", "needs_verification", "opinion")
LONGEST = 600  # characters of one field
MACHINE_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/]|~)|\\Users\\|/home/|/Users/")


def fits(finding) -> bool:
    """A finding as the checks promise it: every field, short, of a known kind, and never a path of this PC."""
    if not isinstance(finding, dict) or any(key not in finding for key in FINDING):
        return False
    texts = [finding[key] for key in FINDING if key != "evidence"]
    evidence = finding["evidence"]
    if not all(isinstance(text, str) and len(text) <= LONGEST for text in texts) or not finding["fingerprint"]:
        return False
    if not isinstance(evidence, list) or len(evidence) > 12 or not all(
            isinstance(one, str) and len(one) <= 200 for one in evidence):
        return False
    return (finding["kind"] in FINDING_KINDS and finding["confidence"] in CONFIDENCE
            and not MACHINE_PATH.search(finding["where"]))


def allowed(root: Path) -> list[tuple[str, str]]:
    """Every file of the checkout a review may read, as (path from the root, hash of its bytes)."""
    found = []
    for start in [root / folder for folder in FOLDERS] + [root / name for name in FILES]:
        files = [start] if start.is_file() else sorted(start.rglob("*")) if start.is_dir() else []
        for file in files:
            inside = file.relative_to(root)
            if (len(found) >= MOST_FILES or file.is_symlink() or not file.is_file() or file.suffix not in KINDS
                    or any(part in NEVER or part.startswith(".") for part in inside.parts)
                    or PRIVATE.search(file.name) or file.stat().st_size > LARGEST):
                continue
            found.append((inside.as_posix(), hashlib.sha256(file.read_bytes()).hexdigest()[:16]))
    return sorted(set(found))


def public_names(file: Path) -> list[str]:
    try:
        tree = ast.parse(file.read_text(encoding="utf-8"))
    except (SyntaxError, ValueError, OSError):
        return []
    return sorted(node.name for node in tree.body
                  if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and not node.name.startswith("_"))


def digest(made: dict) -> str:
    plain = json.dumps({key: value for key, value in made.items() if key != "digest"}, sort_keys=True)
    return hashlib.sha256(plain.encode()).hexdigest()


def make(root: Path, build_id: str, sources: list, clean: bool) -> dict:
    """The manifest for this checkout, with what each source finds in it now. sources: (name, review)."""
    paths = dict(allowed(root))
    findings, checked = [], []
    for name, review in sources:
        try:
            result = review({"root": root, "build": build_id, "area": "all", "cache": {}, "stop": lambda: False,
                             "deadline": None, "kind": "build"})
        except Exception as error:  # noqa: BLE001 - a broken check must not stop the build
            checked.append({"check": name, "what": f"This check failed ({type(error).__name__})", "reused": False})
            continue
        findings += [one for one in result.get("findings", []) if fits(one)]
        checked += result.get("checked", [])
    made = {
        "version": VERSION, "build": build_id.split("+")[0], "clean": clean, "made": int(time.time()),
        "files": len(paths), "paths": paths,
        "symbols": {path: names for path in paths if path.endswith(".py") and (names := public_names(root / path))},
        "rules": sorted({one["rule"] for one in findings}), "findings": findings, "checked": checked,
        "counts": {kind: sum(one["kind"] == kind for one in findings) for kind in FINDING_KINDS
                   if any(one["kind"] == kind for one in findings)},
    }
    return made | {"digest": digest(made)}


def usable(made, build_id: str) -> str:
    """"" when this manifest is the running build's own, else why not, in plain words."""
    if not isinstance(made, dict) or made.get("unusable"):
        return "This build has no review manifest."
    if made.get("version", 0) > VERSION:
        return "The review manifest is of a newer kind than this Jarvis reads."
    if made.get("digest") != digest(made):
        return "The review manifest was changed after it was made."
    if made.get("build") != build_id.split("+")[0]:
        return "The review manifest belongs to another build."
    return ""


def write(folder: Path, root: Path = build.ROOT, build_id: str | None = None) -> Path:
    """REVIEW.json for a built app (jarvis.spec, scripts/review_manifest.py). Never fails the build: a
    manifest that couldn't be made says so, and the app then reports limited coverage."""
    from plugins.growth import reviews

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / NAME
    try:
        build_id = build_id or build.stamp(folder, root).read_text(encoding="utf-8")
        made = make(root, build_id, reviews.sources(), clean="+" not in build_id)
    except Exception as error:  # noqa: BLE001
        made = {"version": VERSION, "unusable": type(error).__name__}
    path.write_text(json.dumps(made, sort_keys=True), encoding="utf-8")
    return path


def read(path: Path) -> dict | None:
    try:
        made = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return made if isinstance(made, dict) else None


def packed() -> dict | None:
    """The manifest that came with this app, from where BUILD is."""
    for folder in (Path(getattr(sys, "_MEIPASS", build.ROOT)), build.ROOT):
        if (folder / NAME).is_file():
            return read(folder / NAME)
    return None


def is_dirty(root: Path) -> bool | None:
    """Uncommitted changes in the checkout; None when git can't say."""
    try:
        return bool(build.git_output(root, "status", "--porcelain", "--untracked-files=no"))
    except Exception:  # noqa: BLE001 - no git, or no real repository
        return None


def revision(root: Path) -> str:
    try:
        return build.git_output(root, "rev-parse", "--short=7", "HEAD")
    except Exception:  # noqa: BLE001
        return build.git_commit(root / ".git") or ""


def checkout(root, build_id: str) -> dict:
    """A folder the owner named, checked: {"root": the folder or None, "same": it is exactly the running
    build's source, "why": what is wrong with it}. Only a Jarvis checkout counts; nothing is changed in it."""
    root = Path(root) if root else None
    if not root or not root.is_dir():
        return {"root": None, "same": False, "why": "The source folder isn't there."}
    try:
        project = (root / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        project = ""
    if not re.search(r'(?m)^name = "jarvis"$', project) or not (root / "core" / "build.py").is_file() or not (root / ".git").exists():
        return {"root": None, "same": False, "why": "That folder is not a Jarvis source checkout."}
    at, running = revision(root), build_id.split("+")[0]
    same = bool(at) and at[:len(running)] == running[:len(at)] and "+" not in build_id and is_dirty(root) is False
    return {"root": root, "same": same, "why": "" if same else "The source is at another version than the running build."}


def coverage(source: dict | None, problem: str) -> dict:
    """What a review can see, in words. source: `checkout`'s answer or None; problem: `usable`'s."""
    if source and source["root"]:
        if source["same"]:
            return {"state": "running_build", "words": "Checked against the source of the running build"}
        return {"state": "source_ahead", "words": "Source version differs"}
    if not problem:
        return {"state": "build_only", "words": "Build evidence only"}
    why = source["why"] if source else "No source folder is chosen."
    return {"state": "limited", "words": f"Limited coverage: only what the running app can check itself. {why} {problem}"}

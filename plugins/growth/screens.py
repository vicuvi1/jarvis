"""Growth's eyes: Jarvis's own screens, walked in a browser that is not this app.

The journeys (ui_review.py) need a real browser. This file starts one in a process of its own, on a copy of
the source, and reads back what it found:

  - the copy holds only the files a build would carry (source_policy "manifest") plus the two folders of
    pages as they are; never Git's history, data, logs or anything that looks like a key;
  - the process gets its own empty folders for settings and temporary files, no API keys in its environment
    and a browser whose every request to the network ends at a dead address; the pages talk to a stand-in, never to this app;
  - nothing of the copy is imported into Jarvis. What comes back is JSON, checked field by field.

This is a separate process with an empty profile, not a sandbox: the Python harness comes from the running
installation. The selected checkout supplies static browser assets only. A candidate is never run this way; only its stylesheets are laid over the copy (`overlay`),
where they run inside the browser and nowhere else.

It works when Jarvis runs from source with Playwright installed. Otherwise `available` says what is missing
and the review falls back to what the build walked, or says the screens were not tested.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from plugins.growth import findings, runtimes, source_policy, ui_review

SCRIPT = "scripts/review_journeys.py"
PAGES = ("ui/web", "plugins/companion/web")  # copied whole: fonts and pictures decide how wide a word is
LAID_OVER = (".css",)  # the only kind of file a candidate may put over the copy
WALK_SECS = 100
STATES = ("checked", "skipped", "incomplete", "failed")
ENV_KEPT = ("SystemRoot", "SystemDrive", "PATH", "PATHEXT", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "windir",
            "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG", "DISPLAY", "XAUTHORITY")


def available(root) -> str:
    """ "" when the screens can be walked now, else the one thing that is missing, for the owner."""
    if getattr(sys, "frozen", False):
        return "The installed app has no browser to drive. The screens are tested when Jarvis runs from its source."
    if not root or not (Path(root) / SCRIPT).is_file():
        return "The screens are tested from Jarvis's source folder, and none is chosen."
    if importlib.util.find_spec("playwright") is None:
        return "Playwright is not installed in this Python, so no browser can be driven."
    return ""


def browsers() -> str:
    """Where Playwright keeps its browsers on this PC, so the walk finds them from its empty profile."""
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return os.environ["PLAYWRIGHT_BROWSERS_PATH"]
    home = os.environ.get("LOCALAPPDATA") if sys.platform == "win32" else str(Path.home() / ".cache")
    return str(Path(home) / "ms-playwright") if home else ""


def copy(root: Path, into: Path, overlay: Path | None = None, *, harness: Path | None = None) -> dict:
    """The source as a build would carry it, plus the pages, in `into`. {"digest", "files", "laid_over"}."""
    root, whole, count, laid = Path(root), hashlib.sha256(), 0, []
    wanted = [path for folder in source_policy.PURPOSES["manifest"]["folders"] for path in sorted((root / folder).rglob("*"))
              if path.is_file() and source_policy.allowed(root, path, "manifest")]
    pages = [path for folder in PAGES for path in sorted((root / folder).rglob("*")) if path.is_file() and not path.is_symlink()]
    if harness is not None:
        # Never import Python from a selected checkout, even for the baseline.
        wanted = [path for folder in source_policy.PURPOSES["manifest"]["folders"]
                  for path in sorted((harness / folder).rglob("*.py"))
                  if source_policy.allowed(harness, path, "manifest")]
        pages = [path for path in pages if path.suffix.lower() in
                 {".js", ".css", ".html", ".svg", ".woff", ".woff2", ".ttf", ".png", ".jpg", ".webp", ".ico", ".json"}]
    for path in dict.fromkeys(wanted + pages):
        base = harness if harness and path.suffix == ".py" else root
        if not path.resolve().is_relative_to(base.resolve()):
            continue
        name = path.relative_to(base).as_posix()
        source = path
        if overlay and path.suffix in LAID_OVER and name.startswith(PAGES) and (Path(overlay) / name).is_file():
            source = Path(overlay) / name
            if source.is_symlink() or not source.resolve().is_relative_to(Path(overlay).resolve()):
                raise ValueError("Candidate stylesheet must be inside its own tree")
            if source.read_bytes() != path.read_bytes():
                laid.append(name)
        target = into / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        whole.update(f"{name}\0{hashlib.sha256(target.read_bytes()).hexdigest()}\n".encode())
        count += 1
    if harness is not None:
        # The manifest deliberately excludes core/secrets.py. Keep the vault unreachable.
        (into / "core/secrets.py").write_text(
            "class Secrets:\n    def __init__(self, owner): pass\n    def get(self, key): return None\n", encoding="utf-8")
    return {"digest": whole.hexdigest(), "files": count, "laid_over": laid}


def environment(profile: Path) -> dict:
    """What the walking process gets from this PC: where Windows and the browsers are, a profile of its own."""
    kept = {name: os.environ[name] for name in ENV_KEPT if name in os.environ}
    if sys.platform == "linux":
        kept.update(PYNPUT_BACKEND="dummy", PYSTRAY_BACKEND="dummy")
    for name in ("HOME", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        kept[name] = str(profile / "home")
    for name in ("TEMP", "TMP"):
        kept[name] = str(profile / "temp")
    if sys.platform == "win32":
        kept["USERPROFILE"] = str(profile / "home")
    for made in ("home", "temp"):
        (profile / made).mkdir(exist_ok=True)
    if sys.platform == "win32":  # without it Edge can't tell its own profile folder and won't be controlled
        (profile / "home" / "AppData" / "Local").mkdir(parents=True, exist_ok=True)
    return kept | {"PLAYWRIGHT_BROWSERS_PATH": browsers(), "JARVIS_NO_WINDOWS_TASKS": "1", "PYTHONDONTWRITEBYTECODE": "1",
                   "PYTHONIOENCODING": "utf-8"}


def read(text: str, area: str, build: str) -> dict | None:
    """What the walk printed, with only what a walk can say; None when it isn't that."""
    try:
        told = json.loads(text)
    except ValueError:
        return None
    if type(told) is not dict or type(told.get("findings")) is not list or type(told.get("checked")) is not list:
        return None
    mine = {journey["id"] for journey in ui_review.JOURNEYS if area in ("all", journey["area"])}
    checked = [{"check": one["check"], "what": str(one.get("what") or "")[:400], "reused": False, "state": one.get("state", "checked")}
               for one in told["checked"] if type(one) is dict and one.get("check") in mine and one.get("state", "checked") in STATES]
    if {one["check"] for one in checked} != mine:
        return None
    found = [one | {"build": build} for one in told["findings"] if type(one) is dict and not findings.problems(one | {"build": build})]
    return {"findings": found, "checked": checked, "rejected": len(told["findings"]) - len(found)}


def walk(root, area: str = "all", build: str = "unknown", stop=lambda: False, pictures: Path | None = None,
         overlay: Path | None = None, timeout: float = WALK_SECS, run=None) -> dict:
    """Walks the journeys of an area on a copy of the source, in a process of its own.
    {"state": "walked" | "unavailable" | "failed", "why", "findings", "checked", "snapshot", "files", "secs",
    "laid_over"}. A walk that broke or ran out of time says "failed" and claims nothing: no finding, no pass."""
    missing = available(root)
    if missing:
        return {"state": "unavailable", "why": missing, "findings": [], "checked": [], "snapshot": "", "files": 0, "secs": 0.0, "laid_over": []}
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="jarvis-screens-") as folder:
        tree, profile = Path(folder) / "source", Path(folder) / "profile"
        profile.mkdir()
        made = copy(Path(root), tree, overlay, harness=Path(__file__).resolve().parents[2])
        about = {"snapshot": made["digest"][:12], "files": made["files"], "laid_over": made["laid_over"]}
        command = [sys.executable, "-I", "-X", "utf8", str(tree / SCRIPT), "--area", area, "--offline"]
        if pictures:
            command += ["--pictures", str(pictures)]
        code, out = (run or started)(command, tree, environment(profile), timeout, stop)
    secs = round(time.monotonic() - began, 1)
    told = read(out, area, build) if code == 0 else None
    if told is None:
        why = ("The walk was stopped." if code == "stopped" else f"The walk took longer than {int(timeout)} seconds." if code == "timeout"
               else "The browser could not finish the walk.")
        return {"state": "failed", "why": why, "findings": [], "checked": [], "secs": secs} | about
    return {"state": "walked", "why": "", "secs": secs} | told | about


def started(command, tree: Path, env: dict, timeout: float, stop) -> tuple:
    """Runs the walk and returns (its exit code, or "timeout" / "stopped"; what it printed). Whatever it
    started is ended with it."""
    process = subprocess.Popen(command, cwd=str(tree), **{**runtimes.quiet_kwargs(), "env": env, "stdout": subprocess.PIPE,
                                                          "stderr": subprocess.PIPE})
    deadline, out = time.monotonic() + timeout, b""
    try:
        while True:
            try:
                out, wrong = process.communicate(timeout=1)
                if process.returncode:
                    sys.stderr.write(wrong.decode("utf-8", "replace")[-2000:]) if os.environ.get("JARVIS_SCREENS_DEBUG") else None
                return process.returncode, out.decode("utf-8", "replace")
            except subprocess.TimeoutExpired:
                if stop() or time.monotonic() > deadline:
                    return ("stopped" if stop() else "timeout"), ""
    finally:
        if process.poll() is None:
            runtimes.kill_tree(process, runtimes.own_group(process))
            process.wait(runtimes.KILL_WAIT)


AREA_BY_RULE = {("phone.", "calls."): "phone calls", ("voice.", "timing."): "voice", ("settings.", "providers.", "models."): "setup",
                ("growth.",): "growth"}


def area_of(finding: dict) -> str:
    """Which journeys can see this finding again: those of its area, or all of them when its rule doesn't say."""
    rule = str(finding.get("rule") or "")
    return next((area for starts, area in AREA_BY_RULE.items() if rule.startswith(starts)), "all")


def compare(root, candidate_tree, finding: dict, stop=lambda: False, build: str = "unknown", pictures: Path | None = None,
            run=None) -> dict:
    """The same journeys before and with a candidate's stylesheets: what prepare.py's "screens" asks for.
    Both sides are walked now, on the same copy of the source, one after the other."""
    area = area_of(finding)
    sides, shown = {}, {"base": [], "candidate": []}
    for name, overlay in (("base", None), ("candidate", candidate_tree)):
        if stop():
            return {"state": "failed", "why": "The walk was stopped.", "secs": 0.0}
        folder = pictures / name if pictures else None
        sides[name] = walk(root, area, build, stop, folder, overlay, run=run)
        if sides[name]["state"] != "walked":
            return {"state": sides[name]["state"], "why": sides[name]["why"], "secs": sides[name]["secs"]}
        shown[name] = sorted(path.name for path in folder.glob("*.png")) if folder and folder.is_dir() else []
    if not sides["candidate"]["laid_over"]:
        return {"state": "failed", "why": "The candidate changed no stylesheet of the pages.", "secs": sides["base"]["secs"]}
    return {"state": "walked", "why": "", "secs": round(sides["base"]["secs"] + sides["candidate"]["secs"], 1), "pictures": shown,
            "snapshot": sides["base"]["snapshot"],
            **{name: {"checked": side["checked"], "findings": [one["fingerprint"] for one in side["findings"]]} for name, side in sides.items()}}


def tested(checked: list[dict]) -> dict:
    """ "5 code checks · 0 of 4 screens tested": what a review's checks amount to, for the room."""
    screens = [one for one in checked if str(one.get("check", "")).startswith("journey.")]
    code = [one for one in checked if one not in screens]
    looked = lambda one: ui_review.state_of(one) in ("checked", "reused", "build") or bool(one.get("reused"))
    seen, read = [one for one in screens if looked(one)], [one for one in code if looked(one)]
    from_build = bool(seen) and all(ui_review.state_of(one) == "build" for one in seen)
    missed = next((one.get("what", "") for one in screens if one not in seen), "")
    words = f"{len(read)} code check{'s' if len(read) != 1 else ''} · {len(seen)} of {len(ui_review.JOURNEYS)} screens tested"
    return {"code": len(read), "screens": len(seen), "screens_all": len(ui_review.JOURNEYS), "from_build": from_build,
            "why": missed, "words": words + (" (by the build, not on this PC)" if from_build else "")}

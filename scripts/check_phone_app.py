"""Before a release: is exactly the Android app that belongs to it in the folder "phone"?

    python scripts/check_phone_app.py [version] [--app-commit <commit of the branch phone-app>]

Fails (exit 1) when there is no app, more than one, a file that isn't named Jarvis-<x.y.z>.apk,
an app newer than the release, or an app built from another android/ than the one being released
(then: run scripts/phone_app.py --push). An app of an older version is fine when android/ didn't
change since: the name alone says nothing. What it was built from is in its build record
(Jarvis-<version>.json, written by scripts/phone_app.py); an app from before the record is judged by
dates (--app-commit: android/ must not have changed after that commit).
Prints the file's name, size and SHA-256 and what it was built from, for the release's record. The
signature is the phone's and Android's to check (scripts/phone_app.py verifies it when it builds).
"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
NAME = re.compile(r"Jarvis-(\d+)\.(\d+)\.(\d+)\.apk")


def numbers(version: str) -> tuple:
    return tuple(int(part) for part in version.lstrip("v").split("."))


def check(folder: Path, version: str) -> tuple[Path, str]:
    """The one app file and its SHA-256. Raises ValueError with what is wrong."""
    apps = sorted(folder.glob("*.apk")) if folder.is_dir() else []
    if not apps:
        raise ValueError(f"No Android app in {folder.name}/: run scripts/phone_app.py --push.")
    if len(apps) > 1:
        raise ValueError(f"More than one Android app: {', '.join(app.name for app in apps)}.")
    named = NAME.fullmatch(apps[0].name)
    if not named:
        raise ValueError(f"{apps[0].name} is not named Jarvis-<version>.apk.")
    if tuple(map(int, named.groups())) > numbers(version):
        raise ValueError(f"{apps[0].name} is newer than this release ({version}).")
    if apps[0].stat().st_size < 100_000:
        raise ValueError(f"{apps[0].name} is too small to be the app.")
    return apps[0], hashlib.sha256(apps[0].read_bytes()).hexdigest()


def built_from(app: Path, digest: str, now: dict) -> list[str]:
    """What the app was built from, as lines for the release's record. Raises ValueError when it
    wasn't built from the android/ that is being released.
    now: {"android_tree", "web_tree"} of this checkout, and for an app without a build record
    {"app_time", "android_time", "android_commit"} (seconds; None when unknown)."""
    record = app.with_suffix(".json")
    if not record.is_file():
        lines = ["build record: none (an app from before scripts/phone_app.py wrote one)"]
        if now.get("app_time") is None or now.get("android_time") is None:
            return [*lines, "android/: not compared (give --app-commit to compare by date)"]
        if now["android_time"] > now["app_time"]:
            raise ValueError(f"android/ changed ({now.get('android_commit', '?')[:12]}) after {app.name} was built. "
                             "Run scripts/phone_app.py --push, then release.")
        return [*lines, "android/: no change since the app was put on its branch (compared by date)"]
    facts = json.loads(record.read_text(encoding="utf-8"))
    if facts.get("apk_sha256") != digest:
        raise ValueError(f"{record.name} describes another file than {app.name}. Run scripts/phone_app.py --push.")
    if facts.get("uncommitted"):
        raise ValueError(f"{app.name} was built from android/ with uncommitted changes. Commit, then run "
                         "scripts/phone_app.py --push.")
    if facts.get("android_tree") != now["android_tree"]:
        raise ValueError(f"android/ changed since {app.name} was built from {str(facts.get('source'))[:12]}. "
                         "Run scripts/phone_app.py --push, then release.")
    page = ("same as at the build" if facts.get("web_tree") == now["web_tree"] else
            "changed since the build (fine: the phone page comes from the PC, not from the app)")
    return [f"build record: built from {str(facts.get('source'))[:12]}", f"android/: the same as the app was built from "
            f"(tree {now['android_tree'][:12]})", f"phone page: {page}"]


def git(*args: str) -> str | None:
    done = subprocess.run(["git", *args], cwd=PROJECT, capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def this_checkout(app_commit: str = "") -> dict:
    """The trees of android/ and the phone page here, and for an app without a record the two dates."""
    when = git("log", "-1", "--format=%ct", app_commit) if app_commit else None
    changed = git("log", "-1", "--format=%ct %H", "--", "android")
    return {"android_tree": git("rev-parse", "HEAD:android"), "web_tree": git("rev-parse", "HEAD:plugins/companion/web"),
            "app_time": int(when) if when else None,
            "android_time": int(changed.split()[0]) if changed else None,
            "android_commit": changed.split()[1] if changed else ""}


def main() -> None:
    args = sys.argv[1:]
    app_commit = args[args.index("--app-commit") + 1] if "--app-commit" in args[:-1] else ""
    version = re.search(r'(?m)^version = "([\d.]+)"', (PROJECT / "pyproject.toml").read_text(encoding="utf-8"))[1]
    if args and re.fullmatch(r"v?\d+\.\d+\.\d+", args[0]):  # a tag; a branch name is not one
        version = args[0]
    try:
        app, digest = check(PROJECT / "phone", version)
        lines = built_from(app, digest, this_checkout(app_commit))
    except ValueError as problem:
        sys.exit(str(problem))
    print(f"{app.name}  {app.stat().st_size} bytes  sha256 {digest}")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

"""Builds the Android app that comes with Jarvis: phone/Jarvis-<version>.apk, signed with your own key.

    python scripts/phone_app.py          builds it
    python scripts/phone_app.py --push   also puts it on the branch "phone-app" on GitHub

GitHub builds Jarvis's installer but doesn't have your key, so the release workflow takes the finished app
from that branch. Run it with --push before a release whenever something in android/ changed. The branch
always holds one commit with the app and its build record (Jarvis-<version>.json: which commit and which
android/ it was built from): the history of the app is in android/, not there. The release checks the
record against the tagged android/ (scripts/check_phone_app.py).
The tools are in "android-tools" in your user folder (android/README.md).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
FOLDER = PROJECT / "phone"
TOOLS = Path.home() / "android-tools"
BUILT = PROJECT / "android" / "app" / "build" / "outputs" / "apk" / "release" / "app-release.apk"
BRANCH = "phone-app"


def build() -> Path:
    version = re.search(r'(?m)^version = "([\d.]+)"', (PROJECT / "pyproject.toml").read_text(encoding="utf-8"))[1]
    tools = os.environ | {"JAVA_HOME": str(TOOLS / "jdk"), "ANDROID_HOME": str(TOOLS / "sdk"),
                          "JARVIS_KEYSTORE_PROPERTIES": str(TOOLS / "keys" / "keystore.properties")}
    BUILT.unlink(missing_ok=True)
    gradle = next(TOOLS.glob("gradle-*")) / "bin" / "gradle.bat"
    subprocess.run([str(gradle), "--console=plain", "-q", "testDebugUnitTest", "assembleRelease"],
                   cwd=PROJECT / "android", env=tools, check=True)
    if not BUILT.is_file():  # without the key Gradle names it app-release-unsigned.apk
        sys.exit(f"The app isn't signed: {TOOLS / 'keys' / 'keystore.properties'} is missing.")
    signer = max((TOOLS / "sdk" / "build-tools").iterdir()) / "apksigner.bat"
    subprocess.run([str(signer), "verify", str(BUILT)], env=tools, check=True)
    FOLDER.mkdir(exist_ok=True)
    for old in FOLDER.glob("*.apk"):
        old.unlink()
    return Path(shutil.copy2(BUILT, FOLDER / f"Jarvis-{version}.apk"))


def git(*args: str, given: str = "") -> str:
    done = subprocess.run(["git", *args], cwd=PROJECT, input=given.encode(), capture_output=True, check=True)
    return done.stdout.decode().strip()  # bytes, because Windows would end the file's name with a \r


def record(app: Path) -> Path:
    """What the app was built from, next to it: the commit, the tree of android/ (every native input) and
    of the phone page (which the PC serves, so it is only for comparing), and the file's SHA-256."""
    facts = {"version": app.stem.removeprefix("Jarvis-"), "source": git("rev-parse", "HEAD"),
             "android_tree": git("rev-parse", "HEAD:android"), "web_tree": git("rev-parse", "HEAD:plugins/companion/web"),
             "uncommitted": bool(git("status", "--porcelain", "--", "android")),
             "apk_sha256": hashlib.sha256(app.read_bytes()).hexdigest(), "apk_bytes": app.stat().st_size}
    for old in FOLDER.glob("*.json"):
        old.unlink()
    made = app.with_suffix(".json")
    made.write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
    return made


def push(app: Path, facts: Path):
    """One commit without a past, made without touching the files or the branch you work on."""
    files = "".join(f"100644 blob {git('hash-object', '-w', '--no-filters', str(one))}\t{one.name}\n" for one in (app, facts))
    folder = git("mktree", given=files)
    root = git("mktree", given=f"040000 tree {folder}\t{FOLDER.name}\n")
    commit = git("commit-tree", root, "-m", f"The Android app {app.stem.removeprefix('Jarvis-')}")
    git("push", "origin", f"+{commit}:refs/heads/{BRANCH}")


if __name__ == "__main__":
    made = build()
    noted = record(made)
    print(f"{made} ({made.stat().st_size / 1024 ** 2:.1f} MB), built from {json.loads(noted.read_text())['source'][:12]}")
    if json.loads(noted.read_text())["uncommitted"]:
        print("android/ has changes that aren't committed: commit them and build again before a release.")
    if "--push" in sys.argv:
        push(made, noted)
        print(f"It is on the branch {BRANCH}: the next release takes it along.")

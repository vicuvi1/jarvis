"""Where the workshop runs code it doesn't trust: a Docker container without network, without
the user's files and with hard limits. If that isn't available, nothing is run at all.

Also the packing of the clean source: tracked files of one exact commit, without history."""
import io
import re
import shutil
import subprocess
import tarfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PINNED = re.compile(r"[a-z0-9][a-z0-9._/-]{0,120}@sha256:[0-9a-f]{64}\Z")
COMMIT = re.compile(r"[0-9a-f]{40}\Z")
LIMITS = {"cpus": 2, "memory_mb": 4096, "minutes": 30, "log_bytes": 1024 * 1024, "processes": 256}
LIMITS_MOST = {"cpus": 8, "memory_mb": 16384, "minutes": 120, "log_bytes": 4 * 1024 * 1024, "processes": 1024}
REPORT_MOST = 2 * 1024 * 1024
FREE_DISK = 2 * 1024 ** 3
# Never part of a source snapshot, tracked or not.
LEFT_OUT = re.compile(
    r"(^|/)(\.env[^/]*|\.claude|data|logs|backups|recordings|models|node_modules|__pycache__)(/|$)"
    r"|\.(db|sqlite3?|log|wav|mp3|ogg|npy|onnx|bin|pt|zip|7z|tar|gz|pem|key|pfx|p12)$", re.IGNORECASE)
PRIVATE = {
    "a key": re.compile(r"sk-ant-[\w-]{8,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[bap]-[\w-]{8,}"
                        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer [A-Za-z0-9._-]{24,}"),
    "an email address": re.compile(r"[\w.+-]+@(?!example\.|anthropic\.com)[\w-]+\.[a-z]{2,}", re.IGNORECASE),
    "a user folder": re.compile(r"[A-Za-z]:\\Users\\(?!Public|Default)[^\\\s]+|/home/[a-z][\w-]+/", re.IGNORECASE),
    "a phone number": re.compile(r"\+\d{2}[ -]?\d{3}[ -]?\d{3}[ -]?\d{3}"),
}


class Unavailable(Exception):
    """The place to run code safely isn't there. The text says what is missing."""


@dataclass
class Result:
    exit: int
    seconds: float
    log: str = ""
    report: dict | None = None
    timed_out: bool = False
    image: str = ""
    stopped: bool = False
    extra: dict = field(default_factory=dict)


def private_marks(text: str) -> list[str]:
    """Which kinds of private things a text seems to hold. Never the text itself."""
    return [kind for kind, pattern in PRIVATE.items() if pattern.search(text)]


def git(repo: Path, *args: str) -> bytes:
    done = subprocess.run(check=False, args=["git", "-C", str(repo), *args], capture_output=True, timeout=120, creationflags=NO_WINDOW)
    if done.returncode:
        raise Unavailable("Git couldn't read that source folder.")
    return done.stdout


def head(repo: Path) -> str:
    """The full id of the commit the folder is on. A label or a short id is never enough."""
    commit = git(repo, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    if not COMMIT.match(commit):
        raise Unavailable("Git gave no full commit id.")
    return commit


def snapshot(repo: Path, commit: str, into: Path) -> list[str]:
    """The tracked files of one commit as plain files in `into`: no history, no links, nothing
    from LEFT_OUT, and the bytes as committed whatever this PC does to line ends. Gives the paths
    that were left out."""
    if not COMMIT.match(commit):
        raise Unavailable("A snapshot needs a full commit id.")
    left_out = []
    into.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(git(repo, "-c", "core.autocrlf=false", "archive", "--format=tar", commit))) as archive:
        for member in archive:
            name = member.name
            if not member.isfile() or LEFT_OUT.search(name) or name.startswith(("/", "..")) or ".." in name.split("/"):
                if not member.isdir():
                    left_out.append(name)
                continue
            target = into / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())
    return left_out


def read_report(path: Path) -> dict | None:
    """pytest's own result file as plain numbers and test names. None when it can't be trusted."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) > REPORT_MOST or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        return None
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return None
    cases = []
    for case in root.iter("testcase"):
        outcome, message = "passed", ""
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                outcome = {"failure": "failed"}.get(child.tag, child.tag)
                message = (child.get("message") or "")[:300]
        cases.append({"id": f"{case.get('classname')}::{case.get('name')}", "outcome": outcome, "message": message})
    count = lambda outcome: sum(one["outcome"] == outcome for one in cases)
    return {"tests": len(cases), "passed": count("passed"), "failed": count("failed"), "errors": count("error"),
            "skipped": count("skipped"), "cases": cases}


def client_env() -> dict:
    """What the docker program itself gets from this PC: where Windows is, and nothing else."""
    import os
    return {name: os.environ[name] for name in ("PATH", "SystemRoot", "ProgramData", "ProgramFiles", "TEMP", "TMP",
                                                "USERPROFILE", "HOME", "DOCKER_HOST") if name in os.environ}


class Docker:
    """Runs Python in a container of one prepared image. Jarvis never pulls or builds it."""
    isolated = True
    program = "docker"

    def __init__(self, image: str = "", limits: dict | None = None):
        self.image, self.limits = image, dict(LIMITS, **(limits or {}))

    def ready(self) -> str | None:
        """None, or the one thing that is missing."""
        if not shutil.which(self.program):
            return "Docker isn't installed. The workshop runs nothing without it."
        if not PINNED.match(self.image):
            return "No workshop image is chosen yet. It needs an exact one (name@sha256:…) that is already on this PC."
        try:
            up = subprocess.run(check=False, args=[self.program, "version", "--format", "{{.Server.Version}}"], capture_output=True,
                                timeout=15, env=client_env(), creationflags=NO_WINDOW)
            if up.returncode:
                return "Docker isn't running. Start Docker Desktop; the workshop runs nothing without it."
            there = subprocess.run(check=False, args=[self.program, "image", "inspect", self.image], capture_output=True, timeout=15,
                                   env=client_env(), creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return "Docker doesn't answer. The workshop runs nothing without it."
        return None if there.returncode == 0 else "The workshop image isn't on this PC. Jarvis never downloads it itself."

    def command(self, name: str, tree: Path, out: Path, args: list[str]) -> list[str]:
        """The whole docker call. No network, nobody's files, no rights, hard limits."""
        limits = self.limits
        return [self.program, "run", "--rm", "--name", name, "--pull", "never", "--network", "none",
                "--user", "65534:65534", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--read-only",
                "--tmpfs", "/tmp:rw,nosuid,nodev,size=256m", "--ipc", "none",
                "--cpus", str(limits["cpus"]), "--memory", f"{limits['memory_mb']}m",
                "--memory-swap", f"{limits['memory_mb']}m", "--pids-limit", str(limits["processes"]),
                "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "PYTHONHASHSEED=0",
                "--mount", f"type=bind,source={tree},target=/work,readonly",
                "--mount", f"type=bind,source={out},target=/out",
                "--workdir", "/work", "--entrypoint", "python", self.image, *args]

    def run(self, name: str, tree: Path, args: list[str], timeout: float) -> Result:
        """Python with these arguments inside `tree`, which the container can only read. A pytest
        call gets its result file written to a folder of its own."""
        missing = self.ready()
        if missing:
            raise Unavailable(missing)
        out = tree.parent / f"{tree.name}-out"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir()
        if "pytest" in args:
            args = [*args, "--junitxml=/out/result.xml", "-o", "junit_family=xunit2", "-p", "no:cacheprovider"]
        started = time.monotonic()
        process = subprocess.Popen(self.command(name, tree, out, args), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=client_env(),
                                   creationflags=NO_WINDOW)
        timed_out = False
        try:
            log, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            self.stop(name)
            process.kill()
            log, _ = process.communicate()
        return Result(process.returncode, time.monotonic() - started,
                      log[-self.limits["log_bytes"]:].decode("utf-8", "replace"),
                      read_report(out / "result.xml"), timed_out, self.image)

    def stop(self, name: str):
        """End that container and everything in it. Safe to call for one that is gone."""
        try:
            subprocess.run(check=False, args=[self.program, "kill", name], capture_output=True, timeout=20, env=client_env(),
                           creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def alive(self, name: str) -> bool:
        try:
            done = subprocess.run(check=False, args=[self.program, "ps", "-q", "--filter", f"name=^{name}$"], capture_output=True,
                                  timeout=15, env=client_env(), creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return bool(done.stdout.strip())

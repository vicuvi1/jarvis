# ruff: noqa: F811  (the imported fixtures are used as test arguments)
"""Updating in seconds (0.20.0): the new version is unpacked and tried while Jarvis goes on working,
and then only swapped with the old one."""
import asyncio
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from plugins.updates import install
from plugins.updates.install import installer_result
from plugins.updates.release import UpdateError
from tests.test_first_plugins import confirm, jarvis, say  # noqa: F401
from tests.test_updates import (  # noqa: F401
    FakeGitHub,
    finished,
    installed,
    on_windows,
    release_with_installer,
    updates,
)

ROOT = Path(__file__).parent.parent


@pytest.fixture
def quick(updates, installed, monkeypatch, tmp_path):
    """The built Jarvis 1.2.0 whose newer version can be unpacked. What the installer and the trial
    start do is played here: `ran` has their commands, `codes` how they end."""
    module = sys.modules[type(updates).__module__]
    app = tmp_path / "app"
    (app / "_internal").mkdir(parents=True)
    ran, codes, started = [], {"unpack": 0, "try": 0}, []

    async def run(command, secs):
        what = "try" if command[-1] == "--try" else "unpack"
        ran.append((what, command))
        await asyncio.sleep(0)
        if what == "unpack":
            (app / "next" / "_internal").mkdir(parents=True)
        return codes[what]

    monkeypatch.setattr(install.sys, "executable", str(app / "Jarvis.exe"))
    monkeypatch.setattr(install, "run_in_background", run)
    monkeypatch.setattr(module, "UNPACKS_SINCE", (1, 5))
    monkeypatch.setattr(module, "start_installer", lambda installer, check, unpacked: started.append((installer.name, unpacked)))
    return SimpleNamespace(updates=updates, app=app, ran=ran, codes=codes, started=started)


async def test_the_new_version_is_unpacked_and_tried_before_jarvis_closes(jarvis, quick):
    stages = []
    tell = quick.updates.trying_begins
    quick.updates.trying_begins = lambda: (tell(), stages.append(quick.updates.stage))
    await quick.updates.update()
    await finished(quick.updates)
    (first, unpacking), (second, trying) = quick.ran
    assert (first, second) == ("unpack", "try") and stages == ["trying"]
    assert "/UNPACK=1" in unpacking and f"/DIR={quick.app / 'next'}" in unpacking
    assert trying == [quick.app / "next" / "Jarvis.exe", "--try"]
    assert quick.started == [("JarvisSetup-1.10.0.exe", True)]
    assert install.unpacked_version() == "1.10.0" and quick.updates.state()["quick"]


async def test_a_new_version_that_does_not_start_changes_nothing(jarvis, quick):
    quick.codes["try"] = 1
    await quick.updates.update()
    await finished(quick.updates)
    assert jarvis.announced == ["I tried the new version first and it doesn't start on this PC. Nothing was changed."]
    assert quick.started == [] and not (quick.app / "next").exists() and quick.updates.saved("pending") == ""
    quick.codes |= {"try": 0, "unpack": 4}
    await quick.updates.update()
    await finished(quick.updates)
    assert quick.updates.message == ("The new version couldn't be unpacked: a file couldn't be replaced. "
                                     "Nothing was changed.")
    assert not (quick.app / "next").exists() and quick.updates.state()["stage"] == "failed"


async def test_an_older_version_still_goes_through_its_own_installer(quick, monkeypatch):
    monkeypatch.setattr(sys.modules[type(quick.updates).__module__], "UNPACKS_SINCE", (2,))
    await quick.updates.update()
    await finished(quick.updates)
    assert quick.ran == [] and quick.started == [("JarvisSetup-1.10.0.exe", False)]


async def test_getting_ready_is_off_until_the_user_wants_it_and_never_installs(jarvis, quick, monkeypatch):
    await quick.updates.check()
    assert not quick.updates.busy() and quick.ran == []
    monkeypatch.setattr(quick.updates.ctx.settings, "get", lambda key: key == "get_ready" or None)
    await quick.updates.check()
    assert quick.updates.state()["getting_ready"] and not quick.updates.state()["busy"]
    await finished(quick.updates)
    state = quick.updates.state()
    assert (state["ready"], state["stage"], state["busy"]) == (True, "idle", False)
    assert quick.started == [] and len(jarvis.announced) == 1  # only that it is out
    asked = len(FakeGitHub.requests)
    await quick.updates.check()
    assert not quick.updates.busy() and len(quick.ran) == 2  # it is ready already
    assert (await quick.updates.update()) == "Jarvis 1.10.0 is ready. I will close and start again."
    await finished(quick.updates)
    assert quick.started == [("JarvisSetup-1.10.0.exe", True)] and len(quick.ran) == 2
    assert len(FakeGitHub.requests) == asked + 1  # the check; nothing was downloaded again


async def test_update_now_while_it_is_being_made_ready_installs_the_same_one(quick):
    await quick.updates.look()
    await quick.updates.begin(quick.updates.latest, install=False)
    assert (await quick.updates.update()).startswith("Downloading Jarvis 1.10.0.")
    assert await quick.updates.update() == "I'm already updating."
    await finished(quick.updates)
    assert len(quick.ran) == 2 and quick.started == [("JarvisSetup-1.10.0.exe", True)]


async def test_getting_ready_fails_quietly(jarvis, quick):
    quick.codes["unpack"] = 4
    await quick.updates.look()
    await quick.updates.begin(quick.updates.latest, install=False)
    await finished(quick.updates)
    assert jarvis.announced == [] and quick.updates.state()["stage"] == "idle" and not quick.updates.state()["ready"]


async def test_stop_while_it_unpacks_leaves_nothing_behind(quick, monkeypatch):
    begun = asyncio.Event()

    async def forever(command, secs):
        (quick.app / "next" / "_internal").mkdir(parents=True)
        begun.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(install, "run_in_background", forever)
    await quick.updates.update()
    await asyncio.wait_for(begun.wait(), 5)
    assert quick.updates.state()["stage"] == "unpacking"
    assert (await quick.updates.cancel()).startswith("Stopped.")
    assert not (quick.app / "next").exists() and not quick.updates.busy() and quick.started == []


async def test_only_a_version_that_is_still_newer_is_kept_for_later(monkeypatch, tmp_path):
    monkeypatch.setattr(install.sys, "executable", str(tmp_path / "Jarvis.exe"))
    monkeypatch.setattr(install, "why_not", lambda: "")
    for ready, keep, stays in (("1.10.0", "1.10.0", True), ("1.10.0", "", False), ("", "1.10.0", False),
                               ("1.9.0", "1.10.0", False)):
        (tmp_path / "next").mkdir(exist_ok=True)
        if ready:
            (tmp_path / "next" / "ready.txt").write_text(ready, encoding="utf-8")
        install.clean_up(keep)
        assert (tmp_path / "next").exists() is stays, (ready, keep)
        install.shutil.rmtree(tmp_path / "next", ignore_errors=True)


@on_windows
async def test_a_stopped_program_takes_what_it_started_with_it(tmp_path):
    """The installer starts a second program that does the work."""
    note = tmp_path / "child.txt"
    child = f"import os, time; open({str(note)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    task = asyncio.create_task(install.run_in_background([sys.executable, "-c", parent], 60))
    until = time.monotonic() + 40
    while not (note.exists() and note.read_text()) and time.monotonic() < until:
        await asyncio.sleep(0.05)
    task.cancel()
    await asyncio.wait([task])
    until = time.monotonic() + 10
    while install.psutil.pid_exists(int(note.read_text())) and time.monotonic() < until:
        await asyncio.sleep(0.05)
    assert not install.psutil.pid_exists(int(note.read_text()))


# The real helper with a pretend app: scripts that write down which version started.

def pretend(folder: Path, new_one_runs: bool = True) -> tuple[Path, Path]:
    app, update = folder / "O'Neil app", folder / "update"
    update.mkdir()
    for place, version in ((app, "old"), (app / "next", "new")):
        (place / "_internal").mkdir(parents=True)
        (place / "_internal" / "version.txt").write_text(version, encoding="ascii")
        runs = f'@echo running> "{update}\\running.txt"\n' if version == "old" or new_one_runs else ""
        (place / "Jarvis.cmd").write_text(f"@echo {version}>> \"{folder}\\starts.txt\"\n{runs}", encoding="ascii")
    installer = update / "JarvisSetup-1.10.0.cmd"
    installer.write_text(f'@echo ran> "{folder}\\installer ran.txt"\n', encoding="ascii")
    return app / "Jarvis.cmd", installer


def swap(folder: Path, exe: Path, installer: Path, starts: list[str], extra: str = "") -> str:
    """Runs the real helper as Jarvis does and waits until these versions were started."""
    code = ("import sys; from pathlib import Path; from plugins.updates import install; "
            f"sys.executable = {str(exe)!r}; install.WAIT_AFTER_IT_ENDED_SECS = 2; install.REST_BEFORE_DELETING_SECS = 0; "
            f"{extra} install.start_installer(Path({str(installer)!r}), unpacked=True)")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=60, check=True)
    until, seen = time.monotonic() + 120, folder / "starts.txt"
    while time.monotonic() < until:
        if seen.exists() and seen.read_text().split() == starts and not (exe.parent / "previous").exists():
            break
        time.sleep(0.1)
    assert seen.read_text().split() == starts and not (folder / "installer ran.txt").exists()
    return installer_result(installer.parent)


@on_windows
def test_the_helper_only_swaps_the_folders(tmp_path):
    exe, installer = pretend(tmp_path)
    assert swap(tmp_path, exe, installer, ["new"]) == "0"
    assert (exe.parent / "_internal" / "version.txt").read_text() == "new"
    assert not (exe.parent / "previous").exists() and not (exe.parent / "next").exists()


@on_windows
def test_the_old_version_comes_back_when_the_swapped_one_does_not_run(tmp_path):
    exe, installer = pretend(tmp_path, new_one_runs=False)
    assert swap(tmp_path, exe, installer, ["new", "old"], "install.WAIT_FOR_NEW_JARVIS_SECS = 90;") == "not_started"
    assert (exe.parent / "_internal" / "version.txt").read_text() == "old"


@on_windows
def test_nothing_is_changed_while_a_file_is_in_use(tmp_path):
    exe, installer = pretend(tmp_path)
    with open(exe.parent / "_internal" / "version.txt", encoding="ascii"):
        assert swap(tmp_path, exe, installer, ["old"], "install.TRIES_TO_MOVE = 2;") == "4"
    assert (exe.parent / "_internal" / "version.txt").read_text() == "old"


# Closing

def closing_app(monkeypatch, window_closes: bool):
    import ui.app

    ended, stopped = threading.Event(), []
    app = object.__new__(ui.app.JarvisApp)
    monkeypatch.setattr(ui.app, "CLOSE_WITHIN_SECS", 0.2)
    monkeypatch.setattr(ui.app.os, "_exit", lambda code: ended.set())
    app.quitting, app.mini, app.engine = False, None, SimpleNamespace(stop=lambda: stopped.append("engine"))
    app.window_closed, app.stopping, app.stopped = threading.Event(), threading.Lock(), False
    for name in ("hotkey", "dictate_hotkey", "explain_hotkey", "stop_hotkey", "read_hotkey", "box_hotkey", "talk_button"):
        setattr(app, name, None)
    app.tray = SimpleNamespace(stop=lambda: stopped.append("tray"))
    app.problem_log = SimpleNamespace(close=lambda: stopped.append("log"))
    hangs = threading.Event()
    app.window = SimpleNamespace(destroy=lambda: app.window_closed.set() if window_closes else hangs.wait(5))
    return app, ended, stopped, hangs


@pytest.mark.parametrize("window_closes", [True, False])
def test_jarvis_ends_soon_also_when_the_window_hangs(monkeypatch, window_closes):
    app, ended, stopped, hangs = closing_app(monkeypatch, window_closes)
    quitting = threading.Thread(target=app.quit, daemon=True)
    quitting.start()
    assert ended.wait(3) and stopped == ["engine", "tray", "log"]
    app.stop_everything()
    assert stopped == ["engine", "tray", "log"]  # once, whoever comes second
    hangs.set()
    quitting.join(3)


def test_a_voice_engine_that_does_not_stop_is_no_error_window(monkeypatch):
    app, _, stopped, _ = closing_app(monkeypatch, True)

    def too_long():
        raise TimeoutError

    app.engine.stop = too_long
    app.stop_everything()
    assert stopped == ["tray", "log"]


# The trial start, the installer and the release

def start_file(code: str, tmp_path: Path) -> subprocess.CompletedProcess:
    """Runs jarvis.pyw --try after `code`, with an empty user folder."""
    script = (f"import runpy, sys; {code}; sys.argv = ['jarvis.pyw', '--try']; "
              f"sys.path.insert(0, {str(ROOT)!r}); runpy.run_path({str(ROOT / 'jarvis.pyw')!r}, run_name='__main__')")
    return subprocess.run([sys.executable, "-c", script], check=False, cwd=ROOT, timeout=170, capture_output=True, encoding="utf-8", errors="replace",
                          env=os.environ | {"LOCALAPPDATA": str(tmp_path)})


@on_windows
def test_the_trial_start_loads_everything_and_leaves_no_trace(tmp_path):
    done = start_file("pass", tmp_path)
    assert done.returncode == 0, done.stderr[-2000:]
    assert not (tmp_path / "Jarvis" / "crash.txt").exists()


@on_windows
def test_a_version_that_can_not_start_says_so_without_a_window(tmp_path):
    done = start_file("sys.modules['ui.app'] = None", tmp_path)
    assert done.returncode == 1 and not (tmp_path / "Jarvis" / "crash.txt").exists()


def test_the_installer_script_and_the_updater_agree():
    from ui import single_instance

    script = (ROOT / "packaging" / "jarvis.iss").read_text(encoding="utf-8")
    app_id = re.search(r"^AppId=\{(\{[^}]+\})$", script, re.MULTILINE).group(1)
    assert install.INSTALLED_APPS.endswith(f"\\{app_id}_is1")
    assert re.search(r"^CloseApplications=no$", script, re.MULTILINE)  # this search took 84 s
    source = Path(single_instance.__file__).read_text(encoding="utf-8")
    assert re.search(r"Result := '(Local\\\w+)'", script).group(1).split("\\")[1] in source
    assert script.count("Check: not OnlyUnpack") == 2 and "Uninstallable=not OnlyUnpack" in script


def test_a_release_is_only_published_after_its_app_started_once():
    steps = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    build, trial, attach = (steps.index(text) for text in ("Build the installer", "/UNPACK=1", "Attach it to the release"))
    assert build < trial < attach and "--try" in steps


async def test_unpacking_that_takes_too_long_is_said(quick, monkeypatch):
    async def too_long(command, secs):
        raise TimeoutError

    monkeypatch.setattr(install, "run_in_background", too_long)
    with pytest.raises(UpdateError, match="too long"):
        await install.unpack(quick.app / "JarvisSetup-1.10.0.exe", "1.10.0")
    assert release_with_installer() and not (quick.app / "next").exists()

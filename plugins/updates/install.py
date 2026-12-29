"""Putting a new version in place. Only the built Jarvis.exe on Windows can do it.

While this Jarvis goes on working, `unpack` lets the installer put the new version into the
folder "next" beside it and starts it once with --try, which loads its code and ends. Windows'
virus scanner has read the new files then, and a version that can't start is found out before
anything was changed.

The files can't be replaced while Jarvis runs, so a small hidden PowerShell helper is started on
its own (HELPER). Jarvis only closes once the helper wrote started.txt. The helper
  1. waits until this Jarvis has closed, and ends it if it hangs;
  2. puts the app's files aside in the folder "previous" (a rename, so it takes no time);
  3. puts "next" in their place (another rename). A version before 0.20.0 can't be unpacked
     beforehand: its installer runs now, which takes about a minute;
  4. puts the old files back if that failed;
  5. starts the new Jarvis and waits until its window says it is there (say_running). A new
     version that crashes or never shows its window is replaced by the old one again;
  6. deletes "previous".
How it went is in result.txt, which the next Jarvis reads: "0" is success. Settings, notes and
history are in another folder and are not touched."""
import asyncio
import contextlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import psutil

from core.paths import DATA_DIR, USER_DIR
from plugins.updates.release import UpdateError

UPDATE_FOLDER = DATA_DIR / "plugins" / "update"
WAIT_FOR_JARVIS_SECS = 30  # Jarvis ends itself long before (end_soon in ui/app.py)
WAIT_FOR_HELPER_SECS = 30
WAIT_FOR_NEW_JARVIS_SECS = 180
WAIT_AFTER_IT_ENDED_SECS = 20  # another start by the user may be the one that runs
ENDING_SECS = 120  # a stopped program that Windows is slow to end
TRIES_TO_MOVE = 60  # half a second apart: a virus scanner or a backup may be reading the files
REST_BEFORE_DELETING_SECS = 20  # the new Jarvis is loading its voice right then
UNPACK_SECS = 900
TRY_SECS = 180
UNPACKS_SINCE = (0, 20, 0)  # the first version whose installer knows /UNPACK and that knows --try
RESULT_FILE = "result.txt"
STARTED_FILE = "started.txt"
RUNNING_FILE = "running.txt"
LOG_FILE = "install.log"
PREVIOUS = "previous"
NEXT = "next"
READY_FILE = "ready.txt"  # in "next": which version is in there, unpacked and tried
INSTALLED_APPS = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
                  r"\{6B0E3A52-9C1D-4F7B-A3E4-2D5C8F1A7B90}_is1")  # AppId in packaging/jarvis.iss
LOG_LINES = 25
SPACE_FOR_INSTALLING = 4  # times the installer's size: the app takes three times as much on the disk
# Own process group, no window. Never DETACHED_PROCESS (0x8): without any console PowerShell
# exits at once and runs nothing. The helper lives on after Jarvis closes without it.
ON_ITS_OWN = 0x00000200 | 0x08000000
IN_THE_BACKGROUND = 0x00004000 | 0x08000000  # less important than what the user is doing, no window
WHY_IT_FAILED = {
    "": "the installer never ran",
    "blocked": "Windows didn't let the installer start. An antivirus program may have stopped it",
    "not_started": "the new version didn't start on this PC, so I put the old one back",
    "1": "the installer couldn't begin",
    "2": "the installer was cancelled",
    "3": "the installer couldn't prepare the files",
    "4": "a file couldn't be replaced",
    "5": "the installer was cancelled",
    "6": "the installer was ended from outside",
    "7": "the installer couldn't go on, maybe because a file is in use",
    "8": "Windows has to restart first",
}

HELPER = r"""
$app = Split-Path $exe
$inside = Join-Path $app '_internal'
$old = Join-Path $app 'previous'
$next = Join-Path $app 'next'
$oldInside = Join-Path $old '_internal'
$oldExe = Join-Path $old (Split-Path $exe -Leaf)
$kept = $false
$stuck = $false

function Stop-These($programs) {
    # Their files stay locked until they are really gone, which can take Windows most of a minute.
    if (-not $programs) { return }
    $programs | Stop-Process -Force -ErrorAction SilentlyContinue
    $programs | Wait-Process -Timeout $endSecs -ErrorAction SilentlyContinue
}

function Stop-Jarvis {
    $name = [IO.Path]::GetFileNameWithoutExtension($exe)
    Stop-These @(Get-Process -Name $name -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe })
}

function Stop-Leftovers {
    # Programs from Jarvis's own folder (the hidden browser's driver) that outlived it.
    Stop-These @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith("$inside\") })
}

function Restore-Previous {
    if (-not $kept) { return }
    foreach ($try in 1..20) {
        try {
            if (Test-Path $inside) { Remove-Item $inside -Recurse -Force -ErrorAction Stop }
            [IO.Directory]::Move($oldInside, $inside)
            Copy-Item $oldExe $exe -Force -ErrorAction Stop
            return
        } catch { Start-Sleep -Milliseconds 500 }
    }
    $script:stuck = $true
}

$jarvis = Get-Process -Id $jarvisId -ErrorAction SilentlyContinue
Set-Content -Path (Join-Path $folder 'started.txt') -Value 'started'
if ($jarvis -and -not $jarvis.WaitForExit($closeMs)) { $jarvis.Kill(); $jarvis.WaitForExit() }

if (Test-Path $inside) {
    if (Test-Path $old) { Remove-Item $old -Recurse -Force }
    New-Item $old -ItemType Directory -Force | Out-Null
    $copied = $false
    foreach ($try in 1..$tries) {
        try {
            if (-not $copied) { Copy-Item $exe $oldExe -Force -ErrorAction Stop; $copied = $true }
            [IO.Directory]::Move($inside, $oldInside)
            $kept = $true
            break
        } catch {
            if ($try -eq 1) { Stop-Leftovers }  # only now: looking through all programs takes seconds
            Start-Sleep -Milliseconds 500
        }
    }
}

if ($unpacked) {
    $result = '4'
    if ($kept) {
        try {
            [IO.Directory]::Move((Join-Path $next '_internal'), $inside)
            Copy-Item (Join-Path $next (Split-Path $exe -Leaf)) $exe -Force -ErrorAction Stop
            $result = '0'
        } catch { }
    }
} else {
    $result = 'blocked'
    try {
        $setup = Start-Process -FilePath $installer -ArgumentList $options -Wait -PassThru -ErrorAction Stop
        $result = [string]$setup.ExitCode
    } catch { }
}
if ($result -ne '0') { Restore-Previous }
Set-Content -Path (Join-Path $folder 'result.txt') -Value $result

$running = Join-Path $folder 'running.txt'
Remove-Item $running -Force -ErrorAction SilentlyContinue
$begun = Get-Date
$new = Start-Process -FilePath $exe -PassThru
if ($result -eq '0' -and $kept -and $checkMs -gt 0) {
    $until = $begun.AddMilliseconds($checkMs)
    $ended = $false
    while (-not (Test-Path $running) -and (Get-Date) -lt $until) {
        if ((Test-Path $crash) -and (Get-Item $crash).LastWriteTime -gt $begun) { break }
        if (-not $ended -and $new.HasExited) {
            $ended = $true
            $soon = (Get-Date).AddMilliseconds($graceMs)
            if ($soon -lt $until) { $until = $soon }
        }
        Start-Sleep -Milliseconds 300
    }
    if (-not (Test-Path $running)) {
        Stop-Jarvis
        Restore-Previous
        Set-Content -Path (Join-Path $folder 'result.txt') -Value 'not_started'
        Start-Process -FilePath $exe
    }
}
if (Test-Path $next) { Remove-Item $next -Recurse -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds $restMs
if (-not $stuck -and (Test-Path $old)) { Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue }
"""


def why_not() -> str:
    """Why this copy can't install an update itself, "" when it can."""
    if sys.platform != "win32":
        return "Updating works only on Windows."
    if not getattr(sys, "frozen", False):
        return ("This Jarvis runs from the source code, so there is nothing to install: "
                "get the new code with git pull.")
    return ""


def space_problem(installer_size: int, folder: Path) -> str:
    """What to tell the user when the disk is too full for the update, else ""."""
    while not folder.exists():
        folder = folder.parent
    needed, free = installer_size * SPACE_FOR_INSTALLING, shutil.disk_usage(folder).free
    if free >= needed:
        return ""
    return (f"There isn't enough room for the update: it needs about {needed / 1024 ** 3:.1f} GB "
            f"and {free / 1024 ** 3:.1f} GB is free. Nothing was changed.")


def quoted(path: Path | str) -> str:
    """A path as a PowerShell single-quoted string."""
    return "'" + str(path).replace("'", "''") + "'"


def app_folder() -> Path:
    return Path(sys.executable).parent


def unpacked_version() -> str:
    """The version that waits in "next", unpacked and tried; "" when none does."""
    try:
        return (app_folder() / NEXT / READY_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


async def run_in_background(command: list, secs: float) -> int:
    """Runs a program without a window and returns its exit code. When the time is up or the
    update is stopped, it ends together with everything it started."""
    environment = os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}
    process = await asyncio.create_subprocess_exec(*map(str, command), creationflags=IN_THE_BACKGROUND, env=environment)
    try:
        return await asyncio.wait_for(process.wait(), secs)
    finally:
        if process.returncode is None:
            with contextlib.suppress(psutil.Error):
                for child in psutil.Process(process.pid).children(recursive=True):
                    child.kill()
            with contextlib.suppress(ProcessLookupError):
                process.kill()


async def unpack(installer: Path, version: str, on_trying=lambda: None):
    """Puts the new version into "next" and starts it once with --try, both while this Jarvis
    goes on. Raises UpdateError when it isn't usable; "next" is gone then."""
    folder = app_folder() / NEXT
    await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)
    works = False
    try:
        code = await run_in_background([
            installer, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/UNPACK=1", f"/DIR={folder}",
            f"/LOG={installer.parent / LOG_FILE}"], UNPACK_SECS)
        if code or not (folder / "_internal").is_dir():
            why = WHY_IT_FAILED.get(str(code), f"code {code}") if code else "its files aren't there"
            raise UpdateError(f"The new version couldn't be unpacked: {why}. Nothing was changed.")
        on_trying()
        if await run_in_background([folder / Path(sys.executable).name, "--try"], TRY_SECS):
            raise UpdateError("I tried the new version first and it doesn't start on this PC. Nothing was changed.")
        (folder / READY_FILE).write_text(version, encoding="utf-8")
        works = True
    except TimeoutError as error:
        raise UpdateError("The new version took too long to unpack or to start. Nothing was changed.") from error
    finally:
        if not works:
            await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)


def helper_script(installer: Path, jarvis_exe: Path, pid: int, check_start: bool = True, unpacked: bool = False) -> str:
    """check_start: wait for the new Jarvis to say it runs, else put the old one back. Off for
    an older version, which can't say it. unpacked: the new version is ready in "next"."""
    folder = installer.parent
    log = f'/LOG="{folder / LOG_FILE}"'
    values = {
        "jarvisId": pid, "exe": quoted(jarvis_exe), "installer": quoted(installer), "folder": quoted(folder),
        "options": f"'/SILENT','/SUPPRESSMSGBOXES','/NORESTART',{quoted(log)}",
        "unpacked": "$true" if unpacked else "$false", "tries": TRIES_TO_MOVE, "endSecs": ENDING_SECS, "restMs": REST_BEFORE_DELETING_SECS * 1000,
        "crash": quoted(USER_DIR / "crash.txt"), "closeMs": WAIT_FOR_JARVIS_SECS * 1000,
        "checkMs": WAIT_FOR_NEW_JARVIS_SECS * 1000 if check_start else 0, "graceMs": WAIT_AFTER_IT_ENDED_SECS * 1000,
    }
    return "\n".join(f"${name} = {value}" for name, value in values.items()) + HELPER


def start_installer(installer: Path, check_start: bool = True, unpacked: bool = False):
    """Starts the helper and waits until it says it runs. The caller then closes Jarvis.
    Raises OSError when the helper doesn't run: Jarvis must stay open then."""
    started = installer.parent / STARTED_FILE
    for name in (STARTED_FILE, RESULT_FILE) if unpacked else (STARTED_FILE, RESULT_FILE, LOG_FILE):
        (installer.parent / name).unlink(missing_ok=True)
    script = helper_script(installer, Path(sys.executable), os.getpid(), check_start, unpacked)
    # Without this, the Jarvis.exe the helper starts would think it is a part of this one.
    environment = os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}
    helper = subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                              creationflags=ON_ITS_OWN, close_fds=True, cwd=installer.parent,
                              env=environment)
    until = time.monotonic() + WAIT_FOR_HELPER_SECS
    while not started.exists():
        if helper.poll() is not None:
            raise OSError(f"the update helper stopped with code {helper.returncode}")
        if time.monotonic() > until:
            helper.kill()
            raise OSError("the update helper did not start in time")
        time.sleep(0.1)


def say_running(folder: Path = UPDATE_FOLDER):
    """The window is there: tells a helper that waits for it that this version starts."""
    if folder.is_dir():
        try:
            (folder / RUNNING_FILE).write_text("running", encoding="utf-8")
        except OSError:
            pass


def clean_up(keep: str = ""):
    """Deletes the old app's files if the helper was ended before it could (the PC shut down),
    and what is in "next", unless that is the version `keep`, ready to be installed."""
    if why_not():
        return
    shutil.rmtree(app_folder() / PREVIOUS, ignore_errors=True)
    if not keep or unpacked_version() != keep:
        shutil.rmtree(app_folder() / NEXT, ignore_errors=True)


def tell_windows(version: str):
    """Writes the version into Windows' list of installed apps. The installer does it too, but
    it never ran when the new version was swapped in."""
    if why_not():
        return
    import winreg

    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, INSTALLED_APPS, 0,
                                                      winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
        place = Path(winreg.QueryValueEx(key, "InstallLocation")[0])
        if place == app_folder():
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, f"Jarvis version {version}")


def installer_result(folder: Path) -> str:
    """How the last run went ("0" is success, see WHY_IT_FAILED), "" if it never finished."""
    try:
        return (folder / RESULT_FILE).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def log_tail(folder: Path) -> str:
    """The last lines the installer wrote, for the window after a failure."""
    try:
        text = (folder / LOG_FILE).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-LOG_LINES:])

"""Running the downloaded installer. Only the built Jarvis.exe on Windows can do it.

The installer can't replace Jarvis while Jarvis runs, so a small hidden PowerShell helper is
started on its own (HELPER). Jarvis only closes once the helper wrote started.txt. The helper
  1. waits until this Jarvis has closed, and ends it if it hangs;
  2. puts the app's files aside in the folder "previous" (a rename, so it takes no time);
  3. runs the installer, which shows its progress window, asks nothing and writes install.log;
  4. puts the old files back if the installer failed;
  5. starts the new Jarvis and waits until its window says it is there (say_running). A new
     version that crashes or never shows its window is replaced by the old one again;
  6. deletes "previous".
How it went is in result.txt, which the next Jarvis reads: "0" is success. Settings, notes and
history are in another folder and are not touched."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from core.paths import DATA_DIR, USER_DIR

UPDATE_FOLDER = DATA_DIR / "plugins" / "update"
WAIT_FOR_JARVIS_SECS = 60
WAIT_FOR_HELPER_SECS = 30
WAIT_FOR_NEW_JARVIS_SECS = 180
WAIT_AFTER_IT_ENDED_SECS = 20  # another start by the user may be the one that runs
RESULT_FILE = "result.txt"
STARTED_FILE = "started.txt"
RUNNING_FILE = "running.txt"
LOG_FILE = "install.log"
PREVIOUS = "previous"
LOG_LINES = 25
SPACE_FOR_INSTALLING = 4  # times the installer's size: the app takes three times as much on the disk
# Own process group, no window. Never DETACHED_PROCESS (0x8): without any console PowerShell
# exits at once and runs nothing. The helper lives on after Jarvis closes without it.
ON_ITS_OWN = 0x00000200 | 0x08000000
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
$oldInside = Join-Path $old '_internal'
$oldExe = Join-Path $old (Split-Path $exe -Leaf)
$kept = $false
$stuck = $false

function Stop-Jarvis {
    $name = [IO.Path]::GetFileNameWithoutExtension($exe)
    Get-Process -Name $name -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe } |
        Stop-Process -Force -ErrorAction SilentlyContinue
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
    foreach ($try in 1..20) {
        try {
            Copy-Item $exe $oldExe -Force -ErrorAction Stop
            [IO.Directory]::Move($inside, $oldInside)
            $kept = $true
            break
        } catch { Start-Sleep -Milliseconds 500 }
    }
}

$result = 'blocked'
try {
    $setup = Start-Process -FilePath $installer -ArgumentList $options -Wait -PassThru -ErrorAction Stop
    $result = [string]$setup.ExitCode
} catch { }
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


def helper_script(installer: Path, jarvis_exe: Path, pid: int, check_start: bool = True) -> str:
    """check_start: wait for the new Jarvis to say it runs, else put the old one back. Off for
    an older version, which can't say it."""
    folder = installer.parent
    log = f'/LOG="{folder / LOG_FILE}"'
    values = {
        "jarvisId": pid, "exe": quoted(jarvis_exe), "installer": quoted(installer), "folder": quoted(folder),
        "options": f"'/SILENT','/SUPPRESSMSGBOXES','/NORESTART',{quoted(log)}",
        "crash": quoted(USER_DIR / "crash.txt"), "closeMs": WAIT_FOR_JARVIS_SECS * 1000,
        "checkMs": WAIT_FOR_NEW_JARVIS_SECS * 1000 if check_start else 0, "graceMs": WAIT_AFTER_IT_ENDED_SECS * 1000,
    }
    return "\n".join(f"${name} = {value}" for name, value in values.items()) + HELPER


def start_installer(installer: Path, check_start: bool = True):
    """Starts the helper and waits until it says it runs. The caller then closes Jarvis.
    Raises OSError when the helper doesn't run: Jarvis must stay open then."""
    started = installer.parent / STARTED_FILE
    for name in (STARTED_FILE, RESULT_FILE, LOG_FILE):
        (installer.parent / name).unlink(missing_ok=True)
    script = helper_script(installer, Path(sys.executable), os.getpid(), check_start)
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


def clean_up():
    """Deletes the old app's files if the helper was ended before it could (the PC shut down)."""
    if not why_not():
        shutil.rmtree(Path(sys.executable).parent / PREVIOUS, ignore_errors=True)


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

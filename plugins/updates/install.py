"""Running the downloaded installer. Only the built Jarvis.exe on Windows can do it.

The installer can't replace Jarvis while Jarvis runs, so a small hidden PowerShell helper is
started on its own: it writes started.txt, waits until this Jarvis has closed (and ends it if it
hangs), runs the installer (which shows its progress window and asks nothing), writes the
installer's exit code into result.txt and starts Jarvis again. Jarvis only closes once started.txt
is there. Settings, notes and history are in another folder and are not touched."""
import os
import subprocess
import sys
import time
from pathlib import Path

WAIT_FOR_JARVIS_SECS = 60
WAIT_FOR_HELPER_SECS = 30
SETUP_OPTIONS = "'/SILENT','/SUPPRESSMSGBOXES','/NORESTART'"
RESULT_FILE = "result.txt"
STARTED_FILE = "started.txt"
# Own process group, no window. Never DETACHED_PROCESS (0x8): without any console PowerShell
# exits at once and runs nothing. The helper lives on after Jarvis closes without it.
ON_ITS_OWN = 0x00000200 | 0x08000000


def why_not() -> str:
    """Why this copy can't install an update itself, "" when it can."""
    if sys.platform != "win32":
        return "Updating works only on Windows."
    if not getattr(sys, "frozen", False):
        return ("This Jarvis runs from the source code, so there is nothing to install: "
                "get the new code with git pull.")
    return ""


def quoted(path: Path | str) -> str:
    """A path as a PowerShell single-quoted string."""
    return "'" + str(path).replace("'", "''") + "'"


def helper_script(installer: Path, jarvis_exe: Path, pid: int) -> str:
    folder = installer.parent
    return (
        f"$jarvis = Get-Process -Id {pid} -ErrorAction SilentlyContinue; "
        f"Set-Content -Path {quoted(folder / STARTED_FILE)} -Value 'started'; "
        f"if ($jarvis -and -not $jarvis.WaitForExit({WAIT_FOR_JARVIS_SECS * 1000})) "
        f"{{ $jarvis.Kill(); $jarvis.WaitForExit() }}; "
        f"$setup = Start-Process -FilePath {quoted(installer)} -ArgumentList {SETUP_OPTIONS} "
        f"-Wait -PassThru; "
        f"Set-Content -Path {quoted(folder / RESULT_FILE)} -Value $setup.ExitCode; "
        f"Start-Process -FilePath {quoted(jarvis_exe)}"
    )


def start_installer(installer: Path):
    """Starts the helper and waits until it says it runs. The caller then closes Jarvis.
    Raises OSError when the helper doesn't run: Jarvis must stay open then."""
    started = installer.parent / STARTED_FILE
    started.unlink(missing_ok=True)
    (installer.parent / RESULT_FILE).unlink(missing_ok=True)
    script = helper_script(installer, Path(sys.executable), os.getpid())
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


def installer_result(folder: Path) -> str:
    """The installer's exit code from the last run ("0" is success), "" if it never finished."""
    try:
        return (folder / RESULT_FILE).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""

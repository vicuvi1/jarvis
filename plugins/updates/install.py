"""Running the downloaded installer. Only the built Jarvis.exe on Windows can do it.

The installer can't replace Jarvis while Jarvis runs, so a small hidden PowerShell helper is
started on its own: it waits until this Jarvis has closed, runs the installer (which shows its
progress window and asks nothing), writes the installer's exit code into result.txt and starts
Jarvis again. Settings, notes and history are in another folder and are not touched."""
import os
import subprocess
import sys
from pathlib import Path

WAIT_FOR_JARVIS_SECS = 120
SETUP_OPTIONS = "'/SILENT','/SUPPRESSMSGBOXES','/NORESTART'"
RESULT_FILE = "result.txt"
ON_ITS_OWN = 0x00000008 | 0x00000200 | 0x08000000  # detached, own process group, no window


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
    result = installer.parent / RESULT_FILE
    return (
        f"Wait-Process -Id {pid} -Timeout {WAIT_FOR_JARVIS_SECS} -ErrorAction SilentlyContinue; "
        f"$setup = Start-Process -FilePath {quoted(installer)} -ArgumentList {SETUP_OPTIONS} "
        f"-Wait -PassThru; "
        f"Set-Content -Path {quoted(result)} -Value $setup.ExitCode; "
        f"Start-Process -FilePath {quoted(jarvis_exe)}"
    )


def start_installer(installer: Path):
    """Starts the helper. The caller then closes Jarvis."""
    (installer.parent / RESULT_FILE).unlink(missing_ok=True)
    script = helper_script(installer, Path(sys.executable), os.getpid())
    # Without this, the Jarvis.exe the helper starts would think it is a part of this one.
    environment = os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                     creationflags=ON_ITS_OWN, close_fds=True, cwd=installer.parent,
                     env=environment)


def installer_result(folder: Path) -> str:
    """The installer's exit code from the last run ("0" is success), "" if it never finished."""
    try:
        return (folder / RESULT_FILE).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""

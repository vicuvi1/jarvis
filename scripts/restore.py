"""Put a Jarvis backup back: python scripts/restore.py "C:\\...\\Jarvis backup 2026-12-14 0300.zip"

Close Jarvis first (this checks). The databases now in use are moved to data\\replaced-<time>\\,
so nothing is lost; delete that folder once the restored Jarvis works. Passwords and keys are in
the Windows keyring and were never in the backup, so they stay as they are.
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.backup import restore, unpair_restored_phones
from core.paths import DATA_DIR


def jarvis_running() -> bool:
    if sys.platform != "win32":
        return False
    found = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Jarvis.exe"], capture_output=True, text=True,
                           check=False)
    return "Jarvis.exe" in found.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("backup", type=Path, help="the backup zip")
    parser.add_argument("--data", type=Path, default=DATA_DIR,
                        help="the data folder (default: this Jarvis's; the built app uses %%LOCALAPPDATA%%\\Jarvis\\data)")
    args = parser.parse_args()
    if jarvis_running():
        sys.exit("Jarvis is running. Close it (tray icon → Quit), then run this again.")
    if not args.backup.is_file():
        sys.exit(f"No such file: {args.backup}")
    try:
        aside = restore(args.backup, args.data)
    except ValueError as problem:
        sys.exit(str(problem))
    print(f"Restored. The replaced files are in {aside}.")
    if phones := unpair_restored_phones(args.data):
        print(f"{phones} paired phone(s) were unpaired: an older backup doesn't know which ones you "
              "unpaired since. Say \"pair my phone\" to pair again.")


if __name__ == "__main__":
    main()

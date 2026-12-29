"""Entry point for the Windows build (PyInstaller). From source, run: pythonw -m ui.app

If Jarvis crashes while starting, the error is saved to %LOCALAPPDATA%\\Jarvis\\crash.txt,
because the built app has no console to show it.

Pipecat imports Piper by its old name "piper", an alias that only works outside the build,
so the old names are pointed at the real package (piper_tts) first.
"""
import ctypes
import os
import sys
import traceback
from pathlib import Path

import piper_tts
import piper_tts.download_voices

TRYING = "--try" in sys.argv[1:]  # the updater tries a new version before it installs it
sys.modules["piper"] = piper_tts
sys.modules["piper.download_voices"] = piper_tts.download_voices

try:
    from ui.app import main

    main()
except Exception:
    if TRYING:
        os._exit(1)
    crash_file = Path(os.environ["LOCALAPPDATA"]) / "Jarvis" / "crash.txt"
    crash_file.parent.mkdir(parents=True, exist_ok=True)
    crash_file.write_text(traceback.format_exc(), encoding="utf-8")
    ctypes.windll.user32.MessageBoxW(
        None, "Jarvis couldn't start. Opening it again often helps. If it doesn't, give this file to Claude:\n\n"
        f"{crash_file}\n\nInstalling the newest version over it keeps your data.", "Jarvis", 0x10)
    raise

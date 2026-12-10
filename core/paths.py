"""Where Jarvis keeps its files. data/ and logs/ are git-ignored.

From the source checkout everything lives in the project folder. In the built Jarvis.exe
(PyInstaller) the app's own files are unpacked next to the exe (sys._MEIPASS) and your data
goes to %LOCALAPPDATA%\\Jarvis, so a new build never overwrites it.
"""
import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    PROJECT_DIR = Path(sys._MEIPASS)
    USER_DIR = Path(os.environ["LOCALAPPDATA"]) / "Jarvis"
else:
    PROJECT_DIR = Path(__file__).resolve().parent.parent
    USER_DIR = PROJECT_DIR

DATA_DIR = USER_DIR / "data"
LOG_DIR = USER_DIR / "logs"
PLUGINS_DIR = PROJECT_DIR / "plugins"

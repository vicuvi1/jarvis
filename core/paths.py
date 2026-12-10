"""Where Jarvis keeps its files. data/ and logs/ are git-ignored."""
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
LOG_DIR = PROJECT_DIR / "logs"
PLUGINS_DIR = PROJECT_DIR / "plugins"

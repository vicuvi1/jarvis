import importlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_packages_import():
    for name in ("core", "brain", "voice", "ui"):
        importlib.import_module(name)


def test_plugins_folder_exists():
    assert (ROOT / "plugins").is_dir()

"""Where the tests put the pictures they take of a page: into the temporary folder, so that running them changes
nothing in the repository. With JARVIS_PICTURES=1 they take the place of those in documentation/phases."""
import os
import tempfile
from pathlib import Path


def pictures(name: str) -> Path:
    """The folder for one report's pictures, such as "round4-05"."""
    kept = os.environ.get("JARVIS_PICTURES") == "1"
    base = Path(__file__).parent.parent / "documentation" / "phases" if kept else Path(tempfile.gettempdir()) / "jarvis-pictures"
    (base / name).mkdir(parents=True, exist_ok=True)
    return base / name

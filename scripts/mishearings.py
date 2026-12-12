"""Find likely mishearings in your saved conversations, to grow SOUND_ALIKES in brain/router.py.

Lists what you said that went to Claude although it sounds almost like an instant command
("What chime is it?" next to "What time is it?"), with the words that differ.

    .\\.venv\\Scripts\\python scripts\\mishearings.py            (Jarvis.exe's history)
    .\\.venv\\Scripts\\python scripts\\mishearings.py --db data\\jarvis.db
"""
import argparse
import asyncio
import os
import sqlite3
import sys
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loguru import logger

from brain.router import fix_sound_alikes
from core.db import connect
from core.plugin_manager import PluginManager
from core.settings import Settings

EXE_DB = Path(os.environ.get("LOCALAPPDATA", "")) / "Jarvis" / "data" / "jarvis.db"
SIMILAR = 0.72


def words(text: str) -> list[str]:
    return text.lower().strip(" .!?,").replace(",", "").split()


async def load_plugins() -> PluginManager:
    work = Path(os.environ.get("TEMP", ".")) / "jarvis-mishear"
    db = connect(work / "scratch.db")
    manager = PluginManager(Settings(db), db, data_dir=work)
    await manager.load_all()
    return manager


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=EXE_DB)
    args = parser.parse_args()
    logger.remove()
    said = [row[0] for row in sqlite3.connect(args.db).execute(
        "SELECT DISTINCT text FROM history WHERE role = 'user'")]
    manager = await load_plugins()
    match = manager.match
    known = [(example, info.name) for info in manager.plugins.values()
             for intent in info.intents for example in intent.examples]
    print(f"{len(said)} different things said, {len(known)} intent examples\n")
    for text in said:
        if match(text) or match(fix_sound_alikes(text)):
            continue
        heard = words(text)
        score, example, plugin = max(
            (SequenceMatcher(None, heard, words(e)).ratio(), e, p) for e, p in known)
        if score >= SIMILAR:
            differ = [f"{a}->{b}" for a, b in zip(heard, words(example), strict=False) if a != b]
            print(f"{score:.2f}  {text!r}\n      looks like {example!r} ({plugin}); differs: {' '.join(differ)}")
    await manager.teardown_all()


asyncio.run(main())

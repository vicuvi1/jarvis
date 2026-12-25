"""Logging: everything to logs/jarvis.log (older parts are zipped and kept 90 days), warnings to the console when there is one.

Importing this module makes the console accept any character. Without that, starting from
the shortcut crashed: Pipecat logs "ᓚᘏᗢ" while it loads, and the console there can't print it.
Import it before anything that imports Pipecat.
"""
import sys

from loguru import logger

from core.paths import LOG_DIR

if sys.stderr and hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


PRIVATE_SESSION = False


def keep_log(record):
    return not PRIVATE_SESSION


def setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger.remove()
    logger.add(LOG_DIR / "jarvis.log", level="INFO", filter=keep_log, rotation="5 MB",
               retention="90 days", compression="zip", diagnose=False)
    if sys.stderr:
        logger.add(sys.stderr, level="WARNING", filter=keep_log, diagnose=False)

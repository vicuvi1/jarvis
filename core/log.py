"""Logging: everything to logs/jarvis.log, warnings to the console when there is one."""
import sys

from loguru import logger

from core.paths import LOG_DIR


def setup_logging():
    LOG_DIR.mkdir(exist_ok=True)
    logger.remove()
    logger.add(LOG_DIR / "jarvis.log", level="INFO", rotation="5 MB", retention=3)
    if sys.stderr:
        logger.add(sys.stderr, level="WARNING")

"""Optional read-only smoke check for Google and the weather (Phase 07).

    python scripts/smoke_services.py --weather Reykjavik
    python scripts/smoke_services.py --google          # only with Google already connected

It never starts a sign-in (every Google call is a background call), never writes, sends or
opens anything, and never saves a renewed login. It prints only the outcome and its code
(ok, empty, or the failure code from core/failures.py) and a count, never event titles,
email senders or subjects. Run it on the Windows PC; nothing here runs in CI.
"""
import argparse
import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.failures import log_status
from core.secrets import Secrets


class ReadOnlySecrets:
    """The saved Google login, read only: a renewed login is used but not saved."""

    def __init__(self, plugin: str):
        self.saved, self.changes = Secrets(plugin), {}

    def get(self, key):
        return self.changes.get(key) or self.saved.get(key)

    def set(self, key, value):
        self.changes[key] = value

    def delete(self, key):
        self.changes[key] = None


def outcome(name: str, result) -> str:
    count = 0 if result.is_error or result.empty else len(result.content.strip().splitlines())
    return f"{name}: {log_status(result)} {result.reason or ''} ({count} lines)".replace("  ", " ")


async def check_google() -> list[str]:
    from plugins.google.plugin import GooglePlugin

    secrets = ReadOnlySecrets("google")
    settings = {"client_id": secrets.get("client_id"), "client_secret": secrets.get("client_secret")}
    plugin = GooglePlugin.__new__(GooglePlugin)
    plugin.ctx = SimpleNamespace(settings=settings, secrets=secrets, log=logger)
    await plugin.setup()
    if plugin.not_ready():
        return [f"google: not checked ({plugin.not_ready()})"]
    calendar = await plugin.calendar_today({"background": True})
    inbox = await plugin.gmail_search({"query": "in:inbox newer_than:1d", "count": 1,
                                       "background": True})
    return [outcome("calendar today", calendar), outcome("gmail search", inbox)]


async def check_weather(city: str) -> list[str]:
    from plugins.weather.plugin import WeatherPlugin

    plugin = WeatherPlugin.__new__(WeatherPlugin)
    plugin.ctx = SimpleNamespace(settings={"city": None, "units": "celsius"}, log=logger)
    await plugin.setup()
    return [outcome(f"weather {city}", await plugin.forecast_tool({"city": city}))]


async def main(args) -> int:
    lines = []
    if args.weather:
        lines += await check_weather(args.weather)
    if args.google:
        lines += await check_google()
    if not lines:
        print("Nothing asked. Use --weather CITY and/or --google.")
        return 2
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--google", action="store_true",
                        help="read today's calendar and count one recent email (needs Google connected)")
    parser.add_argument("--weather", metavar="CITY", help="a public city name, e.g. Reykjavik")
    logger.remove()
    sys.exit(asyncio.run(main(parser.parse_args())))

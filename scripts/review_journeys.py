"""Walks the review's journeys through Jarvis's own screens (plugins/growth/ui_review.py) in a real
browser and prints what they found as JSON: the build's evidence for the review manifest.

    python scripts/review_journeys.py                 every journey, JSON on stdout
    python scripts/review_journeys.py --area setup    one area (setup, phone calls, voice, growth)
    python scripts/review_journeys.py --pictures documentation/phases/round4-03
    python scripts/review_journeys.py --offline       as Growth runs it (plugins/growth/screens.py)

Needs Playwright (a development package). The window is the real ui/web page with a stand-in for the
app behind it (tests/desktop_page.py); the phone page is the real plugins/companion/web with every
request answered here, so nothing goes to a PC or the internet. All states are invented.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright

from core.build import build_id
from core.db import connect, open_shared
from plugins.companion.server import SHARED, STATIC, WEB, WINDOW
from plugins.growth import findings, reviews, ui_review
from plugins.growth.watcher import Watcher
from tests import desktop_page

PHONE_PAGE = "http://localhost:9"  # nothing listens there: every request is answered below
# With these the browser reaches nothing: every request that is not answered here ends at a dead address
OFFLINE = ("--proxy-server=http://127.0.0.1:9", "--proxy-bypass-list=<-loopback>", "--disable-background-networking",
           "--disable-component-update", "--no-first-run")
STEP_MS = 6000  # one step of a walk: a page that doesn't get there is "not finished", never a wait for ever
PHONE_STATE = {"device": "Invented phone", "private": False, "can_approve": False, "approvals": [], "language": "en",
               "push": False, "push_key": "", "jobs": [], "files": [], "app": "", "chat": []}


def desktop_asset(route):
    url = urlsplit(route.request.url)
    root = (Path(__file__).resolve().parents[1] / "ui/web").resolve()
    asset = (root / url.path.lstrip("/")).resolve()
    if (url.scheme != "https" or url.netloc != "desktop.invalid" or not asset.is_relative_to(root)
            or not asset.is_file() or asset.suffix == ".py"):
        return route.abort()
    return route.fulfill(path=asset)


class Run:
    """Opens the pages a journey asks for. inject: text put into every page of that kind after it
    loaded, for showing that a journey notices a defect ("desktop": a script, "phone": a stylesheet)."""

    def __init__(self, playwright, pictures: Path | None = None, inject: dict | None = None, growth_answers=None, offline=False):
        self.offline = offline
        self.browser = desktop_page.chromium(playwright, *(OFFLINE if offline else ()))
        self.pictures, self.inject, self.growth_answers = pictures, inject or {}, growth_answers
        self.taken = 0

    def desktop(self, width, height, reduced=False, state_settings=None, answers=None):
        state = desktop_page.initial_state(settings=state_settings) if state_settings else None
        page, _ = desktop_page.open_page(self.browser, width=width, height=height, reduced=reduced, state=state, answers=answers,
                                         offline_route=desktop_asset if self.offline else None)
        page.set_default_timeout(STEP_MS)
        if self.inject.get("desktop"):
            page.add_script_tag(content=self.inject["desktop"])
        return page

    def phone(self, width, height, reduced=False):
        context = self.browser.new_context(viewport={"width": width, "height": height}, has_touch=True, is_mobile=True,
                                           reduced_motion="reduce" if reduced else "no-preference", service_workers="block")
        context.route("**/*", answer)
        if self.offline:
            context.set_offline(True)
        page = context.new_page()
        page.add_init_script("localStorage.setItem('jarvis-token', 'invented-token-for-the-review-0000')")
        page.goto(PHONE_PAGE + "/")
        page.set_default_timeout(STEP_MS)
        page.wait_for_function("typeof call === 'object' && !document.getElementById('app').hidden")
        if self.inject.get("phone"):
            page.add_style_tag(content=self.inject["phone"])
        return page

    def close(self, page):
        if self.pictures:
            self.taken += 1
            self.pictures.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(self.pictures / f"journey-{self.taken:02d}.png"))
        page.context.close()

    def end(self):
        self.browser.close()


def answer(route):
    """The phone page's whole world: its own files, an invented state, and nothing else."""
    request = route.request
    if not request.url.startswith(PHONE_PAGE):
        return route.abort()
    path = request.url[len(PHONE_PAGE):].split("?")[0]
    if path in STATIC or path in SHARED:
        name, kind = STATIC.get(path) or SHARED[path]
        return route.fulfill(body=((WEB if path in STATIC else WINDOW) / name).read_bytes(), content_type=kind)
    if path == "/api/state":
        return route.fulfill(json=PHONE_STATE)
    if path == "/api/events":
        return route.fulfill(body="", content_type="text/event-stream")
    if path.startswith("/api/"):
        return route.fulfill(json={})
    return route.fulfill(status=404, body="")


def sample_room() -> dict:
    """What the Growth room is given on a walk: a real watcher's answers for an empty, made-up profile with
    one made-up suggestion, before and after it is put off. Nothing of it is about Jarvis itself."""
    made = findings.make("settings.search.misses_action", "Settings search", "invented", "ui", "Settings (a made-up example)",
                         "Searching for a service returned no result.", "The place to connect it can't be found.", "verified",
                         "Make the service easy to find. Add a direct result.", "Type its name and press Enter: its form opens.",
                         evidence=["a made-up search"])
    key, real = made["fingerprint"], reviews.sources
    reviews.sources = lambda: [("ui", lambda scope: {"findings": [made | {"build": scope["build"]}], "evidence": "runtime",
                                                     "checked": [{"check": "ui", "what": "a made-up check", "reused": False}]})]
    with tempfile.TemporaryDirectory() as folder:
        db, store = connect(Path(folder) / "invented.db"), open_shared(Path(folder) / "growth.db")
        try:
            watcher = Watcher(SimpleNamespace(main_db=db, store=store, is_private=lambda: False))
            watcher.source_root = lambda: None
            watcher.page("review_auto", True)
            watcher.review()
            return {"growth": watcher.page("view"), "growth.handoff": watcher.page("handoff", [key]),
                    "growth.later": watcher.page("later", key), "growth.restore": watcher.page("restore", key), "copy_text": True}
        finally:
            reviews.sources = real
            store.close()
            db.close()


def walk(area: str = "all", pictures: Path | None = None, inject: dict | None = None, growth_answers=None, offline=False) -> dict:
    with sync_playwright() as playwright:
        run = Run(playwright, pictures, inject, growth_answers or sample_room(), offline)
        try:
            return ui_review.journeys(run, build_id(), area)
        finally:
            run.end()


if __name__ == "__main__":
    asked = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    asked.add_argument("--area", default="all")
    asked.add_argument("--pictures", type=Path)
    asked.add_argument("--offline", action="store_true", help="the browser can reach nothing but the pages themselves")
    wanted = asked.parse_args()
    json.dump(walk(wanted.area, wanted.pictures, offline=wanted.offline), sys.stdout, indent=1, ensure_ascii=False)

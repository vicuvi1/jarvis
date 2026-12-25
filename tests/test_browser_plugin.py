"""The browser plugin with a real hidden browser (Edge, or Playwright's own where there is no Edge)
and a small test site on this PC."""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError

from core.continuity import worker_scope
from core.db import connect
from core.paths import PLUGINS_DIR
from core.plugin_manager import PluginManager
from core.settings import Settings
from plugins.hidden_browser.plugin import BrowserPlugin

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

CHROMIUM = Path("/opt/pw-browsers/chromium")
OTHER_BROWSER = {"executable_path": str(CHROMIUM)} if CHROMIUM.exists() else {}

PAGES = {
    "index.html": """<title>Shop</title><h1>Cheap kettles</h1>
        <form action="results.html"><input name="q" placeholder="Search"></form>
        <a href="kettle.html">Blue kettle</a>
        <a href="manual.pdf" download>Manual</a> <a href="setup.exe" download>Setup</a>""",
    "results.html": "<title>Results</title><p>3 kettles found</p>",
    "kettle.html": """<title>Blue kettle</title><p>Price: 25 euros</p>
        <form action="done.html"><input name="email" placeholder="Email">
        <input type="password" name="password" placeholder="Password">
        <button>Place order</button></form><button type="button">Show reviews</button>""",
    "done.html": "<title>Done</title><p>Order placed</p>",
}


@pytest.fixture
def site(tmp_path):
    folder = tmp_path / "site"
    folder.mkdir()
    for name, html in PAGES.items():
        (folder / name).write_text(html, encoding="utf-8")
    (folder / "manual.pdf").write_bytes(b"%PDF-1.4 test")
    (folder / "setup.exe").write_bytes(b"MZ")

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(folder), **kwargs)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
async def browser(tmp_path, monkeypatch):
    db = connect(tmp_path / "jarvis.db")
    manager = PluginManager(Settings(db), db, plugins_dir=PLUGINS_DIR, data_dir=tmp_path / "d")
    await manager.load_all()
    plugin = manager.plugins["hidden_browser"].plugin
    monkeypatch.setattr("jarvis_plugin_hidden_browser.DOWNLOADS", tmp_path / "downloads")
    if not EDGE.exists():
        monkeypatch.setattr("jarvis_plugin_hidden_browser.BROWSER", OTHER_BROWSER)
    yield manager, plugin
    await manager.teardown_all()
    db.close()


async def test_private_addresses_are_never_opened(browser, site):
    manager, _ = browser
    for url in (site, "file:///C:/Windows/win.ini", "http://localhost/", "http://192.168.1.1/"):
        result = await manager.run_tool("hidden_browser__open", {"url": url})
        assert result.is_error and "public internet" in result.content
    assert manager.tools()["hidden_browser__press_final"][1].risk == "confirm"
    assert manager.tools()["hidden_browser__download"][1].risk == "confirm"
    assert manager.tools()["hidden_browser__click"][1].risk == "safe"


async def test_reads_searches_and_asks_before_the_final_button(browser, site, monkeypatch, tmp_path):
    manager, plugin = browser

    async def local_is_fine(url):
        return url.startswith((site, "data:"))

    monkeypatch.setattr(plugin, "public", local_is_fine)
    page = await manager.run_tool("hidden_browser__open", {"url": site + "/index.html"})
    assert not page.is_error and page.untrusted
    assert "Cheap kettles" in page.content and "[1] field (text): Search" in page.content
    assert "[2] link: Blue kettle" in page.content

    found = await manager.run_tool("hidden_browser__type", {"number": 1, "text": "kettle", "enter": True})
    assert "3 kettles found" in found.content

    await manager.run_tool("hidden_browser__open", {"url": site + "/index.html"})
    kettle = await manager.run_tool("hidden_browser__click", {"number": 2})
    assert "Price: 25 euros" in kettle.content
    numbers = {line.split("]")[1].strip(): int(line[1:line.index("]")])
               for line in kettle.content.splitlines() if line.startswith("[")}
    secret = await manager.run_tool("hidden_browser__type", {"number": numbers["field (password): Password"],
                                                      "text": "hunter2"})
    assert secret.is_error and "never type passwords" in secret.content
    enter = await manager.run_tool("hidden_browser__type", {"number": numbers["field (text): Email"],
                                                     "text": "a@b.c", "enter": True})
    assert enter.is_error and "search fields" in enter.content
    order = numbers["button: Place order"]
    refused = await manager.run_tool("hidden_browser__click", {"number": order})
    assert refused.is_error and "press_final" in refused.content
    shown = await manager.run_tool("hidden_browser__click", {"number": numbers["button: Show reviews"]})
    assert not shown.is_error

    tool = manager.tools()["hidden_browser__press_final"][1]
    assert await tool.target({"number": order}) == '"Place order" on 127.0.0.1'
    done = await manager.run_tool("hidden_browser__press_final", {"number": order})
    assert "Order placed" in done.content

    await manager.run_tool("hidden_browser__open", {"url": site + "/index.html"})
    page = await manager.run_tool("hidden_browser__read", {})
    numbers = {line.split("]")[1].strip(): int(line[1:line.index("]")])
               for line in page.content.splitlines() if line.startswith("[")}
    saved = await manager.run_tool("hidden_browser__download", {"number": numbers["link: Manual"]})
    assert saved.content.startswith("Saved") and (tmp_path / "downloads" / "manual.pdf").exists()
    program = await manager.run_tool("hidden_browser__download", {"number": numbers["link: Setup"]})
    assert program.is_error and "never save" in program.content
    assert not (tmp_path / "downloads" / "setup.exe").exists()

    picture = await manager.run_tool("hidden_browser__look", {})
    assert picture.image[:2] == b"\xff\xd8"


async def test_requests_to_private_addresses_are_blocked_inside_pages(browser):
    _, plugin = browser
    seen = []

    class Route:
        def __init__(self, url):
            self.request = type("R", (), {"url": url})()

        async def continue_(self):
            seen.append(("go", self.request.url))

        async def abort(self, reason):
            seen.append(("stop", self.request.url))

    await plugin.guard(Route("http://127.0.0.1:8080/admin"))
    await plugin.guard(Route("data:image/png;base64,AA"))
    assert seen == [("stop", "http://127.0.0.1:8080/admin"), ("go", "data:image/png;base64,AA")]


def serve(answer):
    """A small web server; answer(handler) writes the response."""
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            answer(self)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def send_page(handler, html):
    body = html.encode()
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


async def test_redirects_and_websockets_never_reach_private_addresses(browser, monkeypatch):
    manager, plugin = browser
    reached = []

    def router_page(handler):
        reached.append(handler.path)
        send_page(handler, "ROUTER ADMIN")

    private = serve(router_page)
    port = private.server_address[1]

    def website(handler):
        if handler.path == "/go":
            handler.send_response(302)
            handler.send_header("Location", f"http://127.0.0.1:{port}/admin")
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        send_page(handler, f"""<p>hello</p><img src="/go">
            <button type=button aria-label="Continue">Pay now</button>
            <button type=button>Place your order</button>
            <script>new WebSocket("ws://127.0.0.1:{port}/ws")</script>""")

    public = serve(website)
    base = f"http://127.0.0.1:{public.server_address[1]}"

    async def only_the_website(url):
        return url.startswith(base)

    monkeypatch.setattr(plugin, "public", only_the_website)
    try:
        redirected = await manager.run_tool("hidden_browser__open", {"url": base + "/go"})
        assert "ROUTER" not in redirected.content
        page = await manager.run_tool("hidden_browser__open", {"url": base + "/"})
        assert "hello" in page.content
        await asyncio.sleep(1)
        assert reached == []
        for number in (1, 2):
            refused = await manager.run_tool("hidden_browser__click", {"number": number})
            assert refused.is_error and "press_final" in refused.content
    finally:
        private.shutdown()
        public.shutdown()


async def test_two_jobs_at_once_each_keep_their_own_page(browser, site, monkeypatch):
    manager, plugin = browser

    async def local_is_fine(url):
        return url.startswith((site, "data:"))

    monkeypatch.setattr(plugin, "public", local_is_fine)

    async def as_job(number, tool, args):
        token = worker_scope.set({"job": number})
        try:
            return await manager.run_tool(f"hidden_browser__{tool}", args)
        finally:
            worker_scope.reset(token)

    await as_job(1, "open", {"url": site + "/index.html"})
    await as_job(2, "open", {"url": site + "/results.html"})
    assert "Cheap kettles" in (await as_job(1, "read", {})).content
    assert "Price: 25 euros" in (await as_job(1, "click", {"number": 2})).content
    assert "3 kettles found" in (await as_job(2, "read", {})).content


async def test_a_page_that_was_interrupted_twice_still_opens(monkeypatch):
    plugin = object.__new__(BrowserPlugin)
    asked = []

    class Page:
        async def goto(self, url, **how):
            asked.append(url)
            if len(asked) < 3:
                raise PlaywrightError(f'Navigation to "{url}" is interrupted by another navigation to "{url}"')

    plugin.tabs = {}
    plugin.tab.page = Page()
    await plugin.go("https://example.com/")
    assert len(asked) == 3

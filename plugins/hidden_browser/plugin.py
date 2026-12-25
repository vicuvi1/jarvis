"""Jarvis's own hidden browser: Microsoft Edge driven by Playwright, with an empty profile.

Claude opens a page and gets its text plus a numbered list of what it can use (links, buttons,
fields). It clicks or types by number. Our code decides what is risky, not Claude:
- a button or link whose words mean buy, send, book, delete... (RISKY), or that submits a form,
  can't be pressed with click; press_final asks the user first ("confirm"),
- downloads ask first too, and programs (.exe, scripts...) are never saved,
- password, card and code fields are never typed into,
- every request, also from scripts, redirects and WebSockets, may only go to the public
  internet: the browser reaches it only through our own FilterProxy (proxy.py).
Page text is untrusted: it comes from websites.
"""
import asyncio
import ipaddress
import re
import socket
import time
from pathlib import Path
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from core.continuity import worker_scope
from core.plugin import BasePlugin, Tool, ToolResult
from plugins.hidden_browser.proxy import FilterProxy

BROWSER = {"channel": "msedge"}  # the Edge that comes with Windows
PART_CHARS = 6000
MAX_THINGS = 120
LABEL_CHARS = 80
IDLE_SECS = 300
LOAD_MS = 20000
OPEN_TRIES = 4
PUBLIC_HOST_TTL_SECS = 60
MAX_QUERY_CHARS = 200
RISKY = re.compile(
    r"\b(buy|pay|place (?:your |my |the |an )?order|order (?:now|and pay)|complete|finali[sz]e|"
    r"checkout|check out|purchase|book|reserve|subscribe|"
    r"sign up|register|send|submit|post|publish|delete|remove|cancel|confirm|donate|transfer|"
    r"apply now|accept|agree|unsubscribe|log ?out|sign out|"
    r"trimite|finalizeaz[aă]|cump[aă]r[aă]|pl[aă]te[sș]te|[sș]terge|comand[aă]|rezerv[aă]|anuleaz[aă]|"
    r"confirm[aă]|public[aă]|deconectare|ie[sș]ire)\b", re.IGNORECASE)
SECRET_FIELD = re.compile(r"pass|pwd|card|cc-|cvc|cvv|iban|ssn|security|otp|one-time|"
                          r"\bpin\b|verification|2fa|token", re.IGNORECASE)
SEARCH_FIELD = re.compile(r"^(q|query|search|s|k|keywords?)$|search", re.IGNORECASE)
NEVER_SAVE = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".scr", ".js", ".vbs", ".lnk", ".com",
              ".jar", ".hta", ".reg", ".dll", ".appx", ".msix", ".py", ".pyw", ".sh",
              ".html", ".htm", ".svg", ".zip", ".iso", ".msc", ".pif", ".cpl", ".wsf"}
DOWNLOADS = Path.home() / "Downloads" / "Jarvis"

# Marks every visible link, button and field with data-jarvis="<number>" and describes it.
THINGS_SCRIPT = """(max) => {
  document.querySelectorAll('[data-jarvis]').forEach(e => e.removeAttribute('data-jarvis'));
  const pick = 'a[href], button, input:not([type=hidden]), select, textarea, ' +
               '[role=button], [role=link], [role=checkbox], [role=searchbox], [onclick]';
  const things = [];
  for (const e of document.querySelectorAll(pick)) {
    const box = e.getBoundingClientRect();
    const style = getComputedStyle(e);
    if (!box.width || !box.height || style.visibility === 'hidden' || style.display === 'none') continue;
    if (things.length >= max) break;
    const n = things.length + 1;
    e.setAttribute('data-jarvis', String(n));
    const tag = e.tagName.toLowerCase();
    const type = (e.getAttribute('type') || (tag === 'input' ? 'text' : '')).toLowerCase();
    const spoken = (e.getAttribute('aria-label') || '').trim(), seen = (e.innerText || '').trim();
    // A label for screen readers must not hide other words on the button ("Pay now").
    const both = spoken && seen && !spoken.toLowerCase().includes(seen.toLowerCase()) ?
                 seen + ' (' + spoken + ')' : '';
    const label = (both || spoken || seen || e.value || e.placeholder ||
                   e.getAttribute('title') || e.getAttribute('name') ||
                   (e.querySelector('img') && e.querySelector('img').alt) || '').trim();
    const field = tag === 'textarea' || tag === 'select' ||
                  (tag === 'input' && !['button', 'submit', 'reset', 'image', 'checkbox', 'radio'].includes(type));
    things.push({
      n, tag, type, label: label.replace(/\\s+/g, ' '),
      kind: tag === 'a' ? 'link' : field ? (tag === 'select' ? 'choice' : 'field') :
            ['checkbox', 'radio'].includes(type) ? 'tick box' : 'button',
      name: (e.getAttribute('name') || '') + ' ' + (e.id || '') + ' ' + (e.getAttribute('autocomplete') || ''),
      role: e.getAttribute('role') || '',
      more: field ? '' : ((e.value || '') + ' ' + (e.getAttribute('title') || '')).trim(),
      submits: !!e.form && (type === 'submit' || type === 'image' || (tag === 'button' && type !== 'button' && type !== 'reset')),
      download: tag === 'a' && e.hasAttribute('download'),
      href: tag === 'a' ? e.href : '',
    });
  }
  return things;
}"""


def is_risky(thing: dict) -> bool:
    """Pressing it may buy, send, book, delete or submit something."""
    return bool(RISKY.search(f"{thing['label']} {thing.get('more', '')}")) or thing["submits"]


def is_secret(thing: dict) -> bool:
    return thing["type"] == "password" or bool(SECRET_FIELD.search(f"{thing['name']} {thing['label']}"))


def is_program(name: str) -> bool:
    return Path(name).suffix.lower() in NEVER_SAVE


def is_search(thing: dict) -> bool:
    return (thing["type"] == "search" or thing["role"] == "searchbox"
            or any(SEARCH_FIELD.search(word) for word in thing["name"].split()))


def described(thing: dict) -> str:
    extra = f" ({thing['type']})" if thing["kind"] == "field" and thing["type"] else ""
    return f"[{thing['n']}] {thing['kind']}{extra}: {thing['label'][:LABEL_CHARS] or '(no words)'}"


class Tab:
    """What one job sees: its page, the numbered things on it and the page's text."""

    def __init__(self):
        self.page = None
        self.things: dict[int, dict] = {}
        self.text = ""


class BrowserPlugin(BasePlugin):
    """One hidden Edge with a tab for each job; closed after five quiet minutes."""

    async def setup(self):
        self.playwright = self.browser = self.context = None
        self.tabs: dict[object, Tab] = {}
        self.proxy: FilterProxy | None = None
        self.public_hosts: dict[str, tuple[list[str], float]] = {}  # its addresses, until when
        self.lock = asyncio.Lock()
        self.last_used = 0.0
        self.closer: asyncio.Task | None = None

    async def teardown(self):
        if self.closer:
            self.closer.cancel()
        await self.close()

    @property
    def tab(self) -> Tab:
        """The tab of the job that is asking (jobs run side by side and must not mix up pages)."""
        job = (worker_scope.get() or {}).get("job")
        return self.tabs.setdefault(job, Tab())

    def tools(self) -> list[Tool]:
        number = {"type": "object", "properties": {"number": {"type": "integer"}},
                  "required": ["number"]}
        return [
            Tool(name="open",
                 description="Open a web page in Jarvis's own hidden browser (no logins). Returns "
                             "the page text and a numbered list of links, buttons and fields to "
                             "use with click, type and press_final. For jobs on a website: "
                             "searching a shop, reading several pages, filling in a form.",
                 input_schema={"type": "object", "properties": {"url": {"type": "string"}},
                               "required": ["url"]},
                 handler=self.open),
            Tool(name="read",
                 description="The page again (after waiting for it), or a later part of a long "
                             "page's text with part 2, 3...",
                 input_schema={"type": "object", "properties": {"part": {"type": "integer"}}},
                 handler=self.read),
            Tool(name="click",
                 description="Click a link or button by its number. Buttons that buy, send, book, "
                             "delete or submit a form are refused here: use press_final for them.",
                 input_schema=number, handler=self.click),
            Tool(name="type",
                 description="Type text into a field by its number, or pick an option in a "
                             "choice list. enter true presses Enter afterwards (search fields "
                             "only). Never for passwords, card numbers or codes.",
                 input_schema={"type": "object",
                               "properties": {"number": {"type": "integer"},
                                              "text": {"type": "string"},
                                              "enter": {"type": "boolean"}},
                               "required": ["number", "text"]},
                 handler=self.type),
            Tool(name="press_final",
                 description="Press a button that buys, sends, books, deletes or submits a form. "
                             "The user is asked first.",
                 input_schema=number, handler=self.press_final, risk="confirm",
                 target=self.what_it_is, confirm_prompt="Press {verified_target} in my browser?",
                 preview=self.preview),
            Tool(name="download",
                 description="Download the file a link points to, into Downloads\\Jarvis. The "
                             "user is asked first. Programs and scripts are never saved.",
                 input_schema=number, handler=self.download, risk="confirm",
                 target=self.what_it_is, confirm_prompt="Download {verified_target}?",
                 preview=self.preview),
            Tool(name="look",
                 description="A picture of what the browser shows now, when the text isn't "
                             "enough (prices in pictures, layout, charts).",
                 input_schema={"type": "object", "properties": {}}, handler=self.look),
        ]

    async def public(self, url: str) -> bool:
        """http(s), and every address the host name stands for is on the public internet."""
        parts = urlparse(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return False
        host = parts.hostname
        now = time.monotonic()
        cached = self.public_hosts.get(host)
        if not cached or cached[1] <= now:
            try:
                found = await asyncio.get_running_loop().getaddrinfo(
                    host, parts.port or 443, type=socket.SOCK_STREAM)
            except OSError:
                return False
            addresses = list(dict.fromkeys(info[4][0] for info in found))
            if not all(ipaddress.ip_address(address).is_global for address in addresses):
                addresses = []
            self.public_hosts[host] = (addresses, now + PUBLIC_HOST_TTL_SECS)
        return bool(self.public_hosts[host][0])

    async def resolve(self, url: str) -> list[str]:
        """For the proxy: the addresses that were checked, so it connects to exactly those."""
        if not await self.public(url):
            return []
        host = urlparse(url).hostname
        return self.public_hosts[host][0] if host in self.public_hosts else [host]

    async def guard(self, route):
        url = route.request.url
        if url.startswith(("data:", "blob:")) or await self.public(url):
            await route.continue_()
        else:
            await route.abort("blockedbyclient")

    async def start(self):
        if self.tab.page and not self.tab.page.is_closed():
            return
        if self.browser and self.browser.is_connected():
            self.tab.page = await self.context.new_page()
            return
        await self.close()
        self.proxy = FilterProxy(self.resolve)
        address = await self.proxy.start()
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(
            **BROWSER, headless=True, proxy={"server": address},
            args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
        self.context = await self.browser.new_context(accept_downloads=True, locale="en-US",
                                                      service_workers="block",
                                                      viewport={"width": 1280, "height": 900})
        await self.context.route("**/*", self.guard)
        self.context.on("page", self.switch_to)
        self.tab.page = await self.context.new_page()

    async def switch_to(self, page):
        """A click opened a new tab: the job that clicked goes on in it."""
        opener = await page.opener()
        for tab in self.tabs.values():
            if opener and tab.page is opener:
                tab.page = page

    async def close(self):
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
        if self.proxy:
            self.proxy.stop()
        self.playwright = self.browser = self.context = self.proxy = None
        self.tabs = {}

    async def close_when_quiet(self):
        while time.monotonic() - self.last_used < IDLE_SECS:
            await asyncio.sleep(IDLE_SECS - (time.monotonic() - self.last_used) + 1)
        async with self.lock:
            await self.close()

    def used(self):
        self.last_used = time.monotonic()
        if not self.closer or self.closer.done():
            self.closer = asyncio.create_task(self.close_when_quiet())

    async def snapshot(self, part: int = 1) -> ToolResult:
        """The page as Claude reads it: title, address, text (one part) and the numbered things."""
        page = self.tab.page
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=LOAD_MS)
        except PlaywrightError:
            pass
        await asyncio.sleep(0.5)
        try:
            self.tab.text = (await page.inner_text("body")).strip()
        except PlaywrightError:
            self.tab.text = ""
        things = await page.evaluate(THINGS_SCRIPT, MAX_THINGS)
        self.tab.things = {thing["n"]: thing for thing in things}
        parts = max(1, -(-len(self.tab.text) // PART_CHARS))
        part = min(max(part, 1), parts)
        text = self.tab.text[(part - 1) * PART_CHARS:part * PART_CHARS]
        more = f"\n(Part {part} of {parts}: read with part {part + 1} for more.)" if part < parts else ""
        lines = "\n".join(described(thing) for thing in things) or "(nothing to click)"
        return ToolResult(f"{await page.title()}\n{page.url}\n\nPage text:\n{text}{more}\n\n"
                          f"What you can use, by number:\n{lines}", untrusted=True)

    def thing(self, args: dict) -> dict | None:
        return self.tab.things.get(args.get("number")) if self.tab.page else None

    def element(self, thing: dict):
        return self.tab.page.locator(f'[data-jarvis="{thing["n"]}"]').first

    async def open(self, args: dict) -> ToolResult:
        url = args["url"].strip()
        if "://" not in url:
            url = f"https://{url}"
        if len(urlparse(url).query) > MAX_QUERY_CHARS:
            return ToolResult("That web address has too much data in its query string.",
                              is_error=True)
        if not await self.public(url):
            return ToolResult("I only open web pages on the public internet (http or https).",
                              is_error=True)
        async with self.lock:
            self.used()
            await self.start()
            try:
                await self.go(url)
            except PlaywrightError as error:
                return ToolResult(f"The page didn't open: {str(error).splitlines()[0]}",
                                  is_error=True)
            return await self.snapshot()

    async def go(self, url: str):
        """Tries again when the error page of the last address was still loading, or when the
        try before this one was."""
        for tries_left in reversed(range(OPEN_TRIES)):
            try:
                await self.tab.page.goto(url, wait_until="domcontentloaded", timeout=LOAD_MS)
                return
            except PlaywrightError as error:
                if "interrupted by another navigation" not in str(error) or not tries_left:
                    raise
                await asyncio.sleep(0.3)

    async def read(self, args: dict) -> ToolResult:
        if not self.tab.page:
            return ToolResult("No page is open: use open first.", is_error=True)
        async with self.lock:
            self.used()
            return await self.snapshot(args.get("part") or 1)

    async def click(self, args: dict) -> ToolResult:
        thing = self.thing(args)
        if not thing:
            return ToolResult("No such number on the page: read it again.", is_error=True)
        if is_risky(thing):
            return ToolResult(f"\"{thing['label'][:LABEL_CHARS]}\" may buy, send, book, delete or "
                              "submit something: use press_final, which asks the user first.",
                              is_error=True)
        if thing["download"]:
            return ToolResult("That link downloads a file: use download.", is_error=True)
        return await self.press(thing)

    async def press(self, thing: dict) -> ToolResult:
        async with self.lock:
            self.used()
            try:
                await self.element(thing).click(timeout=LOAD_MS)
            except PlaywrightError as error:
                return ToolResult(f"The click didn't work: {str(error).splitlines()[0]}",
                                  is_error=True)
            return await self.snapshot()

    async def type(self, args: dict) -> ToolResult:
        thing = self.thing(args)
        if not thing or thing["kind"] not in ("field", "choice"):
            return ToolResult("That number isn't a field: read the page again.", is_error=True)
        if is_secret(thing):
            return ToolResult("I never type passwords, card numbers or codes. The user has to "
                              "do that part.", is_error=True)
        if args.get("enter") and not is_search(thing):
            return ToolResult("Enter only works in search fields; press the form's button with "
                              "press_final instead.", is_error=True)
        async with self.lock:
            self.used()
            element = self.element(thing)
            try:
                if thing["kind"] == "choice":
                    await element.select_option(label=args["text"], timeout=LOAD_MS)
                else:
                    await element.fill(args["text"], timeout=LOAD_MS)
                    if args.get("enter"):
                        await element.press("Enter")
            except PlaywrightError as error:
                return ToolResult(f"Typing didn't work: {str(error).splitlines()[0]}",
                                  is_error=True)
            return await self.snapshot()

    async def what_it_is(self, args: dict) -> str:
        """For the yes question: the button's words and the site, or "" when it is gone."""
        thing = self.thing(args)
        if not thing:
            return ""
        try:
            still_there = await self.element(thing).count()
        except PlaywrightError:
            return ""
        site = urlparse(self.tab.page.url).hostname or "the page"
        return f"\"{thing['label'][:LABEL_CHARS] or 'the button'}\" on {site}" if still_there else ""

    def preview(self, args: dict) -> str:
        thing = self.thing(args)
        return f"{thing['label']}\n{self.tab.page.url}" if thing else ""

    async def press_final(self, args: dict) -> ToolResult:
        thing = self.thing(args)
        if not thing:
            return ToolResult("No such number on the page: read it again.", is_error=True)
        return await self.press(thing)

    async def download(self, args: dict) -> ToolResult:
        thing = self.thing(args)
        if not thing:
            return ToolResult("No such number on the page: read it again.", is_error=True)
        if is_program(urlparse(thing["href"]).path):
            return ToolResult("That is a program or script: I never save those.", is_error=True)
        async with self.lock:
            self.used()
            try:
                async with self.tab.page.expect_download(timeout=LOAD_MS) as waiting:
                    await self.element(thing).click(timeout=LOAD_MS)
                file = await waiting.value
            except PlaywrightError as error:
                return ToolResult(f"Nothing was downloaded: {str(error).splitlines()[0]}",
                                  is_error=True)
            name = Path(file.suggested_filename).name or "download"
            if is_program(name):
                await file.cancel()
                return ToolResult(f"{name} is a program or script: I never save those.",
                                  is_error=True)
            DOWNLOADS.mkdir(parents=True, exist_ok=True)
            target = DOWNLOADS / name
            if target.exists():
                stem, suffix = target.stem, target.suffix
                number = 2
                while target.exists():
                    target = DOWNLOADS / f"{stem} ({number}){suffix}"
                    number += 1
            await file.save_as(target)
            return ToolResult(f"Saved {target}")

    async def look(self, args: dict) -> ToolResult:
        if not self.tab.page:
            return ToolResult("No page is open: use open first.", is_error=True)
        async with self.lock:
            self.used()
            picture = await self.tab.page.screenshot(type="jpeg", quality=60)
            return ToolResult(f"What the browser shows at {self.tab.page.url}.", image=picture)

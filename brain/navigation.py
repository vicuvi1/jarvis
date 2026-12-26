"""Local, bounded navigation. Page text never supplies a command or a permission."""
import re
import time
from dataclasses import dataclass
from itertools import pairwise
from urllib.parse import quote_plus, urljoin

from brain.confirm import PendingAction
from core.db import log_tool_call

SNAP = "browser__browser_snapshot"
GO = "browser__browser_navigate"
SCREEN = "windows_mcp__Snapshot"
CLICK = "windows_mcp__Click"
SEARCH = {
    "youtube": "https://www.youtube.com/results?search_query=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?fulltext=1&search=",
}
VIDEO = re.compile(r"https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}")
ARTICLE = re.compile(r"https://en\.wikipedia\.org/wiki/[A-Za-z0-9_().,-]+")
ORDINALS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth"]
POSITION = re.compile(
    r"(?:(?:uh|um|please|no|actually|okay|jarvis|can you) )*"
    r"(?P<verb>click|play|open|select|choose)?(?: on)? ?(?:the )?"
    r"(?:(?P<number>" + "|".join(ORDINALS) + r"|[1-9](?:st|nd|rd|th)?)"
    r"(?: one| result| video| link| item)?|(?:one )?(?P<step>above|below)(?: it| that)?)"
    r"(?: instead| please)?")
FIND = re.compile(r"(?:please )?(?:open (youtube|wikipedia) and search(?: for)? (.+)"
                  r"|search (youtube|wikipedia) for (.+)|search for (.+) on (youtube|wikipedia))",
                  re.IGNORECASE)
URL = re.compile(r"(?m)^\s*- Page URL: (\S+)\s*$")
LINK = re.compile(r"(?m)^ *- link [^\n]*\[ref=[^\]]+\][^\n]*\n +- /url: (\S+)")
ROW = re.compile(r'\[#\d+\] \((-?\d+),(-?\d+)\) (hyperlink|listitem|list item|link) '
                 r'"([^"\r\n]{1,160})"  \[action:')


def page(text):
    urls = URL.findall(text)
    return urls[0] if len(urls) == 1 else ""


def links(site, text):
    """Allow only canonical read-only destinations. Never execute the page's click handler."""
    found = []
    for href in LINK.findall(text):
        if not href.startswith(("/", "https://")) or href.startswith("//"):
            continue
        try:
            url = urljoin(SEARCH[site], href)
        except ValueError:
            continue
        if site == "youtube":
            url = url.split("&", 1)[0]
        if (VIDEO if site == "youtube" else ARTICLE).fullmatch(url) and url not in found:
            found.append(url)
    return found


def layout(text):
    """Pick a single vertical list in the focused window. Reject grids and mixed lists."""
    focus, _, rest = text.partition("Opened Windows:")
    title = focus.partition("Focused Window:")[2].strip().splitlines()
    tree = rest.partition("UI Tree:")[2]
    if len(title) != 3 or not tree:
        return "", []
    windows = re.split(r'(?m)^[^"\n]*?window "([^"\n]+)"\s*$', tree)
    groups = [part for name, part in zip(windows[1::2], windows[2::2])
              if title[-1].strip().startswith(name + " ")]
    if len(groups) != 1:
        return "", []
    rows = sorted((int(y), int(x), role, label) for x, y, role, label in ROW.findall(groups[0]))
    if (len({r[2] for r in rows}) != 1 or len({r[3] for r in rows}) != len(rows)
            or any(b[0]-a[0] < 10 for a, b in pairwise(rows))):
        return "", []
    return title[-1].strip(), rows


@dataclass
class Results:
    site: str
    search: str
    current: str
    items: list
    expires: float
    index: int | None = None


class Navigation:
    def __init__(self, mcp, gate):
        self.mcp = mcp
        self.gate = gate
        self.results = None

    def reset(self):
        self.results = None

    async def read(self, tool=SNAP):
        result = await self.mcp.run_tool(tool, {})
        return "" if result.is_error else result.content

    def ask(self, prompt, run, source, preview=""):
        if not self.gate.ask(PendingAction(prompt, run, False, preview)):
            return "Please answer the pending request first."
        log_tool_call(self.mcp.db, source, "navigation", {}, "asked for a yes")
        return prompt

    async def visit(self, url):
        result = await self.mcp.run_tool(GO, {"url": url})
        if result.is_error:
            return ""
        # A slow page can still be loading. Retry only the read.
        for _ in range(2):
            text = await self.read()
            if page(text) == url:
                return text
        return ""

    async def search(self, site, query):
        self.reset()
        url = SEARCH[site] + quote_plus(query)
        text = await self.visit(url)
        if not text:
            return "I couldn't verify the search page. Check the browser before continuing."
        items = links(site, text)
        if not items:
            return "The search opened, but I couldn't verify any result links."
        self.results = Results(site, url, url, items, time.monotonic()+300)
        return f"I found {len(items)} verified links in my browser. Which one?"

    async def choose(self, result, index):
        if not 0 <= index < len(result.items):
            return "That position isn't in the verified list."
        text = await self.read()
        if page(text) != result.current or self.results is not result or time.monotonic() >= result.expires:
            self.reset()
            return "The page or task changed. Please search again."
        if result.current == result.search and links(result.site, text) != result.items:
            self.reset()
            return "The results changed. Please search again so I can check the order."
        target = result.items[index]
        if not await self.visit(target):
            self.reset()
            return "I couldn't verify the destination. I stopped without clicking anything else."
        result.index, result.current = index, target
        return f"Opened result {index+1}. Say 'back to results' to return."

    async def desktop(self, index, relative):
        window, rows = layout(await self.read(SCREEN))
        if not rows:
            return "I can't identify a single list in the focused window. Which item do you mean?"
        if relative and (not self.results or self.results.current != window or self.results.items != rows):
            return "That list changed. Please name the item."
        if not 0 <= index < len(rows):
            return "That position isn't visible."
        y, x, _, label = rows[index]

        async def run():
            if layout(await self.read(SCREEN)) != (window, rows):
                return "The window or list changed. I didn't click."
            action = await self.mcp.run_tool(CLICK, {"loc": [x, y]})
            if action.is_error:
                return "The click failed."
            after = await self.read(SCREEN)
            self.results = Results("desktop", "", window, rows, time.monotonic()+90, index)
            if layout(after) == (window, rows) or not after:
                return "I clicked once but couldn't verify a change."
            return "I clicked once and the screen changed."

        return self.ask(f"Click item {index+1}? I cannot verify what this control does. "
                        "Check the label and say yes or no.", run, "windows_mcp",
                        f"Screen label (unverified)\n{label}")

    async def handle(self, text):
        phrase = text.strip().rstrip(".!?")
        command = " ".join(phrase.lower().replace(",", " ").split())
        if self.results and self.results.expires <= time.monotonic():
            self.reset()
        result = self.results
        if command in ("scroll up", "scroll down") and "windows_mcp__Scroll" in self.mcp.tools():
            scroll = await self.mcp.run_tool("windows_mcp__Scroll", {
                "direction": command.split()[1], "wheel_times": 3})
            return "I couldn't scroll." if scroll.is_error else "Scrolled."
        if command in ("end navigation", "stop navigating"):
            self.reset()
            return "Navigation permissions cleared for this task."
        if command == "back to results" and result and result.site in SEARCH:
            if page(await self.read()) == result.current:
                returned = await self.visit(result.search)
                if returned and links(result.site, returned) == result.items:
                    result.current = result.search
                    return "Back at the search results."
                if returned:
                    self.reset()
                    return "Back at the search results. The order changed, so I cleared the list."
            self.reset()
            return "I couldn't verify the return page."
        match = FIND.fullmatch(phrase)
        if match and {GO, SNAP} <= self.mcp.tools().keys():
            a, b, c, d, e, f = match.groups()
            site, query = (a or c or f).lower(), (b or d or e).strip()
            if not query or len(query) > 160:
                return "Please give me a short search phrase."
            self.reset()
            if self.mcp.app_settings.get("trust_"+site) is True:
                return await self.search(site, query)
            return self.ask(f'Search {site} for "{query}" and allow opening its verified results '
                            'for five minutes? This shares the search with the site. Say yes or no.',
                            lambda: self.search(site, query), "browser")
        pos = POSITION.fullmatch(command)
        if not pos or not (pos["verb"] or result) or command.isdigit():
            return None
        by_mouse = {SCREEN, CLICK} <= self.mcp.tools().keys()
        if not result and not by_mouse:  # nothing to choose from here: Claude knows what "it" is
            return None
        if pos["step"]:
            if not result or result.index is None:
                return "Which item should I start from?"
            index = result.index + (1 if pos["step"] == "below" else -1)
        else:
            number = pos["number"]
            index = ORDINALS.index(number) if number in ORDINALS else int(number[0])-1
        if result and result.site in SEARCH:
            return await self.choose(result, index)
        if by_mouse:
            return await self.desktop(index, bool(pos["step"]))
        return "I need a verified list. Enable computer control or search in my browser first."

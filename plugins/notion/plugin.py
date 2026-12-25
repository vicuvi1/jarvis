"""Notes to Notion: one page per note, under the page the user chose. Only makes new pages."""
import re

import httpx

from core.plugin import BasePlugin, Tool, ToolResult
from core.receipts import receipt

API = "https://api.notion.com/v1"
VERSION = "2022-06-28"
TIMEOUT_SECS = 20
BLOCK_CHARS = 1900  # Notion takes at most 2000 characters in one piece of text
MOST_BLOCKS = 90
NOT_SET_UP = "Notion isn't connected yet: fill in the token and the page in the notion plugin's settings."
WHY = {401: "Notion rejected the token. Paste a new one in the notion plugin's settings.",
       404: "Notion doesn't show that page to Jarvis. Open the page in Notion, then Connections, and add your integration.",
       429: "Notion is busy. Try again in a minute."}


def page_id(address: str) -> str | None:
    """The id is the last 32 hex characters of the page's part of the address; a title before it
    may end in hex letters or digits too ("Journal-2026-<id>")."""
    last_part = address.split("?")[0].split("#")[0].rstrip("/").split("/")[-1]
    found = re.search(r"[0-9a-f]{32}$", last_part.replace("-", "").lower())
    return found[0] if found else None


def blocks_of(text: str) -> list[dict]:
    """Paragraphs, bullets and headings as Notion blocks."""
    blocks = []
    for line in text.splitlines():
        line = line.strip()
        kind, words = "paragraph", line
        if line.startswith(("- ", "* ")):
            kind, words = "bulleted_list_item", line[2:]
        elif line.startswith("#"):
            kind, words = "heading_3", line.lstrip("# ")
        for start in range(0, len(words), BLOCK_CHARS):
            blocks.append({"object": "block", "type": kind, kind: {
                "rich_text": [{"type": "text", "text": {"content": words[start:start + BLOCK_CHARS]}}]}})
    return blocks


MAX_READ_CHARS = 8000
MAX_SEARCH_RESULTS = 10


def page_title(page: dict) -> str:
    """Extract the plain title text from a Notion page object."""
    props = page.get("properties") or {}
    for prop in props.values():
        if isinstance(prop, dict) and prop.get("type") == "title":
            text = "".join(part.get("plain_text", "") for part in prop.get("title") or [])
            if text.strip():
                return text.strip()
    return "Untitled"


def blocks_text(blocks: list[dict]) -> str:
    """Turn Notion block objects into plain readable text."""
    lines = []
    for block in blocks:
        kind = block.get("type") or ""
        data = block.get(kind)
        if not isinstance(data, dict):
            continue
        rich = data.get("rich_text") or []
        text = "".join(part.get("plain_text", "") for part in rich).strip()
        if not text:
            continue
        if kind == "to_do":
            mark = "[x]" if data.get("checked") else "[ ]"
            lines.append(f"{mark} {text}")
        elif kind in ("bulleted_list_item", "numbered_list_item"):
            lines.append(f"- {text}")
        elif kind.startswith("heading_"):
            lines.append(f"# {text}")
        else:
            lines.append(text)
    return "\n".join(lines)


class NotionPlugin(BasePlugin):
    def not_ready(self) -> str | None:
        return None if self.ctx.settings.get("token") and page_id(self.ctx.settings.get("page")) else NOT_SET_UP

    async def call(self, method: str, path: str, body: dict | None = None) -> httpx.Response:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECS) as client:
            return await client.request(method, API + path, json=body, headers={
                "Authorization": f"Bearer {self.ctx.settings.get('token')}", "Notion-Version": VERSION})

    async def test_connection(self) -> str:
        """What is wrong, or ""."""
        if self.not_ready():
            return NOT_SET_UP
        reply = await self.call("GET", f"/pages/{page_id(self.ctx.settings.get('page'))}")
        return "" if reply.status_code == 200 else WHY.get(reply.status_code, "Notion didn't answer as expected.")

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="save", risk="confirm", confirm_prompt="Save {title} to Notion?",
                description="Save a note as a new page in the user's Notion. text: plain lines, \"- \" for bullets, \"# \" for headings.",
                input_schema={"type": "object", "required": ["title", "text"], "properties": {
                    "title": {"type": "string", "maxLength": 200}, "text": {"type": "string", "maxLength": 20000}}},
                handler=self.save, preview=lambda args: f"{args['title']}\n\n{args['text']}",
            ),
            Tool(
                name="search",
                description="Search the user's Notion pages by title or words.",
                input_schema={"type": "object", "required": ["query"], "properties": {
                    "query": {"type": "string", "minLength": 1, "maxLength": 200},
                    "limit": {"type": "integer", "minimum": 1, "maximum": MAX_SEARCH_RESULTS, "default": 5},
                }},
                handler=self.search,
            ),
            Tool(
                name="read",
                description="Read the text of a Notion page by its id (from notion__search) or URL.",
                input_schema={"type": "object", "required": ["page"], "properties": {
                    "page": {"type": "string", "minLength": 1, "maxLength": 300},
                }},
                handler=self.read,
            ),
        ]

    async def save(self, args: dict) -> ToolResult:
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        blocks = blocks_of(args["text"])
        if len(blocks) > MOST_BLOCKS:
            return ToolResult("That note is too long for one page. Split it in two.", is_error=True)
        try:
            reply = await self.call("POST", "/pages", {
                "parent": {"page_id": page_id(self.ctx.settings.get("page"))}, "children": blocks,
                "properties": {"title": {"title": [{"text": {"content": args["title"][:200]}}]}}})
        except httpx.ConnectError:
            return ToolResult("I couldn't reach Notion. Nothing was saved.", is_error=True, reason="offline")
        except httpx.HTTPError:
            return ToolResult("Notion didn't answer, so it may or may not be saved. Look there first.", is_error=True,
                              reason="unknown_outcome")
        if reply.status_code != 200:
            return ToolResult(WHY.get(reply.status_code, "Notion didn't take the note."), is_error=True)
        made = reply.json()
        return ToolResult(f"Saved to Notion: {args['title']}.",
                          receipt=receipt("notion_page", made.get("id", ""), args["title"], bool(made.get("id"))))

    async def search(self, args: dict) -> ToolResult:
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        limit = max(1, min(int(args.get("limit") or 5), MAX_SEARCH_RESULTS))
        try:
            reply = await self.call("POST", "/search", {
                "query": args["query"],
                "filter": {"value": "page", "property": "object"},
                "page_size": limit,
            })
        except httpx.ConnectError:
            return ToolResult("I couldn't reach Notion right now.", is_error=True, reason="offline")
        except httpx.HTTPError:
            return ToolResult("Notion didn't answer in time.", is_error=True, reason="timeout")
        if reply.status_code != 200:
            return ToolResult(WHY.get(reply.status_code, "Notion search failed."), is_error=True)
        pages = reply.json().get("results") or []
        if not pages:
            return ToolResult("No Notion pages found.", empty=True)
        lines = []
        for page in pages[:limit]:
            edited = str(page.get("last_edited_time") or "")[:10]
            lines.append(f"[id {page.get('id', '')}] {page_title(page)}" + (f" (edited {edited})" if edited else ""))
        return ToolResult("\n".join(lines), untrusted=True)

    async def read(self, args: dict) -> ToolResult:
        if self.not_ready():
            return ToolResult(NOT_SET_UP, is_error=True, reason="not_set_up")
        pid = page_id(args["page"])
        if not pid:
            return ToolResult("That doesn't look like a Notion page ID or link.", is_error=True)
        try:
            page_resp = await self.call("GET", f"/pages/{pid}")
            if page_resp.status_code != 200:
                return ToolResult(WHY.get(page_resp.status_code, "Couldn't open that Notion page."), is_error=True)
            blocks_resp = await self.call("GET", f"/blocks/{pid}/children?page_size=100")
            if blocks_resp.status_code != 200:
                return ToolResult(WHY.get(blocks_resp.status_code, "Couldn't read that Notion page."), is_error=True)
        except httpx.ConnectError:
            return ToolResult("I couldn't reach Notion right now.", is_error=True, reason="offline")
        except httpx.HTTPError:
            return ToolResult("Notion didn't answer in time.", is_error=True, reason="timeout")
        title = page_title(page_resp.json())
        body = blocks_text(blocks_resp.json().get("results") or [])
        if not body:
            return ToolResult(f"{title} (empty page)", untrusted=True)
        return ToolResult(f"{title}\n\n{body[:MAX_READ_CHARS]}", untrusted=True)

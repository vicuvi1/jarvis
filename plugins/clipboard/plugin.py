"""The text on the Windows clipboard, for "summarize / translate / explain what I copied"."""
from core.clipboard import clipboard_text
from core.plugin import BasePlugin, Tool, ToolResult

MAX_CHARS = 8000


class ClipboardPlugin(BasePlugin):
    """One read-only tool: what the user copied."""

    def tools(self) -> list[Tool]:
        return [
            Tool(name="read",
                 description="The text the user copied (their clipboard). Use it when they say "
                             "\"what I copied\" or \"my clipboard\", e.g. to summarize, translate "
                             "or explain it. For text they have selected but not copied, "
                             "use selection__read.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.read),
        ]

    async def read(self, args: dict) -> ToolResult:
        text = clipboard_text().strip()
        if not text:
            return ToolResult("The clipboard has no text in it.")
        cut = "\n[... cut off]" if len(text) > MAX_CHARS else ""
        return ToolResult(text[:MAX_CHARS] + cut, untrusted=True)

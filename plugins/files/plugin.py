"""File search: find files by name, type and date, read their text, open them."""
import asyncio
import os
import re
import time
import zipfile
from datetime import datetime
from pathlib import Path

from core.plugin import BasePlugin, Tool, ToolResult

HOME_FOLDERS = ("Documents", "Downloads", "Desktop")
SKIP_FOLDERS = {"node_modules", "__pycache__", "venv", "site-packages", "appdata", "$recycle.bin"}
SEARCH_SECS = 10
MAX_RESULTS = 10
MAX_CHARS = 8000
MAX_PDF_PAGES = 30
TEXT_TYPES = {".txt", ".md", ".csv", ".json", ".log", ".xml", ".html", ".ini", ".yaml", ".yml",
              ".py", ".js", ".ts", ".css", ".sql", ".srt", ".rtf", ".tex"}
OPEN_TYPES = TEXT_TYPES - {".py", ".js", ".ts", ".html"} | {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".odt", ".epub",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".mp3", ".wav", ".flac", ".m4a",
    ".mp4", ".mkv", ".mov", ".avi", ".zip"}
WORD_XML = "word/document.xml"


def default_folders() -> list[Path]:
    """Documents, Downloads and Desktop, also inside OneDrive when Windows keeps them there."""
    bases = [Path.home()]
    if os.environ.get("OneDrive"):
        bases.append(Path(os.environ["OneDrive"]))
    return [base / name for base in bases for name in HOME_FOLDERS if (base / name).is_dir()]


def walk(folder: Path, deadline: float):
    """Every file under folder as an os.DirEntry. Hidden and dependency folders are skipped;
    stops quietly at the deadline."""
    waiting = [folder]
    while waiting and time.monotonic() < deadline:
        try:
            entries = list(os.scandir(waiting.pop()))
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                if not entry.name.startswith(".") and entry.name.lower() not in SKIP_FOLDERS:
                    waiting.append(Path(entry.path))
            elif entry.is_file(follow_symlinks=False):
                yield entry


def find_files(folders: list[Path], words: list[str], extension: str, newer_than: float,
               seconds: float = SEARCH_SECS) -> list[tuple[int, float, int, str]]:
    """All matches as (words matched, modified time, size, path): files whose name has the
    most of the words first, then the newest. With words, at least one must match."""
    deadline = time.monotonic() + seconds
    found = []
    for folder in folders:
        for entry in walk(folder, deadline):
            name = entry.name.lower()
            if extension and not name.endswith(extension):
                continue
            score = sum(word in name for word in words)
            if words and not score:
                continue
            try:
                info = entry.stat()
            except OSError:
                continue
            if info.st_mtime >= newer_than:
                found.append((score, info.st_mtime, info.st_size, entry.path))
    return sorted(found, reverse=True)


def size_text(size: int) -> str:
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024))} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def pdf_text(path: Path) -> str:
    from pypdf import PdfReader

    pages = PdfReader(path).pages[:MAX_PDF_PAGES]
    return "\n".join(page.extract_text() or "" for page in pages)


def word_text(path: Path) -> str:
    """The text of a .docx: it is a zip file whose document.xml holds the paragraphs."""
    with zipfile.ZipFile(path) as archive:
        xml = archive.read(WORD_XML).decode("utf-8", "replace")
    return re.sub(r"<[^>]+>", "", xml.replace("</w:p>", "\n"))


def file_text(path: Path) -> str | None:
    """The text inside the file, or None for a type that can't be read as text."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        return pdf_text(path)
    if kind == ".docx":
        return word_text(path)
    if kind in TEXT_TYPES:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read(MAX_CHARS + 1)
    return None


class FilesPlugin(BasePlugin):
    """Three read-only tools: find, read, open. All stay inside the user's chosen folders."""

    def folders(self) -> list[Path]:
        extra = [Path(part.strip()) for part in self.ctx.settings.get("extra_folders").split(";")
                 if part.strip()]
        return default_folders() + [folder for folder in extra if folder.is_dir()]

    def allowed(self, path: str) -> Path | None:
        """The real path if it is an existing file inside one of the folders, else None."""
        try:
            real = Path(path).resolve(strict=True)
        except OSError:
            return None
        inside = any(real.is_relative_to(folder.resolve()) for folder in self.folders())
        return real if inside and real.is_file() else None

    def tools(self) -> list[Tool]:
        path_schema = {"type": "object", "required": ["path"], "properties": {
            "path": {"type": "string", "description": "Full path, from find"}}}
        return [
            Tool(name="find",
                 description="Find files on the user's PC (Documents, Downloads, Desktop) by "
                             "words in the file name, newest first. Use few, distinctive "
                             "words: for \"the PDF about my taxes I downloaded last week\" use "
                             "query \"tax\", extension \"pdf\", days 7. An empty query lists "
                             "the newest files. Say file names, never full paths, out loud.",
                 input_schema={"type": "object", "properties": {
                     "query": {"type": "string", "default": ""},
                     "extension": {"type": "string", "description": "e.g. pdf, docx, jpg"},
                     "days": {"type": "integer", "minimum": 1,
                              "description": "Only files changed in the last days"}}},
                 handler=self.find),
            Tool(name="read",
                 description="The text inside a file found with find (text files, PDF, Word "
                             f".docx; the first {MAX_CHARS} characters), to answer questions "
                             "about it or summarize it.",
                 input_schema=path_schema,
                 handler=self.read),
            Tool(name="open",
                 description="Open a file found with find in its usual app, for the user to "
                             "look at (documents, pictures, audio, video; not programs).",
                 input_schema=path_schema,
                 handler=self.open),
        ]

    async def find(self, args: dict) -> ToolResult:
        words = re.findall(r"\w+", args.get("query", "").lower())
        extension = args.get("extension", "").lower().strip(". ")
        newer_than = time.time() - args["days"] * 86400 if args.get("days") else 0.0
        found = await asyncio.to_thread(
            find_files, self.folders(), words, f".{extension}" if extension else "", newer_than)
        if not found:
            return ToolResult("No file matches. Try fewer or other words.")
        lines = [f"{path} | {size_text(size)} | changed {datetime.fromtimestamp(changed):%Y-%m-%d %H:%M}"
                 for _, changed, size, path in found[:MAX_RESULTS]]
        if len(found) > MAX_RESULTS:
            lines.append(f"[{len(found)} files match; these are the best {MAX_RESULTS}]")
        return ToolResult("\n".join(lines), untrusted=True)

    async def read(self, args: dict) -> ToolResult:
        path = self.allowed(args["path"])
        if not path:
            return ToolResult("No such file in the folders Jarvis may search.", is_error=True)
        try:
            text = await asyncio.to_thread(file_text, path)
        except Exception as error:  # noqa: BLE001
            return ToolResult(f"Couldn't read {path.name}: {error}", is_error=True)
        if text is None:
            return ToolResult(f"{path.suffix or 'This type of'} files can't be read as text. "
                              "Offer to open it instead.", is_error=True)
        if not text.strip():
            return ToolResult(f"{path.name} has no readable text (maybe it is scanned pages).")
        cut = "\n[... cut off]" if len(text) > MAX_CHARS else ""
        return ToolResult(text[:MAX_CHARS] + cut, untrusted=True)

    async def open(self, args: dict) -> ToolResult:
        path = self.allowed(args["path"])
        if not path:
            return ToolResult("No such file in the folders Jarvis may search.", is_error=True)
        if path.suffix.lower() not in OPEN_TYPES:
            return ToolResult(f"Jarvis doesn't open {path.suffix or 'this type of'} files "
                              "(only documents and media, never programs or scripts).",
                              is_error=True)
        os.startfile(path)
        return ToolResult(f"Opened {path.name}.")

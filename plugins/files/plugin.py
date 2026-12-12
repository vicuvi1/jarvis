"""File search: find files by name, type and date, or by words inside them; read their
text; open them.

Searching inside files uses an index: a table in the plugin's own SQLite file with the text
of every document (SQLite's FTS5 full-text search). A background loop keeps it up to date:
it reads files that are new or changed and forgets files that are gone.
"""
import asyncio
import os
import re
import sqlite3
import threading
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
INDEX_TYPES = {".pdf", ".docx", ".txt", ".md", ".rtf", ".tex"}
INDEX_MAX_BYTES = 30 * 1024 * 1024
INDEX_MAX_CHARS = 200_000
INDEX_PDF_PAGES = 100
INDEX_START_SECS = 60
INDEX_EVERY_SECS = 30 * 60
INDEX_PAUSE_SECS = 0.05
INDEX_TABLES = """
CREATE TABLE IF NOT EXISTS indexed (path TEXT PRIMARY KEY, changed REAL);
CREATE VIRTUAL TABLE IF NOT EXISTS texts USING fts5(
    path UNINDEXED, body, tokenize='porter unicode61'
);
"""
STILL_BUILDING = "[The index is still being built, so some files may be missing.]"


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


def pdf_text(path: Path, max_pages: int) -> str:
    from pypdf import PdfReader

    pages = PdfReader(path).pages[:max_pages]
    return "\n".join(page.extract_text() or "" for page in pages)


def word_text(path: Path) -> str:
    """The text of a .docx: it is a zip file whose document.xml holds the paragraphs."""
    with zipfile.ZipFile(path) as archive:
        xml = archive.read(WORD_XML).decode("utf-8", "replace")
    return re.sub(r"<[^>]+>", "", xml.replace("</w:p>", "\n"))


def file_text(path: Path, max_chars: int = MAX_CHARS,
              max_pages: int = MAX_PDF_PAGES) -> str | None:
    """The text inside the file, or None for a type that can't be read as text."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        return pdf_text(path, max_pages)
    if kind == ".docx":
        return word_text(path)
    if kind in TEXT_TYPES:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read(max_chars + 1)
    return None


def update_index(store: sqlite3.Connection, folders: list[Path], stop: threading.Event) -> int:
    """Bring the text index in line with the disk: forget files that are gone, read files
    that are new or changed. Returns how many files it read. Runs in a thread; a short pause
    after each file leaves the processor to the voice."""
    on_disk = {}
    for folder in folders:
        for entry in walk(folder, float("inf")):
            if os.path.splitext(entry.name)[1].lower() not in INDEX_TYPES:
                continue
            try:
                info = entry.stat()
            except OSError:
                continue
            if info.st_size <= INDEX_MAX_BYTES:
                on_disk[entry.path] = info.st_mtime
    known = dict(store.execute("SELECT path, changed FROM indexed").fetchall())
    for path in known.keys() - on_disk.keys():
        store.execute("DELETE FROM indexed WHERE path = ?", (path,))
        store.execute("DELETE FROM texts WHERE path = ?", (path,))
    read = 0
    for path, changed in on_disk.items():
        if stop.is_set():
            break
        if known.get(path) == changed:
            continue
        try:
            text = file_text(Path(path), INDEX_MAX_CHARS, INDEX_PDF_PAGES) or ""
        except Exception:  # noqa: BLE001  a broken or locked file is indexed by name only
            text = ""
        body = f"{os.path.basename(path)}\n{text[:INDEX_MAX_CHARS]}"
        store.execute("DELETE FROM texts WHERE path = ?", (path,))
        store.execute("INSERT INTO texts (path, body) VALUES (?, ?)", (path, body))
        store.execute("INSERT OR REPLACE INTO indexed (path, changed) VALUES (?, ?)",
                      (path, changed))
        read += 1
        time.sleep(INDEX_PAUSE_SECS)
    return read


def search_index(store: sqlite3.Connection, query: str,
                 limit: int = MAX_RESULTS) -> list[tuple[str, float, str]]:
    """The files whose text matches best, as (path, modified time, the passage that matched).
    First files with all the words; if there are none, files with any of them."""
    words = [word for word in re.findall(r"\w+", query) if len(word) >= 2]
    if not words:
        return []
    for joiner in (" ", " OR "):
        found = store.execute(
            "SELECT texts.path, indexed.changed, snippet(texts, 1, '', '', ' ... ', 30) "
            "FROM texts JOIN indexed ON indexed.path = texts.path "
            "WHERE texts MATCH ? ORDER BY rank LIMIT ?",
            (joiner.join(f'"{word}"' for word in words), limit)).fetchall()
        if found:
            return found
    return []


class FilesPlugin(BasePlugin):
    """Read-only tools: find, search_text, read, open. All stay inside the user's chosen
    folders."""

    async def setup(self):
        self.ctx.store.executescript(INDEX_TABLES)
        self.stop = threading.Event()
        self.index_ready = bool(self.ctx.store.execute("SELECT 1 FROM indexed LIMIT 1").fetchone())
        self.indexer: asyncio.Task | None = None
        if self.ctx.settings.get("search_inside"):
            self.indexer = asyncio.create_task(self.keep_index())

    async def teardown(self):
        self.stop.set()
        if self.indexer:
            self.indexer.cancel()

    async def on_settings_changed(self, key: str, value):
        if key != "search_inside":
            return
        if value and not self.indexer:
            self.stop.clear()
            self.indexer = asyncio.create_task(self.keep_index())
        elif not value and self.indexer:
            self.stop.set()
            self.indexer.cancel()
            self.indexer = None

    async def keep_index(self):
        """Background loop: update the index a minute after start, then every half hour."""
        await asyncio.sleep(INDEX_START_SECS)
        while True:
            began = time.monotonic()
            read = await self.refresh_index()
            if read:
                self.ctx.log.info(f"File index: read {read} files in "
                                  f"{time.monotonic() - began:.0f} s")
            await asyncio.sleep(INDEX_EVERY_SECS)

    async def refresh_index(self) -> int:
        read = await asyncio.to_thread(update_index, self.ctx.store, self.folders(), self.stop)
        self.index_ready = not self.stop.is_set()
        return read

    def newest(self, count: int) -> list[tuple[str, float]]:
        """The indexed files changed last, as (path, modified time), for the window."""
        return self.ctx.store.execute(
            "SELECT path, changed FROM indexed ORDER BY changed DESC LIMIT ?", (count,)).fetchall()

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
            Tool(name="search_text",
                 description="Find files by words inside them (PDF, Word, text and Markdown "
                             "files): \"which document mentions the notice period?\". "
                             "Returns each file with the passage that matched; use read for "
                             "more of it. For words in the file name, use find.",
                 input_schema={"type": "object", "required": ["query"], "properties": {
                     "query": {"type": "string", "description": "A few distinctive words"}}},
                 handler=self.search_text),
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

    async def search_text(self, args: dict) -> ToolResult:
        if not self.ctx.settings.get("search_inside"):
            return ToolResult("Searching inside files is turned off in the files plugin's "
                              "settings.", is_error=True)
        found = [(path, changed, passage)
                 for path, changed, passage in search_index(self.ctx.store, args["query"])
                 if self.allowed(path)]
        lines = [f"{path} | changed {datetime.fromtimestamp(changed):%Y-%m-%d}\n"
                 f"  {' '.join(passage.split())}" for path, changed, passage in found]
        if not self.index_ready:
            lines.append(STILL_BUILDING)
        if not found:
            lines.insert(0, "No file has those words in it. Try other words.")
        return ToolResult("\n".join(lines), untrusted=bool(found))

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

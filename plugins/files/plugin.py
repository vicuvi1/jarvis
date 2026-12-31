"""File search: find files by name, type and date, or by words inside them; read their
text; open them.

Searching inside files uses an index: a table in the plugin's own SQLite file with the text
of every document (SQLite's FTS5 full-text search). A background loop keeps it up to date:
it reads files that are new or changed and forgets files that are gone.

Asking about a long document ("what does the contract say about the notice period?") reads
the whole file, cuts it into passages and returns the ones that match the question best,
each with its page or part, ranked by the same FTS5 search in a throwaway in-memory table.

Files the user dropped on the window (give) may be read wherever they are, until the window lets
go of them: Claude sees their paths, and "this file" means the newest one.
"""
import asyncio
import html
import os
import re
import sqlite3
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from PIL import Image

from core.continuity import worker_scope
from core.open_file import open_file
from core.pictures import to_jpeg
from core.plugin import BasePlugin, Intent, IntentMatch, Tool, ToolResult

HOME_FOLDERS = ("Documents", "Downloads", "Desktop")
SKIP_FOLDERS = {"node_modules", "__pycache__", "venv", "site-packages", "appdata", "$recycle.bin", "steamapps"}
SEARCH_SECS = 10
MAX_RESULTS = 10
MAX_CHARS = 8000
PASSAGE_CHARS = 1200
MAX_PDF_PAGES = 30
TEXT_TYPES = {".txt", ".md", ".csv", ".json", ".log", ".xml", ".html", ".ini", ".yaml", ".yml",
              ".py", ".js", ".ts", ".css", ".sql", ".srt", ".rtf", ".tex"}
OPEN_TYPES = TEXT_TYPES - {".py", ".js", ".ts", ".html"} | {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".odt", ".epub",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".mp3", ".wav", ".flac", ".m4a",
    ".mp4", ".mkv", ".mov", ".avi", ".zip"}
# What people call files, for "find my tax pdf"
KINDS = {"pdf": (".pdf",), "word file": (".docx", ".doc"), "word document": (".docx", ".doc"),
         "spreadsheet": (".xlsx", ".xls", ".csv"), "excel file": (".xlsx", ".xls"), "presentation": (".pptx", ".ppt"),
         "photo": (".jpg", ".jpeg", ".png"), "picture": (".png", ".jpg", ".jpeg", ".gif", ".webp"),
         "document": (".pdf", ".docx", ".doc", ".odt", ".txt", ".md"), "file": ()}
KIND = "(?P<kind>" + "|".join(sorted(KINDS, key=len, reverse=True)) + ")s?"
WHEN = {"today": 1, "yesterday": 2, "this week": 7, "last week": 14, "this month": 31, "last month": 62}
SINCE = "(?: from (?P<when>" + "|".join(WHEN) + "))?"
LOOK_FOR = r"(?:find|look for|search for|where is|where's|show me)(?: me)? (?:my |the |a |that )?(?:latest |newest |last )?"
SHOWN_FILES = 6
PICTURE_TYPES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
MAX_GIVEN = 5
CANT_READ = "I can read PDF, Word and text files, and look at pictures. Not {kind} files."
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


def pdf_pages(path: Path, max_pages: int) -> list[str]:
    from pypdf import PdfReader

    return [page.extract_text() or "" for page in PdfReader(path).pages[:max_pages]]


def pdf_text(path: Path, max_pages: int) -> str:
    return "\n".join(pdf_pages(path, max_pages))


def word_text(path: Path) -> str:
    """The text of a .docx: it is a zip file whose document.xml holds the paragraphs."""
    with zipfile.ZipFile(path) as archive:
        xml = archive.read(WORD_XML).decode("utf-8", "replace")
    xml = re.sub(r"<w:tab/>|<w:tab [^>]*/>", "\t", re.sub(r"<w:(?:br|cr)(?: [^>]*)?/>|</w:p>", "\n", xml))
    return html.unescape(re.sub(r"<[^>]+>", "", xml))


def file_text(path: Path, max_chars: int = MAX_CHARS,
              max_pages: int = MAX_PDF_PAGES) -> str | None:
    """The text inside the file, or None for a type that can't be read as text."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        return pdf_text(path, max_pages)
    if kind == ".docx":
        return word_text(path)
    if kind in TEXT_TYPES:
        with open(path, "rb") as file:
            start = file.read(1024)
        utf16 = start.startswith((b"\xff\xfe", b"\xfe\xff"))
        if b"\0" in start and not utf16:
            return None  # no text at all: a game's textures are called .tex too
        with open(path, encoding="utf-16" if utf16 else "utf-8", errors="replace") as file:
            return file.read(max_chars + 1)
    return None


def file_parts(path: Path) -> list[tuple[str, str]] | None:
    """The whole text (within the index limits) as (where, text) parts: one per page for a
    PDF, a single part for other files. None for a type that can't be read as text."""
    if path.suffix.lower() == ".pdf":
        return [(f"page {number}", text)
                for number, text in enumerate(pdf_pages(path, INDEX_PDF_PAGES), start=1)]
    text = file_text(path, INDEX_MAX_CHARS)
    return None if text is None else [("", text[:INDEX_MAX_CHARS])]


def split_passages(parts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Cut the parts into passages of about PASSAGE_CHARS, at paragraph ends where possible.
    Each passage keeps where it is: its page, or "part 3 of 40" for files without pages."""
    passages = []
    for where, text in parts:
        current = ""
        for paragraph in re.split(r"\n\s*\n|\n", text):
            if len(current) + len(paragraph) > PASSAGE_CHARS:
                passages.append((where, current))
                current = ""
            while len(paragraph) > PASSAGE_CHARS:
                passages.append((where, paragraph[:PASSAGE_CHARS]))
                paragraph = paragraph[PASSAGE_CHARS:]
            current += paragraph + "\n"
        if current.strip():
            passages.append((where, current))
    passages = [(where, text.strip()) for where, text in passages if text.strip()]
    if passages and not passages[0][0]:
        passages = [(f"part {number} of {len(passages)}", text)
                    for number, (_, text) in enumerate(passages, start=1)]
    return passages


def best_passages(passages: list[tuple[str, str]], question: str,
                  budget: int = MAX_CHARS) -> list[tuple[str, str]]:
    """The passages that match the question best (SQLite FTS5 ranking in a throwaway
    in-memory table), as many as fit in budget characters, in the file's order."""
    words = [word for word in re.findall(r"\w+", question) if len(word) >= 3]
    if not words:
        return []
    table = sqlite3.connect(":memory:")
    table.execute("CREATE VIRTUAL TABLE passages USING fts5(body, tokenize='porter unicode61')")
    table.executemany("INSERT INTO passages (rowid, body) VALUES (?, ?)",
                      [(number, text) for number, (_, text) in enumerate(passages)])
    ranked = table.execute("SELECT rowid FROM passages WHERE passages MATCH ? ORDER BY rank",
                           (" OR ".join(f'"{word}"' for word in words),)).fetchall()
    table.close()
    chosen, used = [], 0
    for (number,) in ranked:
        if used + len(passages[number][1]) > budget:
            break
        chosen.append(number)
        used += len(passages[number][1])
    return [passages[number] for number in sorted(chosen)]


def in_use(path: str) -> bool:
    """Another program has the file and lets nobody read it (Word does, with an open document)."""
    try:
        with open(path, "rb"):
            return False
    except OSError:
        return True


def update_index(store: sqlite3.Connection, folders: list[Path], stop: threading.Event,
                 voice_busy: threading.Event | None = None) -> int:
    """Bring the text index in line with the disk: forget files that are gone, read files
    that are new or changed. Returns how many files it read. One that is in use keeps the words it
    had and is read next time. Runs in a thread; a short pause after each file leaves the processor
    to the voice."""
    def stopping() -> bool:
        while voice_busy and voice_busy.is_set():
            if stop.wait(0.1):
                return True
        return stop.is_set()

    on_disk = {}
    for folder in folders:
        for entry in walk(folder, float("inf")):
            if stopping():
                return 0
            if os.path.splitext(entry.name)[1].lower() not in INDEX_TYPES:
                continue
            try:
                info = entry.stat()
            except OSError:
                continue
            if info.st_size <= INDEX_MAX_BYTES:
                on_disk[entry.path] = info.st_mtime
    if stopping():
        return 0
    known = dict(store.execute("SELECT path, changed FROM indexed").fetchall())
    gone = known.keys() - on_disk.keys()
    new = {path: changed for path, changed in on_disk.items()
           if known.get(path) != changed and not (path in known and in_use(path))}
    if not gone and not new:
        return 0
    # Looked up once: SQLite has no index on `path` here, so each search for one file reads all texts.
    rows = {}
    for number, path in store.execute("SELECT rowid, path FROM texts").fetchall():
        rows.setdefault(path, []).append((number,))
    for path in gone:
        if stopping():
            return 0
        store.execute("DELETE FROM indexed WHERE path = ?", (path,))
        store.executemany("DELETE FROM texts WHERE rowid = ?", rows.get(path, []))
    read = 0
    for path, changed in new.items():
        if stopping():
            break
        try:
            text = file_text(Path(path), INDEX_MAX_CHARS, INDEX_PDF_PAGES) or ""
        except OSError:
            if path in known:
                continue
            text, changed = "", changed - 1  # by its name for now; the other time makes it new again
        except Exception:  # noqa: BLE001  a broken file is indexed by name only
            text = ""
        body = f"{os.path.basename(path)}\n{text[:INDEX_MAX_CHARS]}"
        store.executemany("DELETE FROM texts WHERE rowid = ?", rows.get(path, []))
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


def jpeg_of(path: Path) -> bytes:
    with Image.open(path) as picture:
        return to_jpeg(picture)


class FilesPlugin(BasePlugin):
    """Read-only tools: find, search_text, read, look, open. All stay inside the user's chosen
    folders, and the files they gave to Jarvis themselves."""

    async def setup(self):
        self.given: list[Path] = []
        self.lent: dict[int, set[Path]] = {}  # job number -> files the user dropped on that job
        self.stop_lending = self.ctx.bus.subscribe("lend_file", self.lend)
        self.ctx.store.executescript(INDEX_TABLES)
        self.stop = threading.Event()
        self.voice_busy = threading.Event()
        self.unsubscribe = self.ctx.bus.subscribe("engine", self.on_engine)
        self.index_ready = bool(self.ctx.store.execute("SELECT 1 FROM indexed LIMIT 1").fetchone())
        self.indexer: asyncio.Task | None = None
        if self.ctx.settings.get("search_inside"):
            self.indexer = asyncio.create_task(self.keep_index())

    async def on_engine(self, event: dict):
        if event.get("type") == "status":
            if event["value"] in ("listening", "thinking", "speaking"):
                self.voice_busy.set()
            else:
                self.voice_busy.clear()

    async def teardown(self):
        self.stop_lending()
        if self.unsubscribe:
            self.unsubscribe()
            self.unsubscribe = None
        await self.stop_index()

    async def stop_index(self):
        self.stop.set()
        if self.indexer:
            self.indexer.cancel()
            await asyncio.gather(self.indexer, return_exceptions=True)
            self.indexer = None

    async def on_settings_changed(self, key: str, value):
        if key != "search_inside":
            return
        if value and not self.indexer:
            self.stop.clear()
            self.indexer = asyncio.create_task(self.keep_index())
        elif not value and self.indexer:
            await self.stop_index()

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
        worker = asyncio.create_task(
            asyncio.to_thread(update_index, self.ctx.store, self.folders(), self.stop, self.voice_busy))
        try:
            read = await asyncio.shield(worker)
        except asyncio.CancelledError:
            # Cancelling an asyncio task cannot stop a thread using the plugin database.
            self.stop.set()
            await worker
            raise
        self.index_ready = not self.stop.is_set()
        return read

    def newest(self, count: int) -> list[tuple[str, float]]:
        """The indexed files changed last, as (path, modified time), for the window."""
        return self.ctx.store.execute(
            "SELECT path, changed FROM indexed ORDER BY changed DESC LIMIT ?", (count,)).fetchall()

    async def lend(self, wanted: dict):
        """The user dropped a file on a background job: that job may read it, no other one may.
        Fills in "problem": what is wrong, or ""."""
        given = list(self.given)
        wanted["problem"] = self.give(wanted["path"]) or ""
        if not wanted["problem"]:
            self.lent.setdefault(wanted["job"], set()).add(self.given[-1])
        self.given = given

    def give(self, path: str) -> str | None:
        """The user dropped this file on the window: it may be read now. Returns what is wrong
        with it, or None."""
        try:
            real = Path(path).resolve(strict=True)
        except OSError:
            return "I can't find that file."
        if not real.is_file():
            return "Drop a file, not a folder."
        kind = real.suffix.lower()
        if kind not in TEXT_TYPES | PICTURE_TYPES | {".pdf", ".docx"}:
            return CANT_READ.format(kind=kind or "such")
        self.given = [*(old for old in self.given if old != real), real][-MAX_GIVEN:]
        return None

    def take_back(self, path: str | None = None):
        """Let go of one given file, or of all."""
        self.given = [old for old in self.given if path and str(old) != path]

    def given_files(self) -> list[dict]:
        return [{"path": str(path), "name": path.name,
                 "picture": path.suffix.lower() in PICTURE_TYPES} for path in self.given]

    def prompt_context(self) -> str:
        if not self.given:
            return ""
        return "\n".join([
            ("Files the user just dropped on the window. \"This\", \"this file\" or \"it\" means the "
            "last one. Read a document with files__read, look at a picture with files__look, before "
            "you answer about it:"), *(str(path) for path in self.given)])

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
        scope = worker_scope.get()
        temporary = real in (self.given if scope is None else self.lent.get(scope.get("job"), ()))
        inside = temporary or any(real.is_relative_to(folder.resolve()) for folder in self.folders())
        return real if inside and real.is_file() else None

    def intents(self) -> list[Intent]:
        return [Intent(patterns=[LOOK_FOR + KIND + r"(?: (?:called|named|about|with|on|for) (?:my |the )?(?P<words>.+?))?" + SINCE,
                                 LOOK_FOR + r"(?P<words>.+?) " + KIND + SINCE],
                       handler=self.find_intent, examples=["Find the PDF about taxes", "Where is my thesis document?"])]

    async def find_intent(self, match: IntentMatch) -> str | None:
        """By name first, then by words inside. Nothing found: Claude tries with other words."""
        said = (match.groups.get("words") or "").lower()
        words = [word for word in re.findall(r"\w+", said) if word not in ("the", "my", "a", "of")]
        if not words and not match.groups.get("when"):
            return None
        kinds = KINDS[match.groups["kind"].lower()]
        days = WHEN.get((match.groups.get("when") or "").lower())
        since = time.time() - days * 86400 if days else 0.0
        found = await asyncio.to_thread(find_files, self.folders(), words, "", since)
        paths = [Path(path) for score, _, _, path in found if score == len(words) and (not kinds or path.lower().endswith(kinds))]
        if not paths and words and self.ctx.settings.get("search_inside"):
            paths = [Path(path) for path, changed, _ in search_index(self.ctx.store, said)
                     if changed >= since and self.allowed(path) and (not kinds or path.lower().endswith(kinds))]
        if not paths:
            return None
        await self.show_found(paths)
        return f"I found it: {paths[0].stem}." if len(paths) == 1 else f"I found {len(paths)}. The best match is {paths[0].stem}."

    async def show_found(self, paths: list[Path]):
        """Buttons in the window to open them (bus topic "found_files")."""
        files = []
        for path in paths[:SHOWN_FILES]:
            try:
                files.append({"name": path.name, "folder": path.parent.name, "path": str(path), "changed": path.stat().st_mtime})
            except OSError:
                continue
        await self.ctx.bus.publish("found_files", files)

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
                 description="The text inside a file found with find or search_text (text "
                             f"files, PDF, Word .docx). Without question: the first {MAX_CHARS} "
                             "characters, to summarize it. With question: the passages of the "
                             "whole file that best match it, each marked with its page or "
                             "part, so you can answer and say where it says so. To compare "
                             "files, read each one with the same question.",
                 input_schema={"type": "object", "required": ["path"], "properties": {
                     "path": {"type": "string", "description": "Full path, from find"},
                     "question": {"type": "string",
                                  "description": "What to look for, in the document's words: "
                                                 "\"notice period termination\""}}},
                 handler=self.read),
            Tool(name="look",
                 description="Look at a picture file (photo, screenshot, scanned page) found with "
                             "find or dropped by the user, to say what is on it or read it.",
                 input_schema=path_schema,
                 handler=self.look),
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
        if worker_scope.get() is None and not args.get("background"):
            await self.show_found([Path(path) for _, _, _, path in found])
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
        if args.get("question", "").strip():
            return await self.read_for(path, args["question"])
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

    async def read_for(self, path: Path, question: str) -> ToolResult:
        """The passages of the whole file that answer the question; a short file whole."""
        try:
            parts = await asyncio.to_thread(file_parts, path)
        except Exception as error:  # noqa: BLE001
            return ToolResult(f"Couldn't read {path.name}: {error}", is_error=True)
        if parts is None:
            return ToolResult(f"{path.suffix or 'This type of'} files can't be read as text. "
                              "Offer to open it instead.", is_error=True)
        passages = split_passages(parts)
        if not passages:
            return ToolResult(f"{path.name} has no readable text (maybe it is scanned pages).")
        if sum(len(text) for _, text in passages) <= MAX_CHARS:
            chosen, note = passages, "[The whole file]"
        else:
            chosen = best_passages(passages, question)
            note = (f"[The {len(chosen)} passages of {len(passages)} that best match "
                    f"\"{question}\"]")
            if not chosen:
                chosen = passages[:MAX_CHARS // PASSAGE_CHARS]
                note = "[No passage matches those words; this is the beginning. Try other words.]"
        lines = [f"{path.name}, {note}"] + [f"--- {where} ---\n{text}" for where, text in chosen]
        return ToolResult("\n".join(lines), untrusted=True)

    async def look(self, args: dict) -> ToolResult:
        path = self.allowed(args["path"])
        if not path or path.suffix.lower() not in PICTURE_TYPES:
            return ToolResult("No such picture in the folders Jarvis may search.", is_error=True)
        try:
            jpeg = await asyncio.to_thread(jpeg_of, path)
        except Exception as error:  # noqa: BLE001
            return ToolResult(f"Couldn't open {path.name}: {error}", is_error=True)
        return ToolResult(f"The picture {path.name} follows.", image=jpeg)

    async def open(self, args: dict) -> ToolResult:
        path = self.allowed(args["path"])
        if not path:
            return ToolResult("No such file in the folders Jarvis may search.", is_error=True)
        if path.suffix.lower() not in OPEN_TYPES:
            return ToolResult(f"Jarvis doesn't open {path.suffix or 'this type of'} files "
                              "(only documents and media, never programs or scripts).",
                              is_error=True)
        if not await open_file(path):
            return ToolResult(f"Windows is still opening {path.name}.")
        return ToolResult(f"Opened {path.name}.")

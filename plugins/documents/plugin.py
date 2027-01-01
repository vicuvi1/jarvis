"""Makes new files: PDF, Word, Excel, PowerPoint, charts and drawings (makers.py writes them).

Every file is new: it goes into the Jarvis folder in Documents (or the folder in settings),
with a number added when the name is taken, so nothing the user has is ever changed or
replaced. That is why the tools are "safe". The file opens when it is ready.

Working on a file together (lines.py): Claude can only suggest a change (suggest_change). It is
kept in table suggestions and the window shows it in the file as old and new words; the file
changes when the user clicks Keep, or edits a line themselves (work_on, only from the window).
"""
import asyncio
import ctypes
import hashlib
import re
import time
from pathlib import Path

from core.open_file import open_file
from core.plugin import BasePlugin, Tool, ToolResult
from core.receipts import receipt
from plugins.documents import lines, makers

MAX_NAME = 80
MAX_TEXT = 200_000
MAX_CELLS = 100_000
MAX_SLIDES = 60
MAX_SVG = 300_000
MAX_SUGGESTIONS = 30
UNDO_KEPT = 20
DOCUMENT_CONTENT = (
    "The document in simple Markdown: # headings, paragraphs, - bullet lists, 1. numbered "
    "lists, tables as | a | b | lines (the first row is the header), **bold**. "
    "No title line: the title is added at the top.")


def documents_folder() -> Path:
    """Windows' own Documents folder, which OneDrive may have moved."""
    buffer = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer) == 0 and buffer.value:
        return Path(buffer.value)
    return Path.home() / "Documents"


def file_name(title: str) -> str:
    """A title as a Windows file name: no \\ / : * ? " < > |, not empty, not too long."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)
    name = re.sub(r"\s+", " ", name).strip(" .")[:MAX_NAME].strip(" .")
    return name or "Jarvis"


def has_words(text: str, title: str) -> bool:
    """Every word of the title is in the text (PDF text can come back with other spacing)."""
    found = set(re.findall(r"\w+", text.lower()))
    return all(word in found for word in re.findall(r"\w+", title.lower()))


def check_file(path: Path, title: str) -> str:
    """Reopen a written file with the matching reader. Returns what is wrong, or ""."""
    kind = path.suffix.lower()
    if kind == ".pdf":
        from pypdf import PdfReader
        pages = PdfReader(str(path)).pages
        text = "".join(page.extract_text() or "" for page in pages[:2])
        # Segoe UI can't draw every script (Japanese); such words can't be read back.
        title = "".join(letter if letter < "\u2e80" else " " for letter in title)
        return "" if pages and has_words(text, title) else "the PDF has no pages or no title"
    if kind == ".docx":
        from docx import Document
        text = "\n".join(paragraph.text for paragraph in Document(str(path)).paragraphs)
        return "" if text.strip() and has_words(text, title) else "the Word file has no title"
    if kind == ".xlsx":
        from openpyxl import load_workbook
        book = load_workbook(str(path), read_only=True)
        sheets = len(book.sheetnames)
        book.close()
        return "" if sheets else "the workbook has no sheets"
    if kind == ".pptx":
        from pptx import Presentation
        deck = Presentation(str(path))
        text = " ".join(shape.text_frame.text for slide in deck.slides for shape in slide.shapes
                        if shape.has_text_frame)
        return "" if len(deck.slides) and has_words(text, title) else "the slides have no title"
    if kind == ".png":
        from PIL import Image
        with Image.open(path) as picture:
            picture.verify()
        return ""
    if kind == ".svg":
        import xml.etree.ElementTree as ET
        root = ET.parse(path).getroot()
        return "" if root.tag.endswith("svg") else "the drawing is not an SVG picture"
    return "unknown file type"


def free_path(folder: Path, title: str, extension: str) -> Path:
    """folder/title.ext, or "title (2).ext" and so on when that name is taken."""
    name = file_name(title)
    path = folder / f"{name}{extension}"
    number = 2
    while path.exists():
        path = folder / f"{name} ({number}){extension}"
        number += 1
    return path


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DocumentsPlugin(BasePlugin):
    """Tools that write a new file and open it, and the changes suggested in one of them."""

    async def setup(self):
        self.before = {}  # file -> [(its bytes before a change, the hash after it)], for Undo
        self.ctx.store.execute("CREATE TABLE IF NOT EXISTS suggestions (id INTEGER PRIMARY KEY, path TEXT, "
                               "old TEXT, new TEXT, why TEXT, ts REAL)")

    def folder(self) -> Path:
        chosen = (self.ctx.settings.get("folder") or "").strip().strip('"')
        return Path(chosen) if chosen else documents_folder() / "Jarvis"

    def tools(self) -> list[Tool]:
        title = {"type": "string", "description": "Also the file name."}
        return [
            Tool(name="make_pdf",
                 description="Make a PDF document (a list, a report, a letter, a summary). "
                             "Write the whole content yourself. Also for \"open a PDF and write my name in "
                             "it\": when no file that exists is named, make a new one and don't ask which.",
                 input_schema={"type": "object",
                               "properties": {"title": title,
                                              "content": {"type": "string",
                                                          "description": DOCUMENT_CONTENT}},
                               "required": ["title", "content"]},
                 handler=self.make_pdf),
            Tool(name="make_word",
                 description="Make a Word document (.docx) the user can edit further.",
                 input_schema={"type": "object",
                               "properties": {"title": title,
                                              "content": {"type": "string",
                                                          "description": DOCUMENT_CONTENT}},
                               "required": ["title", "content"]},
                 handler=self.make_word),
            Tool(name="make_excel",
                 description="Make an Excel workbook (.xlsx): tables, budgets, lists to sort "
                             "and filter. Put numbers as numbers. Totals may use simple "
                             "formulas like =SUM(B2:B9).",
                 input_schema={"type": "object",
                               "properties": {
                                   "title": title,
                                   "sheets": {"type": "array", "items": {
                                       "type": "object",
                                       "properties": {
                                           "name": {"type": "string"},
                                           "rows": {"type": "array",
                                                    "description": "First row is the header.",
                                                    "items": {"type": "array", "items": {
                                                        "type": ["string", "number", "null"]}}}},
                                       "required": ["rows"]}}},
                               "required": ["title", "sheets"]},
                 handler=self.make_excel),
            Tool(name="make_slides",
                 description="Make a PowerPoint presentation (.pptx): a title slide, then one "
                             "slide per item with a title and a few short points.",
                 input_schema={"type": "object",
                               "properties": {
                                   "title": title,
                                   "slides": {"type": "array", "items": {
                                       "type": "object",
                                       "properties": {"title": {"type": "string"},
                                                      "points": {"type": "array",
                                                                 "items": {"type": "string"}}},
                                       "required": ["title"]}}},
                               "required": ["title", "slides"]},
                 handler=self.make_slides),
            Tool(name="make_chart",
                 description="Make a chart picture (.png): bar, line or pie.",
                 input_schema={"type": "object",
                               "properties": {
                                   "title": title,
                                   "kind": {"type": "string", "enum": ["bar", "line", "pie"]},
                                   "labels": {"type": "array", "items": {"type": "string"},
                                              "description": "One per bar, point or slice."},
                                   "series": {"type": "array", "items": {
                                       "type": "object",
                                       "properties": {"name": {"type": "string"},
                                                      "values": {"type": "array",
                                                                 "items": {"type": "number"}}},
                                       "required": ["values"]},
                                              "description": "Each with one value per label. "
                                                             "A pie uses only the first."}},
                               "required": ["title", "kind", "labels", "series"]},
                 handler=self.make_chart),
            Tool(name="make_drawing",
                 description="Make a picture you draw yourself as SVG code (.svg): a logo, "
                             "an icon, a diagram, a poster, a simple illustration. It opens in "
                             "the browser. Not for photos.",
                 input_schema={"type": "object",
                               "properties": {"title": title,
                                              "svg": {"type": "string",
                                                      "description": "A whole <svg> element "
                                                                     "with a viewBox."}},
                               "required": ["title", "svg"]},
                 handler=self.make_drawing),
            Tool(name="read_lines",
                 description="Read a Word, Markdown or text file you made before, line by line, "
                             "to change something in it with suggest_change.",
                 input_schema={"type": "object",
                               "properties": {"file": {"type": "string", "description": "Its name, like Plan.docx."}},
                               "required": ["file"]},
                 handler=self.read_lines),
            Tool(name="suggest_change",
                 description="Change lines in a Word, Markdown or text file you made before, instead of "
                             "making a new file. The file stays as it is: the user sees the old and "
                             "the new words in it and clicks Keep or Undo. Read it with read_lines first.",
                 input_schema={"type": "object",
                               "properties": {
                                   "file": {"type": "string"},
                                   "changes": {"type": "array", "items": {
                                       "type": "object",
                                       "properties": {
                                           "old": {"type": "string", "description": "The whole line, exactly as read."},
                                           "new": {"type": "string", "description": "The new line. Several lines add "
                                                                                    "lines after it, empty takes it out."},
                                           "why": {"type": "string", "description": "The reason in a few words."}},
                                       "required": ["old", "new"]}}},
                               "required": ["file", "changes"]},
                 handler=self.suggest_change),
        ]

    def named(self, name) -> Path | None:
        """One of the files in the folder by its name; never a path."""
        folder, wanted = self.folder(), Path(str(name)).name.lower()
        if not folder.is_dir():
            return None
        return next((path for path in folder.iterdir() if path.name.lower() == wanted and path.is_file()
                     and not path.is_symlink() and path.suffix.lower() in lines.EDITABLE), None)

    async def read_lines(self, args: dict) -> ToolResult:
        path = self.named(args["file"])
        if not path:
            return ToolResult(f"There is no Word or text file called {args['file']} in {self.folder()}.", is_error=True)
        try:
            found = await asyncio.to_thread(lines.read, path)
        except Exception as error:  # noqa: BLE001
            return ToolResult(f"Couldn't read {path.name}: {error}", is_error=True)
        text = "\n".join(line["text"] for line in found)[:MAX_TEXT]
        return ToolResult(text or "No text.", untrusted=True, empty=not text)

    async def suggest_change(self, args: dict) -> ToolResult:
        path = self.named(args["file"])
        if not path:
            return ToolResult(f"There is no Word or text file called {args['file']} in {self.folder()}.", is_error=True)
        try:
            there = {line["text"] for line in await asyncio.to_thread(lines.read, path) if line["kind"] != "fixed"}
        except Exception as error:  # noqa: BLE001
            return ToolResult(f"Couldn't read {path.name}: {error}", is_error=True)
        changes = [(str(one["old"]).strip(), str(one["new"]).strip(), str(one.get("why", ""))[:200])
                   for one in args["changes"][:MAX_SUGGESTIONS]]
        missing = [old for old, _, _ in changes if old not in there]
        if missing or not changes:
            return ToolResult("Nothing was suggested. These lines aren't in the file word for word: "
                              + "; ".join(missing), is_error=True)
        db = self.ctx.store
        for old, new, why in changes:
            db.execute("DELETE FROM suggestions WHERE path=? AND old=?", (str(path), old))
            db.execute("INSERT INTO suggestions (path, old, new, why, ts) VALUES (?, ?, ?, ?, ?)",
                       (str(path), old, new, why, time.time()))
        count = f"{len(changes)} change{'s' if len(changes) != 1 else ''}"
        return ToolResult(f"{count} suggested in {path.name}. The file itself is unchanged: the user sees "
                          "them in the file and keeps or undoes each one.",
                          receipt=receipt("change_suggested", str(path), f"{count} to check in {path.name}", True))

    def look(self, path: Path) -> dict:
        """The file for the window: its lines and the suggestions that still fit."""
        found = lines.read(path)
        db, changes = self.ctx.store, []
        for number, old, new, why in db.execute("SELECT id, old, new, why FROM suggestions WHERE path=? ORDER BY id",
                                                (str(path),)).fetchall():
            line = next((at for at, one in enumerate(found) if one["text"] == old and one["kind"] != "fixed"), None)
            if line is None:  # you changed that line yourself since then
                db.execute("DELETE FROM suggestions WHERE id=?", (number,))
            else:
                changes.append({"id": number, "line": line, "old": old, "new": new, "why": why})
        undo = self.before.get(path)
        return {"kind": "lines", "lines": found, "changes": changes,
                "can_undo": bool(undo) and undo[-1][1] == file_hash(path)}

    def work_on(self, path: Path, action: str, *args) -> str:
        """What the user does with a file in the window. The click is their yes. Returns what went wrong."""
        db = self.ctx.store
        waiting = db.execute("SELECT id, old, new FROM suggestions WHERE path=? ORDER BY id", (str(path),)).fetchall()
        try:
            if action == "write":
                near, old, new = args
                self.keep_before(path, lambda: lines.change(path, str(old), str(new)[:MAX_TEXT], int(near)))
            elif action in ("keep", "keep_all"):
                for number, old, new in waiting:
                    if action == "keep_all" or number == args[0]:
                        self.keep_before(path, lambda old=old, new=new: lines.change(path, old, new))
                        db.execute("DELETE FROM suggestions WHERE id=?", (number,))
            elif action == "undo":
                db.execute("DELETE FROM suggestions WHERE path=? AND id=?", (str(path), args[0]))
            elif action == "undo_all":
                db.execute("DELETE FROM suggestions WHERE path=?", (str(path),))
            elif action == "take_back" and self.before.get(path):
                saved, after = self.before[path][-1]
                if file_hash(path) != after:
                    return "The file changed since then, so I left it alone."
                lines.replace_file(path, lambda target: target.write_bytes(saved))
                self.before[path].pop()
        except lines.Moved:
            return "That line has changed since then, so I left the file alone."
        except PermissionError:
            return f"{path.name} is open in another app. Close it there and try again."
        except OSError as error:
            return f"Couldn't save {path.name}: {error.strerror or error}"
        return ""

    def keep_before(self, path: Path, change):
        saved = path.read_bytes()
        change()
        self.before[path] = [*self.before.get(path, []), (saved, file_hash(path))][-UNDO_KEPT:]

    async def save(self, title: str, extension: str, write) -> ToolResult:
        """Find a free name, write a temporary file on a worker thread, reopen it to check it,
        then give it its real name and open it. A file that fails is deleted."""
        folder = self.folder()
        temporary = None
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = free_path(folder, title, extension)
            temporary = path.with_name(f"{path.stem}.tmp{extension}")
            detail = await asyncio.to_thread(write, temporary)
            if not temporary.stat().st_size:
                return ToolResult("The saved document is empty.", is_error=True)
            problem = await asyncio.to_thread(check_file, temporary, str(title))
            if problem:
                return ToolResult(f"Couldn't make the file: {problem}.", is_error=True)
            temporary.rename(path)
            temporary = None
            size = path.stat().st_size
        except (ValueError, KeyError, TypeError, IndexError) as error:
            return ToolResult(f"Couldn't make the file: {error}", is_error=True)
        except OSError as error:
            return ToolResult(f"Couldn't save the file in {folder}: {error.strerror or error}",
                              is_error=True)
        except Exception as error:  # noqa: BLE001
            return ToolResult(f"Couldn't check the file: {error}", is_error=True)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        opened = ""
        if self.ctx.settings.get("open_when_done"):
            try:
                opened = " and opened it" if await open_file(path) else ". Windows is still opening it"
            except OSError:
                opened = ", but Windows couldn't open it"
        await self.ctx.bus.publish("made_file", {"path": str(path)})
        return ToolResult(f"Saved {path.name}{detail or ''} in {folder}{opened}.",
                          receipt=receipt("file_written", str(path), f"{path.name} ({size} bytes)",
                                          True))

    async def make_pdf(self, args: dict) -> ToolResult:
        content = str(args.get("content", ""))[:MAX_TEXT]

        def write(path):
            pages = makers.write_pdf(path, str(args["title"]), content)
            return f" ({pages} page{'s' if pages != 1 else ''})"
        return await self.save(args["title"], ".pdf", write)

    async def make_word(self, args: dict) -> ToolResult:
        content = str(args.get("content", ""))[:MAX_TEXT]
        return await self.save(args["title"], ".docx",
                               lambda path: makers.write_word(path, str(args["title"]), content))

    async def make_excel(self, args: dict) -> ToolResult:
        sheets = args.get("sheets") or []
        cells = sum(len(row) for sheet in sheets for row in sheet.get("rows") or [])
        if not cells:
            return ToolResult("Couldn't make the file: the sheets have no rows.", is_error=True)
        if cells > MAX_CELLS:
            return ToolResult(f"Couldn't make the file: more than {MAX_CELLS} cells.",
                              is_error=True)
        return await self.save(args["title"], ".xlsx",
                               lambda path: makers.write_excel(path, sheets))

    async def make_slides(self, args: dict) -> ToolResult:
        slides = (args.get("slides") or [])[:MAX_SLIDES]
        return await self.save(args["title"], ".pptx",
                               lambda path: makers.write_slides(path, str(args["title"]), slides))

    async def make_chart(self, args: dict) -> ToolResult:
        labels, series = args.get("labels") or [], args.get("series") or []
        if not labels or not series or any(len(line.get("values") or []) != len(labels)
                                           for line in series):
            return ToolResult("Couldn't make the chart: every series needs one value per label.",
                              is_error=True)
        kind = args.get("kind") if args.get("kind") in ("bar", "line", "pie") else "bar"
        return await self.save(args["title"], ".png", lambda path: makers.write_chart(
            path, str(args["title"]), kind, labels, series))

    async def make_drawing(self, args: dict) -> ToolResult:
        svg = str(args.get("svg", ""))
        if len(svg) > MAX_SVG:
            return ToolResult("Couldn't make the drawing: it is too big.", is_error=True)
        try:
            clean = makers.clean_svg(svg)
        except ValueError as error:
            return ToolResult(f"Couldn't make the drawing: {error}", is_error=True)
        return await self.save(args["title"], ".svg",
                               lambda path: path.write_text(clean, encoding="utf-8"))

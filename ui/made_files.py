"""The files Jarvis made (documents, pictures, videos), for the "My things" page: the list, and a
small preview of one. The page only ever gets and gives ids, never a path."""
import base64
import csv
import hashlib
import io
from itertools import islice
from pathlib import Path

from plugins.documents.plugin import documents_folder
from plugins.files.plugin import file_text

SHOWN = 12
VIDEO_TYPES = {".mp4": "video/mp4", ".webm": "video/webm", ".m4v": "video/mp4"}
LARGEST_VIDEO_BYTES = 15_000_000
PICTURE_TYPES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
TEXT_TYPES = {".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md", ".csv"}
LARGEST_DOCUMENT_BYTES = 20_000_000
LARGEST_DRAWING_BYTES = 1_000_000
PREVIEW_SIDE = 560
PREVIEW_CHARS = 600
PAGE_CHARS = 20_000
TABLE_ROWS = 200
TABLE_COLUMNS = 20


def video_url(path: Path) -> str | None:
    """A short video as a data: URL the page can play, or None when it is too big or of a kind
    the window can't play."""
    kind = VIDEO_TYPES.get(path.suffix.lower())
    if not kind or path.stat().st_size > LARGEST_VIDEO_BYTES:
        return None
    return f"data:{kind};base64," + base64.b64encode(path.read_bytes()).decode()


def preview_url(path: Path, longest: int = 1400) -> str:
    """A picture as a small JPEG data: URL, light enough to send to the page."""
    from PIL import Image

    with Image.open(path) as picture:
        picture.thumbnail((longest, longest))
        out = io.BytesIO()
        picture.convert("RGB").save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def file_id(path: Path) -> str:
    return hashlib.sha256(str(path).encode()).hexdigest()[:16]


def made_folders(documents) -> list[Path]:
    """Where Jarvis puts new files: Documents\\Jarvis, and the folder in the documents settings."""
    folders = [documents_folder() / "Jarvis"]
    if documents and documents.folder() not in folders:
        folders.append(documents.folder())
    return folders


def newest(folders: list[Path], count: int | None = SHOWN) -> list[Path]:
    """The newest files of the kinds Jarvis makes, directly in these folders (count=None: all)."""
    kinds = PICTURE_TYPES | TEXT_TYPES | set(VIDEO_TYPES)
    found = []
    for folder in folders:
        if folder.is_dir():
            found += [(path.stat().st_mtime, path) for path in folder.iterdir()
                      if path.suffix.lower() in kinds and ".tmp." not in path.name
                      and path.is_file() and not path.is_symlink()]
    return [path for _, path in sorted(found, reverse=True)[:count]]


def excel_text(path: Path) -> str:
    """The first rows of the first sheet. A formula has no result until Excel opened the file."""
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True)
    try:
        rows = islice(book.worksheets[0].iter_rows(values_only=True), 12)
        return "\n".join(" · ".join(str(value) for value in row
                                    if value is not None and not str(value).startswith("="))
                         for row in rows)
    finally:
        book.close()


def excel_rows(path: Path) -> list[list[str]]:
    """The first sheet as a table of words, for the panel of a task. Formulas show as they are."""
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True)
    try:
        rows = islice(book.worksheets[0].iter_rows(values_only=True, max_col=TABLE_COLUMNS), TABLE_ROWS)
        return [["" if value is None else str(value) for value in row] for row in rows]
    finally:
        book.close()


def csv_rows(path: Path) -> list[list[str]]:
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as file:
        return [row[:TABLE_COLUMNS] for row in islice(csv.reader(file), TABLE_ROWS)]


def slides_text(path: Path) -> str:
    from pptx import Presentation

    return "\n".join(shape.text_frame.text for slide in islice(Presentation(str(path)).slides, 3)
                     for shape in slide.shapes if shape.has_text_frame)


def preview(path: Path, chars: int = PREVIEW_CHARS) -> dict:
    """What the page shows next to the file's name: {"kind": "picture" | "video", "src"},
    {"kind": "text", "text"}, or {} when there is nothing to show."""
    kind, size = path.suffix.lower(), path.stat().st_size
    if kind in VIDEO_TYPES:
        src = video_url(path)
        return {"kind": "video", "src": src} if src else {}
    if kind == ".svg":  # Inside an <img> a drawing can't run scripts or load anything.
        if size > LARGEST_DRAWING_BYTES:
            return {}
        return {"kind": "picture", "src": "data:image/svg+xml;base64,"
                + base64.b64encode(path.read_bytes()).decode()}
    if kind in PICTURE_TYPES:
        return {"kind": "picture", "src": preview_url(path, PREVIEW_SIDE)}
    if size > LARGEST_DOCUMENT_BYTES:
        return {}
    if kind == ".xlsx":
        text = excel_text(path)
    elif kind == ".pptx":
        text = slides_text(path)
    else:
        text = file_text(path, chars, max_pages=1 if chars == PREVIEW_CHARS else 20) or ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    text = "\n".join(lines)[:chars]
    return {"kind": "text", "text": text} if text else {}

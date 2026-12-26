"""A Word, Markdown or text file as lines you can point at, for working on it together.

read() gives every line with its kind. change() swaps one line for another, only when the old words
are still there, and writes the whole file again (a temporary file, then a rename), so a crash
never leaves half a file. A line may become several (one per row) or none (empty).
"""
import copy
import os
import re
from pathlib import Path

EDITABLE = {".docx", ".md", ".txt"}
LARGEST_BYTES = 10_000_000
MARKS = re.compile(r"\s*(#{1,6}\s+|[-*•]\s+|)")


class Moved(Exception):
    """The line isn't in the file any more."""


def read(path: Path) -> list[dict]:
    """[{"kind": "h1" | "h2" | "p" | "li" | "fixed", "text"}]; "fixed" can only be read."""
    if path.stat().st_size > LARGEST_BYTES:
        raise ValueError("the file is too big to show")
    if path.suffix.lower() == ".docx":
        return [{"kind": kind, "text": text} for kind, text, _ in word_lines(open_word(path))]
    return [{"kind": kind, "text": text} for kind, _, text, _ in text_lines(read_text(path))]


def change(path: Path, old: str, new: str, near: int = 0):
    """Swap one line; near: which one, when the same words stand there more than once."""
    new_lines = [line.strip() for line in new.split("\n") if line.strip()]
    if path.suffix.lower() == ".docx":
        document = open_word(path)
        lines = word_lines(document)
        paragraph = lines[find([(kind, text) for kind, text, _ in lines], old, near)][2]
        for extra in reversed(new_lines[1:]):
            twin = copy.deepcopy(paragraph)
            paragraph._p.addnext(twin._p)
            write_words(twin, extra)
        if new_lines:
            write_words(paragraph, new_lines[0])
        else:
            paragraph._p.getparent().remove(paragraph._p)
        replace_file(path, document.save)
        return
    whole = read_text(path)
    lines = text_lines(whole)
    _, mark, _, at = lines[find([(kind, text) for kind, _, text, _ in lines], old, near)]
    rows = whole.split("\n")
    end = "\r" if rows[at].endswith("\r") else ""
    rows[at:at + 1] = [mark + line + end for line in new_lines]
    replace_file(path, lambda target: target.write_text("\n".join(rows), encoding="utf-8", newline=""))


def find(lines: list[tuple[str, str]], old: str, near: int) -> int:
    places = [at for at, (kind, text) in enumerate(lines) if text == old.strip() and kind != "fixed"]
    if not places:
        raise Moved
    return min(places, key=lambda at: abs(at - near))


def replace_file(path: Path, write):
    temporary = path.with_name(f"{path.stem}.tmp{path.suffix}")
    try:
        write(temporary)
        read(temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_text(path: Path) -> str:
    with open(path, encoding="utf-8", newline="") as file:
        return file.read()


def text_lines(whole: str) -> list[tuple[str, str, str, int]]:
    """(kind, the "# " or "- " before it, its words, its row) of every line with words."""
    found = []
    for at, row in enumerate(whole.split("\n")):
        mark = MARKS.match(row).group(0)
        words = row[len(mark):].strip()
        if words:
            sign = mark.strip()
            kind = "h1" if sign == "#" else "h2" if sign.startswith("#") else "li" if sign else "p"
            found.append((kind, mark, words, at))
    return found


def open_word(path: Path):
    from docx import Document

    return Document(str(path))


def word_lines(document) -> list[tuple]:
    """(kind, words, paragraph) of every paragraph with words; a table's rows can only be read."""
    from docx.table import Table

    found = []
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            found += [("fixed", " | ".join(cell.text.strip() for cell in row.cells), None) for row in block.rows]
        elif block.text.strip():
            found.append((word_kind(block), block.text.strip(), block))
    return found


def word_kind(paragraph) -> str:
    if "".join(run.text for run in paragraph.runs) != paragraph.text:
        return "fixed"  # a link or a field, which a change would break
    style = (paragraph.style.name or "").lower() if paragraph.style else ""
    if style in ("title", "heading 1"):
        return "h1"
    return "h2" if style.startswith("heading") else "li" if style.startswith("list") else "p"


def write_words(paragraph, new: str):
    """Change only the words that differ, so bold words around them stay bold."""
    old = paragraph.text
    new = old[:len(old) - len(old.lstrip())] + new
    start = len(os.path.commonprefix([old, new]))
    same_end = len(os.path.commonprefix([old[start:][::-1], new[start:][::-1]]))
    stop, words = len(old) - same_end, new[start:len(new) - same_end]
    place = 0
    for run in paragraph.runs:
        text = run.text
        first, last = place, place + len(text)
        place = last
        before, after = text[:max(0, start - first)], text[max(0, stop - first):]
        if first <= start <= last and words is not None:
            run.text, words = before + words + after, None
        elif first < stop and last > start:
            run.text = before + after

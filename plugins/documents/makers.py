"""One function per kind of file. Each gets the content Claude wrote and a path to write.

Documents (PDF, Word) take simple Markdown: # headings, paragraphs, - or 1. lists, | tables |
and **bold**. parse_blocks turns it into blocks, and each writer draws those blocks its own way.
"""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

FONT_DIR = Path(r"C:\Windows\Fonts")
FONTS = [("segoeui.ttf", "segoeuib.ttf"), ("arial.ttf", "arialbd.ttf")]
TABLE_LINE = re.compile(r"^\s*\|(.*)\|\s*$")
TABLE_RULE = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")
BULLET = re.compile(r"^\s*[-*•]\s+(.*)$")
NUMBERED = re.compile(r"^\s*(\d{1,3})[.)]\s+(.*)$")
HEADING = re.compile(r"^(#{1,4})\s+(.*)$")
BOLD = re.compile(r"\*\*(.+?)\*\*")
SAFE_FORMULA = re.compile(
    r"^=(?:(?:SUM|AVERAGE|MIN|MAX|COUNT|COUNTA|ROUND|ABS|MEDIAN|PRODUCT|IF)\(|"
    r"[A-Z]{1,3}\$?\d{1,7}|[\d.:$+\-*/(),<>= ])++$")  # "++": never tries another way to read it
# Not a phone number or code with a zero in front; Excel keeps only 15 digits.
NUMBER = re.compile(r"^-?(?!0\d)(?=\D*(?:\d\D?){1,15}$)\d+(?:\.\d+)?$")
SVG_NS = "http://www.w3.org/2000/svg"
XLINK = "{http://www.w3.org/1999/xlink}href"
SVG_NOT_ALLOWED = {"script", "foreignObject", "iframe", "embed", "object", "audio", "video"}


def parse_blocks(text: str) -> list[tuple]:
    """Markdown -> [("h", level, text), ("p", text), ("ul", items), ("ol", items, first number),
    ("table", rows)]. Anything else is a paragraph."""
    blocks: list[tuple] = []
    paragraph: list[str] = []
    rule_seen = False

    def end_paragraph():
        if paragraph:
            blocks.append(("p", " ".join(paragraph)))
            paragraph.clear()

    for line in text.replace("\r\n", "\n").split("\n"):
        heading, bullet, numbered = HEADING.match(line), BULLET.match(line), NUMBERED.match(line)
        table = TABLE_LINE.match(line)
        if not line.strip() or line.strip() == "---":
            end_paragraph()
        elif heading:
            end_paragraph()
            blocks.append(("h", len(heading.group(1)), heading.group(2).strip()))
        elif table:
            end_paragraph()
            cells = [cell.strip() for cell in table.group(1).split("|")]
            in_table = blocks and blocks[-1][0] == "table"
            if TABLE_RULE.match(line) and not (in_table and rule_seen):
                rule_seen = True  # only the line under the header; a later "| - | - |" is data
                continue
            if in_table:
                blocks[-1][1].append(cells)
            else:
                blocks.append(("table", [cells]))
                rule_seen = False
        elif bullet or numbered:
            end_paragraph()
            kind, item = ("ul", bullet.group(1)) if bullet else ("ol", numbered.group(2))
            if blocks and blocks[-1][0] == kind:
                blocks[-1][1].append(item.strip())
            elif bullet:
                blocks.append((kind, [item.strip()]))
            else:
                blocks.append((kind, [item.strip()], int(numbered.group(1))))
        else:
            paragraph.append(line.strip())
    end_paragraph()
    return blocks


def bold_parts(text: str) -> list[tuple[str, bool]]:
    """ "a **b** c" -> [("a ", False), ("b", True), (" c", False)]"""
    parts, last = [], 0
    for match in BOLD.finditer(text):
        parts.append((text[last:match.start()], False))
        parts.append((match.group(1), True))
        last = match.end()
    parts.append((text[last:], False))
    return [part for part in parts if part[0]]


def even_rows(rows: list[list]) -> list[list]:
    width = max(len(row) for row in rows)
    return [list(row) + [""] * (width - len(row)) for row in rows]


def write_pdf(path: Path, title: str, content: str) -> int:
    """Returns the number of pages."""
    from fpdf import FPDF
    from fpdf.fonts import FontFace

    pdf = FPDF()
    pdf.set_margins(20, 20, 20)
    pdf.set_auto_page_break(True, 20)
    regular, bold = next(((FONT_DIR / r, FONT_DIR / b) for r, b in FONTS
                          if (FONT_DIR / r).exists() and (FONT_DIR / b).exists()), (None, None))
    if regular:
        pdf.add_font("body", "", str(regular))
        pdf.add_font("body", "B", str(bold))
        font = "body"
    else:
        font = "helvetica"
        title = title.encode("latin-1", "replace").decode("latin-1")
        content = content.encode("latin-1", "replace").decode("latin-1")

    def write_text(text: str):
        """One paragraph; only **bold** is markup (fpdf2 would also read __, -- and ~~)."""
        for part, strong in bold_parts(text):
            pdf.set_font(font, "B" if strong else "", 11)
            pdf.write(6, part)
        pdf.set_font(font, "", 11)
        pdf.ln(6)

    pdf.add_page()
    pdf.set_font(font, "B", 20)
    pdf.multi_cell(0, 10, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    for block in parse_blocks(content):
        if block[0] == "h":
            pdf.ln(3)
            pdf.set_font(font, "B", {1: 16, 2: 14}.get(block[1], 12))
            pdf.multi_cell(0, 8, block[2], new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1)
        elif block[0] == "p":
            write_text(block[1])
            pdf.ln(3)
        elif block[0] in ("ul", "ol"):
            pdf.set_font(font, "", 11)
            for number, item in enumerate(block[1], start=block[2] if block[0] == "ol" else 1):
                mark = "•" if block[0] == "ul" and regular else ("-" if block[0] == "ul" else f"{number}.")
                pdf.set_x(26)
                pdf.cell(7, 6, mark)
                pdf.set_left_margin(33)
                write_text(item)
                pdf.set_left_margin(20)
            pdf.ln(3)
        elif block[0] == "table":
            pdf.set_font(font, "", 10)
            with pdf.table(headings_style=FontFace(emphasis="BOLD", fill_color=(230, 236, 245)),
                           line_height=6) as table:
                for row in even_rows(block[1]):
                    cells = table.row()
                    for cell in row:
                        cells.cell(BOLD.sub(r"\1", cell))
            pdf.ln(4)
    pdf.output(str(path))
    return pdf.page_no()


def write_word(path: Path, title: str, content: str):
    from docx import Document

    document = Document()
    document.add_heading(title, 0)

    def add_text(paragraph, text: str):
        for part, bold in bold_parts(text):
            paragraph.add_run(part).bold = bold

    for block in parse_blocks(content):
        if block[0] == "h":
            document.add_heading(block[2], min(block[1], 4))
        elif block[0] == "p":
            add_text(document.add_paragraph(), block[1])
        elif block[0] in ("ul", "ol"):
            for number, item in enumerate(block[1], start=block[2] if block[0] == "ol" else 1):
                if block[0] == "ol" and block[2] > 1:  # Word's own list would start at 1 or go on
                    add_text(document.add_paragraph(style="List"), f"{number}. {item}")
                else:
                    add_text(document.add_paragraph(
                        style="List Bullet" if block[0] == "ul" else "List Number"), item)
        elif block[0] == "table":
            rows = even_rows(block[1])
            table = document.add_table(rows=len(rows), cols=len(rows[0]), style="Table Grid")
            for r, row in enumerate(rows):
                for c, cell in enumerate(row):
                    paragraph = table.cell(r, c).paragraphs[0]
                    add_text(paragraph, cell)
                    if r == 0:
                        for run in paragraph.runs:
                            run.bold = True
    document.save(str(path))


def cell_value(value) -> tuple[object, bool]:
    """(what goes in the cell, whether it must stay text). Numbers stay numbers, so Excel can
    add them up. A formula is kept only when it is plain arithmetic on cells (=SUM(B2:B9));
    any other text starting with = stays text, so a formula copied from a web page can't
    fetch or run anything."""
    if isinstance(value, (int, float)) or value is None:
        return value, False
    text = str(value).strip()
    if NUMBER.match(text):
        return (float(text) if "." in text else int(text)), False
    if text.startswith("="):
        return (text.upper(), False) if SAFE_FORMULA.match(text.upper()) else (text, True)
    return text, False


def write_excel(path: Path, sheets: list[dict]):
    """sheets: [{"name": "Expenses", "rows": [["Item", "Cost"], ["Rent", 900]]}]. The first
    row is the header."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    book = Workbook()
    book.remove(book.active)
    for number, sheet in enumerate(sheets, start=1):
        name = re.sub(r"[\[\]:*?/\\]", " ", str(sheet.get("name") or f"Sheet {number}"))[:31]
        page = book.create_sheet(name.strip() or f"Sheet {number}")
        for r, row in enumerate(sheet.get("rows") or [], start=1):
            for c, value in enumerate(row, start=1):
                value, text_only = cell_value(value)
                cell = page.cell(r, c, value)
                if text_only:
                    cell.data_type = "s"
        for cell in page[1]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="DCE6F1")
        page.freeze_panes = "A2"
        for column in page.columns:
            longest = max((len(str(cell.value)) for cell in column if cell.value is not None),
                          default=8)
            page.column_dimensions[column[0].column_letter].width = min(max(longest + 2, 8), 60)
    book.save(str(path))


def write_slides(path: Path, title: str, slides: list[dict]):
    """slides: [{"title": "...", "points": ["...", "..."]}], after a title slide."""
    from pptx import Presentation

    deck = Presentation()
    first = deck.slides.add_slide(deck.slide_layouts[0])
    first.shapes.title.text = title
    first.placeholders[1].text = ""
    for slide in slides:
        page = deck.slides.add_slide(deck.slide_layouts[1])
        page.shapes.title.text = str(slide.get("title", ""))
        text = page.placeholders[1].text_frame
        points = [str(point) for point in slide.get("points") or []]
        text.text = points[0] if points else ""
        for point in points[1:]:
            text.add_paragraph().text = point
    deck.save(str(path))


def write_chart(path: Path, title: str, kind: str, labels: list, series: list[dict]):
    """A bar, line or pie chart as a PNG picture. series: [{"name": "2025", "values": [..]}];
    a pie uses only the first series."""
    from matplotlib.figure import Figure

    figure = Figure(figsize=(10, 6), dpi=150)
    axes = figure.add_subplot()
    labels = [str(label) for label in labels]
    if kind == "pie":
        axes.pie([float(v) for v in series[0]["values"]], labels=labels, autopct="%1.0f%%",
                 startangle=90, counterclock=False)
        axes.axis("equal")
    else:
        width = 0.8 / len(series)
        for number, line in enumerate(series):
            values = [float(v) for v in line["values"]]
            if kind == "line":
                axes.plot(labels, values, marker="o", label=line.get("name", ""))
            else:
                places = [i - 0.4 + width * (number + 0.5) for i in range(len(labels))]
                axes.bar(places, values, width, label=line.get("name", ""))
        if kind != "line":
            axes.set_xticks(range(len(labels)), labels)
        axes.grid(axis="y", alpha=0.3)
        axes.spines[["top", "right"]].set_visible(False)
        if len(series) > 1 or series[0].get("name"):
            axes.legend(frameon=False)
    axes.set_title(title, fontsize=15, pad=14)
    figure.tight_layout()
    figure.savefig(str(path))


def loads_outside(css: str) -> bool:
    """Whether a style (or attribute) could fetch something: a url( that isn't a part of the
    drawing itself (#name), an @import, or an escape that could spell one."""
    css = re.sub(r"\s", "", css.lower())
    return "\\" in css or "@import" in css or bool(re.search(r"url\((?![\"']?#)", css))


def clean_svg(svg: str) -> str:
    """Claude's drawing, without anything that could run or load something when the picture is
    opened in a browser: no scripts, no event handlers, no outside links. Raises ValueError
    when it isn't an SVG picture."""
    if "<!DOCTYPE" in svg.upper() or "<!ENTITY" in svg.upper():
        raise ValueError("The drawing may not contain DOCTYPE or ENTITY lines.")
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    try:
        root = ET.fromstring(svg.strip())
    except ET.ParseError as error:
        raise ValueError(f"The drawing isn't valid SVG: {error}") from None
    if root.tag.split("}")[-1] != "svg":
        raise ValueError("The drawing must start with an <svg> element.")
    if "}" not in root.tag:
        root.set("xmlns", SVG_NS)
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag.split("}")[-1] in SVG_NOT_ALLOWED:
                parent.remove(child)
    for element in root.iter():
        for name in list(element.attrib):
            value = element.attrib[name].strip().lower()
            plain = name.split("}")[-1].lower()
            if plain.startswith("on") or (name == XLINK or plain == "href") and not (
                    value.startswith(("#", "data:image/"))) or loads_outside(value) or "javascript:" in value:
                del element.attrib[name]
    for parent in list(root.iter()):
        for child in list(parent):
            if child.tag.split("}")[-1] == "style" and loads_outside("".join(child.itertext())):
                parent.remove(child)
    return ET.tostring(root, encoding="unicode")

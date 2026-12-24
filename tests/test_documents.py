import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pypdf import PdfReader

from plugins.documents import makers
from plugins.documents.plugin import file_name, free_path
from tests.test_first_plugins import jarvis  # noqa: F401

LIST = """Some of the most famous people in history.

## Scientists
- **Albert Einstein**: relativity
- Marie Curie: radioactivity

## By century
| Name | Century |
|---|---|
| Leonardo da Vinci | 15th |
| Ada Lovelace | 19th |

1. First
2. Second
"""


@pytest.fixture
async def documents(jarvis, tmp_path):  # noqa: F811
    """The documents plugin saving into a temporary folder, without opening anything."""
    await jarvis.manager.update_setting("documents", "folder", str(tmp_path))
    await jarvis.manager.update_setting("documents", "open_when_done", False)
    return jarvis.manager.plugins["documents"].plugin


def test_markdown_becomes_blocks():
    assert makers.parse_blocks(LIST) == [
        ("p", "Some of the most famous people in history."),
        ("h", 2, "Scientists"),
        ("ul", ["**Albert Einstein**: relativity", "Marie Curie: radioactivity"]),
        ("h", 2, "By century"),
        ("table", [["Name", "Century"], ["Leonardo da Vinci", "15th"], ["Ada Lovelace", "19th"]]),
        ("ol", ["First", "Second"], 1),
    ]
    assert makers.bold_parts("a **b** c") == [("a ", False), ("b", True), (" c", False)]


def test_names_are_safe_and_nothing_is_replaced(tmp_path):
    assert file_name('Q3: "budget" / plan?') == "Q3 budget plan"
    assert file_name("...") == "Jarvis"
    (tmp_path / "List.pdf").write_text("mine")
    assert free_path(tmp_path, "List", ".pdf").name == "List (2).pdf"


async def test_all_tools_are_safe_and_only_make_new_files(documents, jarvis):  # noqa: F811
    tools = {name: tool for name, (_, tool) in jarvis.manager.tools().items()
             if name.startswith("documents__")}
    assert sorted(tools) == ["documents__make_chart", "documents__make_drawing",
                             "documents__make_excel", "documents__make_pdf",
                             "documents__make_slides", "documents__make_word", "documents__read_lines",
                             "documents__suggest_change"]
    assert all(tool.risk == "safe" for tool in tools.values())


async def test_pdf(documents, tmp_path):
    result = await documents.make_pdf({"title": "Famous people", "content": LIST + "Zoë — ✓"})
    assert not result.is_error and "Famous people.pdf (1 page)" in result.content
    text = PdfReader(tmp_path / "Famous people.pdf").pages[0].extract_text()
    assert "Famous people" in text and "Albert Einstein" in text and "Ada Lovelace" in text
    assert "Zoë" in text
    again = await documents.make_pdf({"title": "Famous people", "content": "Other"})
    assert "Famous people (2).pdf" in again.content


async def test_word(documents, tmp_path):
    assert not (await documents.make_word({"title": "Famous people", "content": LIST})).is_error
    document = Document(tmp_path / "Famous people.docx")
    texts = [paragraph.text for paragraph in document.paragraphs]
    assert texts[0] == "Famous people" and "Albert Einstein: relativity" in texts
    bold = [run.text for p in document.paragraphs for run in p.runs if run.bold]
    assert "Albert Einstein" in bold
    assert document.tables[0].cell(2, 0).text == "Ada Lovelace"


async def test_excel_keeps_numbers_and_only_simple_formulas(documents, tmp_path):
    rows = [["Item", "Cost"], ["Rent", 900], ["Food", "250.5"], ["Total", "=sum(B2:B3)"],
            ["Trap", '=WEBSERVICE("http://x")'], ["Text", "1,000"]]
    result = await documents.make_excel({"title": "Budget", "sheets": [
        {"name": "May: costs", "rows": rows}]})
    assert not result.is_error
    sheet = load_workbook(tmp_path / "Budget.xlsx")["May  costs"]
    assert [sheet["B2"].value, sheet["B3"].value, sheet["B4"].value] == [900, 250.5, "=SUM(B2:B3)"]
    assert sheet["B5"].data_type == "s" and sheet["B6"].value == "1,000"
    assert sheet["A1"].font.bold and sheet.freeze_panes == "A2"
    assert (await documents.make_excel({"title": "Empty", "sheets": []})).is_error


async def test_slides(documents, tmp_path):
    result = await documents.make_slides({"title": "Great minds", "slides": [
        {"title": "Einstein", "points": ["Relativity", "Nobel prize 1921"]},
        {"title": "Curie"}]})
    assert not result.is_error
    deck = Presentation(tmp_path / "Great minds.pptx")
    assert len(deck.slides) == 3
    assert "Nobel prize 1921" in deck.slides[1].placeholders[1].text_frame.text


@pytest.mark.windows_only
async def test_charts(documents, tmp_path):
    for kind in ("bar", "line", "pie"):
        result = await documents.make_chart({
            "title": f"Sales {kind}", "kind": kind, "labels": ["Jan", "Feb", "Mar"],
            "series": [{"name": "2025", "values": [3, 5, 4]}, {"name": "2026", "values": [4, 6, 7]}]})
        assert not result.is_error
        assert (tmp_path / f"Sales {kind}.png").read_bytes()[:4] == b"\x89PNG"
    wrong = await documents.make_chart({"title": "x", "kind": "bar", "labels": ["a", "b"],
                                        "series": [{"values": [1]}]})
    assert wrong.is_error and "one value per label" in wrong.content


async def test_drawings_cannot_run_or_load_anything(documents, tmp_path):
    svg = ('<svg viewBox="0 0 10 10" onload="alert(1)"><script>alert(2)</script>'
           '<style>@import url(http://evil.test/x.css);</style>'
           '<a href="javascript:alert(3)"><circle r="4" fill="url(#g)" onclick="x()"/></a>'
           '<image href="https://evil.test/track.png"/><foreignObject><p>x</p></foreignObject>'
           '<rect width="2" height="2" style="fill:url(https://evil.test/a)"/></svg>')
    result = await documents.make_drawing({"title": "Logo", "svg": svg})
    assert not result.is_error
    saved = (tmp_path / "Logo.svg").read_text(encoding="utf-8")
    for bad in ("alert", "script", "evil.test", "onclick", "foreignObject", "@import"):
        assert bad not in saved
    assert 'fill="url(#g)"' in saved and "<circle" in saved
    assert (await documents.make_drawing({"title": "x", "svg": "<p>hi</p>"})).is_error
    entity = '<!DOCTYPE svg [<!ENTITY a "b">]><svg/>'
    assert (await documents.make_drawing({"title": "x", "svg": entity})).is_error

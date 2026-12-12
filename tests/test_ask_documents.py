import sys
import time

from tests.test_first_plugins import jarvis, my_files  # noqa: F401  pytest fixtures

FILLER = "The parties agree to cooperate in good faith on every matter in this agreement. "


def long_contract() -> str:
    """About 60,000 characters of filler with two passages that matter, far from the start."""
    paragraphs = [FILLER * 10 for _ in range(70)]
    paragraphs[40] = ("Termination. Either party may end this contract with a notice period of "
                      "three months, given in writing.")
    paragraphs[65] = "Payment. The monthly fee is 120 euros, due on the first day of the month."
    return "\n\n".join(paragraphs)


async def test_a_question_brings_the_matching_passages_of_a_long_file(my_files):  # noqa: F811
    contract = my_files.folder / "Rental contract.txt"
    contract.write_text(long_contract())
    plain = await my_files.run("files__read", {"path": str(contract)})
    assert "notice period" not in plain.content

    started = time.perf_counter()
    found = await my_files.run("files__read", {"path": str(contract),
                                                "question": "notice period termination"})
    seconds = time.perf_counter() - started
    assert found.untrusted and not found.is_error and seconds < 1
    assert "three months" in found.content and "--- part " in found.content
    assert found.content.startswith("Rental contract.txt, [The ")
    assert len(found.content) < 8500

    fee = await my_files.run("files__read", {"path": str(contract), "question": "monthly fee"})
    assert "120 euros" in fee.content.split("--- part ")[1]


async def test_a_short_file_comes_whole_and_unknown_words_give_the_beginning(my_files):  # noqa: F811
    short = await my_files.run("files__read", {"path": str(my_files.folder / "Contract.docx"),
                                               "question": "notice"})
    assert "[The whole file]" in short.content and "30 days" in short.content

    contract = my_files.folder / "Rental contract.txt"
    contract.write_text(long_contract())
    nothing = await my_files.run("files__read", {"path": str(contract), "question": "zebra"})
    assert "No passage matches" in nothing.content and "--- part 1 of " in nothing.content
    outside = await my_files.run("files__read", {"path": str(my_files.outside), "question": "x"})
    assert outside.is_error


async def test_pdf_passages_say_their_page(my_files, monkeypatch):  # noqa: F811
    module = sys.modules["jarvis_plugin_files"]
    pages = [FILLER * 12 for _ in range(10)]
    pages[6] = "Offer B: full coverage costs 45 euros a month with a 200 euro deductible."
    monkeypatch.setattr(module, "pdf_pages", lambda path, max_pages: pages[:max_pages])
    offer = my_files.folder / "Insurance offer B.pdf"
    offer.write_bytes(b"%PDF")
    found = await my_files.run("files__read", {"path": str(offer), "question": "deductible"})
    assert "--- page 7 ---\nOffer B: full coverage" in found.content


def test_passages_are_cut_at_paragraphs_and_long_ones_are_split():
    from plugins.files.plugin import PASSAGE_CHARS, split_passages

    passages = split_passages([("", "short one\n\nshort two\n\n" + "y" * 3000)])
    assert passages[0] == ("part 1 of 4", "short one\nshort two")
    assert [len(text) for _, text in passages[1:]] == [PASSAGE_CHARS, PASSAGE_CHARS, 600]
    assert split_passages([("page 1", "  "), ("page 2", "hello")]) == [("page 2", "hello")]

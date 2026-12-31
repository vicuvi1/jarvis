"""What only shows when the parts meet: an older Jarvis that used the same index in between, a Romanian yes to
an English question, and sums that are read out."""
import pytest

from brain.confirm import is_yes
from core import knowledge
from core.db import open_shared
from voice.delivery import for_the_voice


def test_the_index_is_right_after_an_older_jarvis_put_a_document_in_anothers_place(tmp_path):
    """Going back to the version before for a while: it takes the newest document out of the word index and
    puts another one in the same row, so the number of rows and the last row are what they were."""
    index = open_shared(tmp_path / "knowledge.db")

    def sync(**notes):
        knowledge.upsert_documents(index, [knowledge.Document(f"note:{name}", "note", "title", words)
                                           for name, words in notes.items()], replace_sources={"note"})

    sync(one="lemon", two="harbour")
    index.execute("DELETE FROM knowledge_fts WHERE doc_id = 'note:two'")
    index.execute("DELETE FROM knowledge_docs WHERE doc_id = 'note:two'")
    index.execute("INSERT INTO knowledge_docs (doc_id, source, title, body, folded) VALUES ('note:three', 'note', 't', 'giraffe', 'giraffe')")
    index.execute("INSERT INTO knowledge_fts (doc_id, source, title, body, folded) VALUES ('note:three', 'note', 't', 'giraffe', 'giraffe')")
    sync(one="lemon", three="tiger")
    assert sorted(index.execute("SELECT doc_id, body FROM knowledge_fts")) == [("note:one", "lemon"), ("note:three", "tiger")]
    index.close()


@pytest.mark.parametrize("text", ["da, pornește", "Da, pornește-le.", "sigur, porneste-o"])
def test_a_romanian_switch_on_never_switches_off(text):
    assert is_yes(text, "Turn the sound back on?") and is_yes(text, "Start the timer?")
    assert not is_yes(text, "Turn off the lights?") and not is_yes(text, "Turn the heating off?")


@pytest.mark.parametrize("written, said", [
    ("2*3 is 6.", "2*3 is 6."), ("2**8 is 256.", "2**8 is 256."), ("**Total:** 5*4 = **20**", "Total: 5*4 = 20"),
    ("*7* of **12**, or **3**.", "7 of 12, or 3."),
])
def test_a_star_between_numbers_is_no_sign_for_bold(written, said):
    assert for_the_voice(written) == said

"""Working in the talk log's table: the real page with the real TalkPage and database behind it."""
import json
import time

import pytest

from core import mistakes, talk_log
from core.db import add_reviewed
from core.turns import recording_path, save_recording
from tests.desktop_page import chromium, open_page
from tests.test_desktop_app import make_app
from tests.test_talk_log import SOUND, add

playwright_api = pytest.importorskip("playwright.sync_api")
NOW = time.time()


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as playwright:
        browser = chromium(playwright)
        yield browser
        browser.close()


class Log:
    """The talk log, open in the window. ids: the turns, newest first (as in the table)."""

    def __init__(self, browser, app, said, **size):
        self.app, self.db = app, app.db
        self.ids = [add(app.db, text, reply, **{"ago": (len(said) - place) * 300, **more})
                    for place, (text, reply, more) in enumerate(said)][::-1]
        self.page, self.errors = open_page(browser, **{"width": 1440, "height": 900} | size)
        self.page.set_default_timeout(8000)
        self.page.expose_function("realApi", self.call)
        self.page.evaluate("""() => {
          const rest = window.pywebview.api;
          window.pywebview.api = new Proxy({}, {get: (_, name) => name === "then" ? undefined
            : name === "talk" ? (...args) => window.realApi(args) : rest[name]});
        }""")
        self.page.keyboard.press("Control+l")
        self.page.wait_for_function("document.activeElement.id === 'turns'")

    def call(self, args):
        return json.loads(json.dumps(self.app.talk.do(*args)))

    def row(self, place: int):
        """Read it with text_content: inner_text is empty until the browser has drawn a new row."""
        return self.page.locator(f'.talk-row[data-turn="{self.ids[place]}"]')

    def note(self) -> str:
        return self.page.locator("#talk-note").inner_text()

    def says(self, text: str):
        """Waits until the line above the table says this."""
        self.page.wait_for_function("text => document.getElementById('talk-note').textContent.includes(text)", arg=text)

    def keys(self, *keys):
        for key in keys:
            self.page.keyboard.press(key)

    def value(self, column: str, place: int):
        return self.db.execute(f"SELECT {column} FROM turns WHERE id = ?", (self.ids[place],)).fetchone()[0]


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = make_app(tmp_path, monkeypatch)
    app.recordings = tmp_path / "recordings"
    return app


@pytest.fixture
def log(browser, app):
    logs = []

    def start(*said, **size):
        said = [one if isinstance(one, tuple) else (one, "Done.") for one in said]
        logs.append(Log(browser, app, [(*one, {}) if len(one) == 2 else one for one in said], **size))
        return logs[-1]
    yield start
    for one in logs:
        assert not one.errors
        one.page.context.close()


# Fixing the words

def test_a_half_typed_fix_is_kept_until_it_is_taught_or_thrown_away(log, app):
    log = log("Next song", ("Set a chimer for ten minutes", "I can't set a chimer."))
    log.keys("ArrowDown", "e")
    log.page.keyboard.type("Set a timer for ten minutes")
    log.row(1).click()
    log.says("Not saved yet: “Set a timer for ten minutes”")
    assert "Not saved:" in log.row(0).text_content()
    assert app.settings.get("corrections") == []

    log.row(0).click()
    field = log.page.locator("#talk-detail .teach input")
    assert field.input_value() == "Set a timer for ten minutes"
    log.keys("e", "Escape")
    assert "Not saved" not in log.row(0).text_content() and field.input_value() == "Set a chimer for ten minutes"

    log.keys("e")
    log.page.keyboard.type("Set a timer for ten minutes")
    log.page.click("#talk-find")
    assert log.page.evaluate("document.activeElement.id") == "talk-find"
    log.page.click("#talk-note button:has-text('Teach it')")
    log.says("Learned.")
    assert app.settings.get("corrections") == [{"heard": "a chimer", "meant": "a timer", "whole": False}]
    assert "Not saved" not in log.row(0).text_content()


def test_a_fix_that_cannot_be_learned_stays_open(log):
    log = log("Next song")
    log.keys("ArrowDown", "e", "Enter")
    log.says("That is what Jarvis heard.")
    assert log.row(0).locator(".you input").is_visible()


def test_a_note_is_saved_when_the_log_closes(log):
    log = log("Next song")
    log.keys("ArrowDown", "n")
    log.page.keyboard.type("the other one")
    log.keys("Control+l")
    assert log.page.locator("#talk-log").is_hidden()
    log.page.wait_for_timeout(100)
    assert log.value("note", 0) == "the other one"


# Selecting from the keyboard

def picked(log) -> list[int]:
    return log.page.evaluate("[...talkPicked]")


def test_ctrl_a_selects_every_turn_that_fits_also_those_not_loaded_yet(log):
    log = log(*["Next song"] * 130, *["Volume to 30"] * 5)
    log.page.fill("#talk-find", "song")
    log.page.wait_for_function("talkInfo.found === 130")
    log.keys("Escape")
    assert log.page.input_value("#talk-find") == "" and log.page.locator("#talk-log").is_visible()
    log.page.fill("#talk-find", "song")
    log.page.wait_for_function("talkInfo.found === 130")
    log.keys("ArrowDown", "Control+a")
    log.page.wait_for_function("document.getElementById('talk-sums').textContent.startsWith('130 selected · ')")
    assert log.page.locator(".talk-row.picked").count() == log.page.locator(".talk-row[data-turn]").count() < 130
    assert log.page.evaluate("String(getSelection())") == "", "the text of the page is not selected"
    log.page.click("#talk-protocol")
    log.says("Select at most 20 turns")


def test_ctrl_a_in_a_field_still_selects_its_text(log):
    log = log("Next song")
    log.page.fill("#talk-find", "next")
    log.keys("Control+a")
    log.page.keyboard.type("song")
    assert log.page.input_value("#talk-find") == "song" and picked(log) == []


def test_shift_and_the_arrows_select_a_range_that_can_shrink_again(log):
    log = log(*[f"Question {number}" for number in range(12)])
    log.keys("ArrowDown", "x", "ArrowDown", "ArrowDown", "Shift+ArrowDown", "Shift+ArrowDown")
    assert picked(log) == [log.ids[0], log.ids[2], log.ids[3], log.ids[4]]
    log.keys("Shift+ArrowUp")
    assert picked(log) == [log.ids[0], log.ids[2], log.ids[3]]
    log.keys("Shift+End")
    assert picked(log) == [log.ids[0], *log.ids[2:]]


def test_home_end_and_page_keys_move_the_chosen_row(log):
    log = log(*[f"Question {number}" for number in range(60)])
    chosen = lambda: log.ids.index(log.page.evaluate("talkChosen"))
    log.keys("End")
    assert chosen() == 0, "the first key starts at the top"
    log.keys("End")
    assert chosen() == 59
    log.keys("PageUp")
    assert 30 < chosen() < 50
    log.keys("Home")
    assert chosen() == 0


def test_esc_goes_back_one_step_at_a_time(log):
    log = log("Next song", "Volume to 30")
    log.keys("ArrowDown", "ArrowDown", "x", "n", "Escape")
    assert log.page.locator("#talk-picked").is_visible(), "first out of the note"
    log.keys("Escape")
    assert log.page.locator("#talk-picked").is_hidden() and log.page.locator("#talk-detail").is_visible()
    log.keys("Escape")
    assert log.page.locator("#talk-detail").is_hidden()
    log.keys("ArrowUp")
    assert log.page.evaluate("talkChosen") == log.ids[0], "the arrows go on from the same row"
    log.keys("Escape", "Escape")
    assert log.page.locator("#talk-log").is_hidden()


# Changing many rows together

def test_a_star_a_mark_and_a_note_go_on_every_selected_turn(log, app):
    log = log(*[f"Question {number}" for number in range(6)])
    talk_log.set_notes(app.db, {log.ids[1]: "too long"})
    log.keys("ArrowDown", "Shift+ArrowDown", "Shift+ArrowDown", "s")
    log.says("Starred 3 turns.")
    assert [log.value("starred", place) for place in range(4)] == [1, 1, 1, None]
    assert log.page.locator("#talk-flags button:has-text('Starred 3')").is_visible(), "the counts are fresh"
    log.keys("b")
    log.says("Marked 3 turns as bad.")
    log.keys("n")
    log.page.keyboard.type("should be shorter")
    log.keys("Enter")
    log.says("Added the note to 3 turns.")
    assert [log.value("note", place) for place in range(4)] == \
        ["should be shorter", "too long; should be shorter", "should be shorter", None]
    report = mistakes.report(app.db)
    assert "You marked it as bad: 3" in report and "Your note: 3" in report

    log.keys("s", "b")
    log.says("Took the mark off 3 turns.")
    assert [log.value("starred", place) for place in range(3)] == [log.value("rating", place) for place in range(3)] == [None] * 3
    assert len(picked(log)) == 3, "they stay selected for the next change"


def test_without_a_selection_only_the_chosen_turn_changes(log):
    log = log("Next song", "Volume to 30")
    log.keys("ArrowDown", "ArrowDown", "s", "g")
    log.page.wait_for_function("talkRows[1].rating === 1")
    assert [log.value("starred", 0), log.value("starred", 1), log.value("rating", 1)] == [None, 1, 1]


def test_changing_many_rows_keeps_the_place_in_the_list(log):
    log = log(*["Next song"] * 230)
    log.keys("ArrowDown", "End")
    log.page.wait_for_function("talkRows.length === 200")
    log.keys("End")
    log.page.wait_for_function("talkRows.length === 230")
    log.keys("End", "Shift+ArrowUp")
    before = log.page.evaluate("$('turns').scrollTop")
    log.keys("s")
    log.says("Starred 2 turns.")
    assert before > 3000 and abs(log.page.evaluate("$('turns').scrollTop") - before) < 40
    assert log.page.evaluate("talkRows.length") == 230


# Undo

def test_ctrl_z_takes_back_one_step_after_the_other(log, app):
    log = log("Next song", ("Set a chimer for ten minutes", "I can't set a chimer."))
    app.settings.set("corrections", [{"heard": "a chimer", "meant": "a chime", "whole": False}])
    log.keys("ArrowDown", "s", "b", "e")
    log.page.keyboard.type("Set a timer for ten minutes")
    log.keys("Enter")
    log.says("Learned.")
    log.keys("n")
    log.page.keyboard.type("set the timer")
    log.keys("Escape")
    log.says("Noted for the report.")
    assert "Your note" in mistakes.report(app.db)

    log.keys("Control+z")
    log.says("Took back the note on this turn.")
    assert log.value("note", 0) is None and "Your note" not in mistakes.report(app.db)
    log.keys("Control+z")
    log.says("Took back the correction “a chimer” → “a timer”.")
    assert app.settings.get("corrections") == [{"heard": "a chimer", "meant": "a chime", "whole": False}]
    log.keys("Control+z")
    log.says("Took back the mark on this turn.")
    assert log.value("rating", 0) is None and log.value("starred", 0) == 1
    log.keys("Control+z")
    log.says("Took back the star on this turn.")
    log.keys("Control+z")
    log.says("There is nothing to take back.")
    assert log.value("starred", 0) is None


def test_a_deleted_turn_comes_back_whole_within_a_minute(log, app, tmp_path):
    log = log("Next song", "My secret plan")
    gone = log.ids[0]
    save_recording(app.recordings, gone, SOUND, 16000)
    talk_log.set_notes(app.db, {gone: "about the plan"})
    before = app.db.execute("SELECT * FROM turns WHERE id = ?", (gone,)).fetchone()
    log.keys("ArrowDown")
    delete = log.page.locator("#talk-detail button:has-text('Delete')")
    delete.click()
    delete.click()
    log.says("Deleted the words and recordings of 1 turn.")
    assert log.value("text", 0) is None and not recording_path(app.recordings, gone).exists()
    assert b"secret plan" not in b"".join(file.read_bytes() for file in tmp_path.rglob("*.db*")), "the disk is clean at once"
    assert "secret" not in mistakes.report(app.db)

    log.page.click("#talk-note button:has-text('Undo')")
    log.says("Took back the deletion of this turn.")
    assert app.db.execute("SELECT * FROM turns WHERE id = ?", (gone,)).fetchone() == before
    assert recording_path(app.recordings, gone).exists() and "about the plan" in mistakes.report(app.db)
    assert "My secret plan" in log.row(0).text_content()


def test_undo_after_a_change_of_many_turns(log):
    log = log("Next song", "Volume to 30", "Open Notion")
    log.keys("ArrowDown", "s", "Shift+ArrowDown", "Shift+ArrowDown", "s")
    log.says("Starred 3 turns.")
    log.keys("Control+z")
    log.says("Took back the star on 3 turns.")
    assert [log.value("starred", place) for place in range(3)] == [1, None, None]


def test_deleted_words_leave_the_memory_and_never_come_back_after_a_bigger_deletion(app, monkeypatch):
    turn, other = add(app.db, "My secret plan"), add(app.db, "Next song")
    app.talk.do("star", [turn], True)
    app.talk.do("star", [other], True)
    app.talk.do("delete", [turn])
    assert app.talk.steps.steps[-1]["until"] - time.time() <= 60
    monkeypatch.setattr("core.talk_undo.time.time", lambda: NOW + 3600)
    app.talk.steps.drop_old()
    assert [step["ids"] for step in app.talk.steps.steps] == [[other]]
    plan = app.plan_deletion("talk_log_text")
    app.delete_saved("talk_log_text", plan["token"])
    assert app.talk.do("take_back") is None


def test_an_answer_that_is_still_growing_is_not_cut_by_an_undo(app):
    turn = add(app.db, "Tell me a story", "Once")
    app.talk.do("star", [turn], True)
    app.db.execute("UPDATE turns SET reply = 'Once upon a time' WHERE id = ?", (turn,))
    app.talk.do("take_back")
    assert app.db.execute("SELECT reply, starred FROM turns WHERE id = ?", (turn,)).fetchone() == ("Once upon a time", None)


# Typing in the cells

def test_notes_are_typed_down_the_column(log, app):
    log = log("Next song", "Volume to 30", "Open Notion")
    log.row(0).locator(".my-note").click()
    assert log.page.locator("#talk-detail").is_hidden(), "the details don't come between you and the column"
    log.page.keyboard.type("wrong song")
    log.keys("Enter")
    log.page.keyboard.type("too loud")
    log.keys("Enter")
    log.page.keyboard.type("never mind")
    log.keys("Escape")
    log.says("Noted for the report.")
    assert [log.value("note", place) for place in range(3)] == ["wrong song", "too loud", None]

    log.keys("n")
    log.page.keyboard.type("opened twice")
    log.page.click("#talk-find")
    log.page.wait_for_function("document.querySelectorAll('.my-note')[2].textContent === 'opened twice'")
    assert log.value("note", 2) == "opened twice", "clicking away saves it"
    assert log.page.evaluate("document.activeElement.id") == "talk-find"


def test_enter_without_typing_only_moves_on(log, app):
    log = log("Next song", "Volume to 30")
    talk_log.set_notes(app.db, {log.ids[0]: "wrong song"})
    log.page.evaluate("loadTalk()")
    log.page.wait_for_function("document.querySelector('.my-note').textContent === 'wrong song'")
    log.row(0).locator(".my-note").click()
    log.keys("Enter", "Shift+Enter", "Escape")
    assert app.talk.do("take_back") is None, "nothing was saved"
    assert log.value("note", 0) == "wrong song"


def test_stars_and_marks_are_clicked_in_the_row(log):
    log = log("Next song", "Volume to 30")
    log.row(1).locator("[data-mark=star]").click()
    log.row(1).locator("[data-mark=bad]").click()
    log.page.wait_for_function("document.querySelectorAll('.marks [aria-pressed=true]').length === 2")
    assert log.value("starred", 1) == 1 and log.value("rating", 1) == -1
    assert log.page.locator("#talk-detail").is_hidden()


def test_a_narrow_table_leaves_the_notes_to_the_details_unless_you_chose_the_columns(log, app):
    log = log(("Next song", "Skipped.", {"starred": 1}), width=1024, height=768)
    note = log.page.locator(".talk-row[data-turn] .my-note")
    log.row(0).locator(".signs:has-text('★')").wait_for()
    assert note.is_hidden()
    log.page.evaluate("talkLook.columns = ['time', 'you', 'note']; renderTalkTable()")
    assert note.is_visible()


# Open mistakes and reviewed ones

WRONG = {"error": "It broke"}


def test_the_mistakes_number_goes_down_as_you_review(log):
    log = log(*[(f"Question {number}", "No idea.", WRONG) for number in range(4)], "Next song")
    count = lambda: log.page.locator("[data-talk=mistakes] b").inner_text()
    assert count() == "4"
    log.page.fill("#talk-find", "song")
    log.page.wait_for_function("talkInfo.found === 1")
    assert count() == "4", "it is about the whole log, not about the filters"
    log.keys("Escape")
    log.page.click("#talk-flags button:has-text('Open mistakes 4')")
    log.page.wait_for_function("talkRows.length === 4")
    log.keys("ArrowDown", "r")
    log.says("The turn marked as reviewed. 3 still open.")
    assert log.page.evaluate("talkChosen") == log.ids[2], "on to the next one"
    log.keys("Shift+ArrowDown", "r")
    log.says("2 turns marked as reviewed. 1 still open.")
    assert count() == "1"
    log.keys("Control+z")
    log.says("Took back “reviewed” on 2 turns.")
    assert count() == "3"


def test_a_reviewed_turn_shows_it_and_can_be_opened_again(log, app):
    log = log(("Question", "No idea.", WRONG), "Next song")
    log.keys("ArrowDown", "r")
    log.says("Nothing went wrong there.")
    log.keys("ArrowDown", "r")
    log.says("0 still open.")
    assert "✓ Error" in log.row(1).text_content() and "Question" not in mistakes.report(app.db)
    log.page.click("#talk-detail button:has-text('Reviewed')")
    log.says("The turn open again.")
    assert "✓" not in log.row(1).text_content() and "Question" in mistakes.report(app.db)


def test_reviewing_everything_can_be_taken_back(log, app):
    log = log(("Question", "No idea.", WRONG))
    log.page.click("[data-talk=mistakes]")
    assert "1 turn may have gone wrong" in log.page.locator("#problem-summary").inner_text()
    log.page.click("#review-mistakes")
    log.page.wait_for_function("document.getElementById('problem-summary').textContent === 'Nothing open.'")
    log.page.click("#mistakes-note button")
    log.page.wait_for_function("document.getElementById('problem-summary').textContent.startsWith('1 turn')")
    log.page.click("#problem-kinds [role=button]")
    log.page.wait_for_selector(".talk-row[data-turn]")
    assert log.page.evaluate("talkQuery") == {"problem": ["Error"], "flags": ["open"]}


def test_a_new_note_opens_a_reviewed_turn_again(app):
    turn = add(app.db, "Question", "No idea.", ago=500, **WRONG)
    app.talk.do("reviewed", [turn])
    assert app.talk.do("page", {})["open"] == 0
    app.talk.do("note", [turn], "should know this")
    assert app.talk.do("page", {})["open"] == 1
    app.talk.do("take_back")
    assert app.talk.do("page", {})["open"] == 0


def test_turns_reviewed_before_this_was_kept_count_as_reviewed(app):
    done, half = (add(app.db, "Question", "No idea.", ago=500, **WRONG) for _ in range(2))
    app.db.executemany("INSERT INTO mistakes (turn_id, kind, detail, reviewed) VALUES (?, ?, 'x', ?)",
                       [(done, "Error", NOW), (half, "Error", NOW), (half, "Slow", None)])
    add_reviewed(app.db)
    assert app.db.execute("SELECT id FROM turns WHERE reviewed IS NOT NULL").fetchall() == [(done,)]


# Searching

def test_a_guessed_word_is_said_and_marked(log):
    log = log("Set a chimer for ten minutes", "Vremea în Brașov, vă rog")
    log.page.fill("#talk-find", "chimmer")
    log.page.wait_for_function("talkRows.length === 1")
    assert log.page.locator("#talk-instead").inner_text() == "Nothing says “chimmer”. Showing “chimer”."
    assert log.page.locator(".you mark").text_content() == "chimer"
    log.page.fill("#talk-find", "brasov")
    log.page.wait_for_function("document.querySelector('.you mark')?.textContent === 'Brașov'")
    assert log.page.locator("#talk-instead").inner_text() == ""


# Sorting

def test_a_click_on_a_title_sorts_turns_round_and_goes_back(log):
    log = log(("Slow one", "Done.", {"audio_ms": 3000}), ("Quick one", "Done.", {"audio_ms": 200}), ("Typed one", "Done.", {"audio_ms": None}))
    title, rows = log.page.locator("[data-sort=speed]"), log.page.locator(".talk-row[data-turn] .you")
    order = lambda text: log.page.wait_for_function("text => document.querySelector('.talk-row[data-turn] .you').textContent === text", arg=text)
    title.click()
    order("Slow one")
    assert rows.all_text_contents() == ["Slow one", "Quick one", "Typed one"]
    assert log.page.locator(".talk-day").count() == 0 and "," in log.row(2).locator(".time").text_content(), "each row says its day"
    title.click()
    order("Quick one")
    assert rows.all_text_contents() == ["Quick one", "Slow one", "Typed one"]
    assert log.page.locator("[role=columnheader][aria-sort=ascending]").inner_text() == "Speed ↑"
    title.click()
    order("Typed one")
    assert log.page.locator(".talk-day").count() == 1
    log.page.click("[data-sort=time]")
    order("Slow one")
    assert log.page.locator(".talk-day").count() == 1, "the oldest first still goes by days"


# The suggested next step

LATER = 5000  # seconds ago: the turn is settled


def test_a_accepts_h_hides_and_the_list_goes_on(log, app):
    log = log(("Question", "No idea.", {**WRONG, "ago": LATER}), (None, None, {"ago": LATER - 100}),
              ("Set a chimer for ten minutes", "I can't set a chimer.", {"ago": LATER - 1000}),
              ("Set a timer for ten minutes", "Timer set.", {"ago": LATER - 1020}))
    assert "Teach “a chimer” → “a timer”" in log.row(1).text_content()
    log.page.click("#talk-flags button:has-text('Open mistakes 3')")
    log.page.wait_for_function("talkRows.length === 3")
    log.keys("ArrowDown", "a")
    log.says("Learned: “a chimer” → “a timer”.")
    assert log.page.evaluate("talkChosen") == log.ids[2]
    log.keys("h")
    log.says("Suggestion hidden.")
    assert log.value("hint_off", 2) == 1 and log.value("reviewed", 2) is None
    log.keys("a")
    log.says("There is no suggestion here.")
    log.keys("ArrowDown", "a")
    log.page.keyboard.type("look it up")
    log.keys("Enter")
    log.says("Noted for the report.")
    assert log.value("note", 3) == "look it up" and "look it up" in mistakes.report(app.db)


def test_the_details_offer_it_too_when_the_table_is_narrow(log):
    log = log(("Question", "No idea.", {**WRONG, "ago": LATER}), width=1024, height=768)
    log.row(0).click()
    log.page.click("#talk-detail .step-accept")
    assert log.page.evaluate("document.activeElement.id") == "talk-turn-note"


def test_enter_goes_on_to_the_next_note_in_the_details_too(log):
    log = log("Next song", "Volume to 30", width=1024, height=768)
    log.keys("ArrowDown", "n")
    log.page.keyboard.type("wrong song")
    log.keys("Enter")
    log.page.keyboard.type("too loud")
    log.keys("Enter")
    log.page.wait_for_function("talkRows[1].note === 'too loud'")
    log.says("Noted for the report.")
    assert [log.value("note", place) for place in range(2)] == ["wrong song", "too loud"]


def test_a_bigger_deletion_also_empties_the_log_in_memory(app):
    add(app.db, "My secret plan")
    app.talk.do("page", {})
    plan = app.plan_deletion("talk_log_text")
    app.delete_saved("talk_log_text", plan["token"])
    assert app.talk.all.turns == [] and app.talk.do("page", {})["turns"][0]["text"] is None


# Long lists: only the rows near the screen are drawn

MANY = [(f"Question {number}", "Done.", {"conversation": number // 3 + 1}) for number in range(700)]
LOAD_ALL = "(async () => { while (talkMore) await loadMoreTalk(); })()"
DRAWN = ".talk-row[data-turn]"


def seen_in_its_place(log, place: int) -> bool:
    """The row is on the screen, under the column titles and inside the table."""
    box, table = log.row(place).bounding_box(), log.page.locator("#turns").bounding_box()
    return box["y"] >= table["y"] + 32 and box["y"] + box["height"] <= table["y"] + table["height"] + 1


def test_a_long_list_draws_only_what_is_near_the_screen(log):
    log = log(*MANY)
    log.page.evaluate(LOAD_ALL)
    assert log.page.evaluate("rowIds().length") == 700 and log.page.locator(DRAWN).count() < 100
    for share in (0.5, 1, 0.25, 0):
        log.page.evaluate("share => { const table = $('turns'); table.scrollTop = share * table.scrollHeight; }", share)
        log.page.wait_for_function("""() => { const box = $('turns').getBoundingClientRect();
            return document.elementFromPoint(box.x + 200, box.y + box.height / 2)?.closest('.talk-row, .talk-day') &&
                   document.elementFromPoint(box.x + 200, box.bottom - 20)?.closest('.talk-row, .talk-day'); }""")
        assert log.page.locator(DRAWN).count() < 100
    order = log.page.eval_on_selector_all(DRAWN, "rows => rows.map(row => [row.offsetTop, Number(row.dataset.turn)])")
    assert order == sorted(order) and [one for _, one in order] == log.ids[:len(order)], "in order, for a screen reader too"


@pytest.mark.parametrize("grouped", [False, True])
def test_every_line_has_the_height_it_is_counted_with(log, grouped):
    log = log(*MANY[:90])
    log.page.evaluate("grouped => { talkLook.grouped = grouped; renderTalkTable(); }", grouped)
    if grouped:
        log.page.locator(".talk-conversation").first.click()
    assert log.page.evaluate("""() => talkLines.filter((line) => talkDrawn.has(line.key))
        .every((line) => talkDrawn.get(line.key).offsetHeight === line.height && talkDrawn.get(line.key).offsetTop === line.top)""")
    log.keys("ArrowDown", "n")
    assert log.page.evaluate("[...talkDrawn.values()].filter(node => node.dataset.turn).every(node => node.offsetHeight === 32)"), "typing too"


def test_keys_jump_and_select_across_rows_that_are_not_drawn(log):
    log = log(*MANY)
    log.page.evaluate(LOAD_ALL)
    log.keys("ArrowDown", "End")
    assert log.page.evaluate("talkChosen") == log.ids[699] and seen_in_its_place(log, 699)
    log.keys("Shift+Home")
    assert len(picked(log)) == 700 and seen_in_its_place(log, 0)
    log.keys("Escape", "PageDown", "ArrowUp")
    assert seen_in_its_place(log, log.ids.index(log.page.evaluate("talkChosen")))
    log.keys("End", "s")
    log.page.evaluate("$('turns').scrollTop = 0")
    log.page.wait_for_function("id => !rowOf(id)", arg=log.ids[699])
    log.keys("Control+z")
    log.says("Took back the star on this turn.")
    assert seen_in_its_place(log, 699), "undo shows what it changed"


def test_typing_survives_scrolling_away_and_loading_more(log):
    log = log(*MANY)
    log.row(2).locator(".my-note").click()
    log.page.keyboard.type("half a ")
    log.page.evaluate("$('turns').scrollTop = 99999")
    log.page.wait_for_function("talkRows.length > 100")
    log.page.wait_for_function("id => !rowOf(id)", arg=log.ids[0])
    log.page.keyboard.type("note")
    log.keys("Enter")
    log.says("Noted for the report.")
    assert log.value("note", 2) == "half a note" and seen_in_its_place(log, 3)


def test_notes_go_on_past_the_end_of_a_page(log):
    log = log(*MANY[:130])
    log.page.evaluate("id => showTurn(id)", log.ids[97])
    log.row(97).locator(".my-note").click()
    for word in ("one", "two", "three", "four"):
        log.page.keyboard.type(word)
        log.keys("Enter")
        log.page.wait_for_function("document.activeElement.closest?.('.my-note')")
    log.page.wait_for_function("talkRows.length === 130")
    assert [log.value("note", place) for place in range(97, 101)] == ["one", "two", "three", "four"]


def test_rows_and_titles_are_as_wide_as_all_their_columns(log):
    log = log("Next song", ("Set a chimer for ten minutes", "I can't set a chimer."), width=1024, height=768)
    log.page.evaluate("talkLook.columns = Object.keys(TALK_COLUMNS); renderTalkTable()")
    widths = log.page.eval_on_selector_all(".talk-row", "rows => rows.map(row => [row.offsetWidth, row.scrollWidth])")
    assert len(widths) == 3 and len({width for pair in widths for width in pair}) == 1
    assert widths[0][0] > log.page.evaluate("$('turns').clientWidth"), "so you can scroll sideways"


def test_no_older_step_brings_deleted_words_back(app, monkeypatch):
    secret, other = add(app.db, "My secret plan", "The secret answer", ago=500), add(app.db, "Next song", ago=300)
    app.talk.star([other], True)
    app.talk.note([secret], "about the secret")
    app.talk.rate([secret], talk_log.BAD)
    app.talk.delete([secret])
    later = time.time() + 61
    monkeypatch.setattr("core.talk_undo.time.time", lambda: later)
    assert app.talk.take_back()["ids"] == [other], "steps on other turns still work"
    assert app.talk.take_back() is None
    assert app.db.execute("SELECT text, reply, note FROM turns WHERE id = ?", (secret,)).fetchone() == (None, None, None)
    assert not app.db.execute("SELECT 1 FROM mistakes WHERE turn_id = ?", (secret,)).fetchall()


def test_a_deletion_that_was_taken_back_leaves_the_older_steps(app):
    turn = add(app.db, "Play some jazz", "Playing.", ago=500)
    app.talk.note([turn], "my playlist")
    app.talk.delete([turn])
    app.talk.take_back()
    assert app.db.execute("SELECT text, note FROM turns").fetchone() == ("Play some jazz", "my playlist")
    app.talk.take_back()
    assert app.db.execute("SELECT text, note FROM turns").fetchone() == ("Play some jazz", None)


def test_an_undo_never_replaces_a_newer_entry_of_the_report(app):
    first, second = add(app.db, "One", ago=900), add(app.db, "Two", ago=800)
    app.talk.note([first], "note one")
    app.talk.reviewed([first])
    app.talk.note([first], "")
    talk_log.set_notes(app.db, {second: "note two"})  # gets the number the removed entry had
    entries = "SELECT turn_id, detail, reviewed IS NOT NULL FROM mistakes WHERE kind = 'Your note' ORDER BY turn_id"
    app.talk.take_back()
    assert app.db.execute(entries).fetchall() == [(first, "note one", 1), (second, "note two", 0)]
    app.talk.take_back()
    assert app.db.execute(entries).fetchall() == [(first, "note one", 0), (second, "note two", 0)]


def test_a_sorted_list_goes_on_when_its_last_row_no_longer_fits(log):
    log = log(*[(f"Question {number:03}", "Answer", {"starred": 1}) for number in range(250)])
    log.page.evaluate("setTalkQuery({flags: ['starred'], sort: 'you'})")
    log.page.wait_for_function("talkRows.length === 100 && talkRows[0].text === 'Question 000'")
    log.page.evaluate("starTurns([talkRows.at(-1).id])")
    log.page.wait_for_function("talkRows.at(-1).starred === null")
    for _ in range(2):
        log.page.evaluate("loadMoreTalk()")
    texts = log.page.evaluate("talkRows.map(turn => turn.text)")
    assert texts == [f"Question {number:03}" for number in range(250) if number != 99]

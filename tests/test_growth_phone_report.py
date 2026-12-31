"""Growth's read-only report for the phone (plugins/growth/phone_report.py): sentences and counts our own code
made, and nothing a finding, a run or a model wrote. A temporary profile, a pretend clock, no network."""
import json
import re

from plugins.growth import ledger, phone_report
from tests.test_growth_reviews import FOUND, room, view  # noqa: F401

FIELDS = {"mode", "stopped", "words", "since", "until", "coverage", "waiting", "last_review", "next_due", "paused_until", "synced"}
SECRET_PATH = r"C:\Users\victo\Projects\jarvis\core\secrets.py"
SECRET_KEY = "sk-ant-api03-Zm9vYmFyYmF6cXV4Zm9vYmFyYmF6cXV4"
PATH_OR_KEY = re.compile(r"[A-Za-z]:\\|\\\\|/Users/|sk-|[A-Za-z0-9_-]{32,}")


def told(room):  # noqa: F811
    return phone_report.report(room.watcher, room.clock.now)


def test_off_and_private_chat_say_only_that(room):  # noqa: F811
    room.app.private = True
    assert told(room) == {"private": True}
    room.app.private = False
    view(room, "toggle", False)
    assert told(room) == {"off": True}


def test_the_report_is_the_morning_sentences_and_a_few_counts(room):  # noqa: F811
    view(room, "review_auto", True)
    room.code.findings = [FOUND]
    room.watcher.review()
    report = told(room)
    assert set(report) == FIELDS
    assert report["mode"] == "Observe" and report["stopped"] is False and report["synced"] == room.clock.now
    assert report["words"].startswith("While you were away I ran 1 review") and "model charges" in report["words"]
    assert "saved" not in report["words"], "no guess at time saved"
    assert report["coverage"].startswith("The last review: ") and "checked now" in report["coverage"]
    assert report["last_review"] == {"ended": report["last_review"]["ended"], "outcome": "done"}
    assert report["waiting"] == 0 and report["paused_until"] is None and report["next_due"] > room.clock.now


def test_nothing_shaped_like_a_path_or_a_key_reaches_the_phone(room):  # noqa: F811
    view(room, "review_auto", True)
    room.code.findings = [FOUND | {"where": SECRET_PATH, "observed": f"The key {SECRET_KEY} is in {SECRET_PATH}.",
                                   "fingerprint": "secrets.in.source|core|key"}]
    room.watcher.review()
    run_id = ledger.open_run(room.store, room.clock.now, "candidate", area=SECRET_PATH, build=SECRET_KEY)
    room.store.execute("UPDATE runs SET state='awaiting_approval', why=? WHERE run_id=?", (f"python {SECRET_PATH} --token {SECRET_KEY}", run_id))
    room.store.execute("INSERT INTO notices (run_id, seq, kind, utc, words) VALUES (?,?,?,?,?)",
                       (run_id, 1, "done", room.clock.now, f"Wrote {SECRET_PATH}"))
    report = told(room)
    assert report["waiting"] == 1, "the count gets there, what waits doesn't"
    sent = json.dumps(report)
    assert not PATH_OR_KEY.search(sent) and "secrets" not in sent and "settings.search" not in sent, sent
    assert all(type(value) in (str, bool, int, float, type(None)) or name == "last_review" for name, value in report.items())


def test_a_sentence_that_holds_a_path_or_a_key_is_left_out_whole():
    assert phone_report.plain("I worked 18 minutes.") == "I worked 18 minutes."
    for wrong in (f"Looked at {SECRET_PATH}.", f"Used {SECRET_KEY}.", "Read /home/victor/.ssh/id_rsa.", r"Copied \\nas\backup."):
        assert phone_report.plain(wrong) == ""


def test_a_pause_shows_until_it_is_over(room):  # noqa: F811
    view(room, "pause_until_tomorrow")
    until = told(room)["paused_until"]
    assert until and until > room.clock.now
    room.clock.now = until + 1
    assert told(room)["paused_until"] is None


def test_voice_report_shows_device_timings_without_words_or_provider(room):  # noqa: F811
    view(room, "review_auto", True)
    room.db.executemany("""INSERT INTO turns (ts,how,text_kept,route,endpoint_ms,answer_ms,answer_output_ms,
                        text,tts_engine) VALUES (?, 'voice',1,'model',100,1100,1200,?,?)""",
                        [(room.clock.now, SECRET_PATH, SECRET_KEY)] * 20)
    room.watcher.check_voice()
    report = told(room)
    assert "While you were away I completed 1 voice check." in report["words"]
    assert "median 1300 ms, p95 1300 ms" in report["words"]
    assert not PATH_OR_KEY.search(json.dumps(report))
    room.db.execute("UPDATE turns SET text_kept=0")
    assert "median" not in told(room)["words"]


def test_late_notice_includes_its_work_even_when_the_notice_list_is_full(room):  # noqa: F811
    now = room.clock.now
    for i in range(51):
        start = now - 300 + i
        run = ledger.open_run(room.store, start, "review")
        ledger.append(room.store, run, "claimed", start)
        ledger.append(room.store, run, "inspecting", start)
        ledger.append(room.store, run, "done", start + 120, {"tell": "Reviewed"})
    assert len(ledger.since_seen(room.store)["items"]) == 50
    assert "51 reviews" in told(room)["words"]

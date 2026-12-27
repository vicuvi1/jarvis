"""The final proof of round 4 on the combined build (brief 05): a fresh profile without a provider or a
single conversation is reviewed; seeded defects are found and, once put right, the room truthfully says
there is nothing; a week without use is caught up once; and a review that is interrupted leaves nothing.
The seeded findings are fixtures: they say nothing about Jarvis itself."""
from pathlib import Path

from plugins.growth import code_review, reviews
from tests.test_growth_reviews import DAY, MONDAY, room, runs, view  # noqa: F401
from tests.test_growth_room import UI

FIXTURES = Path(__file__).parent / "fixtures" / "review"


def from_source(room, monkeypatch, folder):  # noqa: F811
    """The real code checks read a small made-up checkout; the interface check is the test's own stand-in."""
    monkeypatch.setattr(reviews, "sources", lambda: [("code", code_review.review), ("ui", room.ui)])
    room.watcher.source_root = lambda: {"root": FIXTURES / folder, "same": True, "why": ""}


def counts(room):  # noqa: F811
    return [room.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in ("turns", "history", "usage")]


def test_a_fresh_profile_finds_the_seeded_defects_and_says_so_truthfully_when_they_are_gone(room, monkeypatch):  # noqa: F811
    from_source(room, monkeypatch, "before")
    room.ui.findings = [UI]
    view(room, "review_auto", True)
    room.watcher.review()
    seen = view(room)
    kinds = {card["kind"] for card in seen["cards"].values()}
    assert kinds == {"code", "ui"} and len(seen["top"]) == 3 and seen["review"]["coverage"]["state"] == "running_build"
    assert {card["confidence"] for card in seen["cards"].values()} == {"verified", "needs_verification"}
    assert "providers.remove.changes_destination" in {card["rule"] for card in seen["cards"].values()}
    assert counts(room) == [0, 0, 0], "no conversation, no made-up turn, nothing spent"
    assert seen["budget"]["today"] == 0 and all(job["kind"] == "rules" for job in seen["models"])

    from_source(room, monkeypatch, "after")  # the same places, put right
    room.ui.findings = []
    view(room, "review_now", {"recheck": True})
    room.watcher.review()
    clean = view(room)
    assert clean["cards"] == {} and clean["top"] == [] and clean["review"]["status"] == "No new issues"
    assert len(clean["review"]["last"]["checked"]) >= 5, "and it says what it looked at"


def test_a_week_without_use_is_caught_up_once_and_a_real_change_gets_its_own_look(room, monkeypatch):  # noqa: F811
    from_source(room, monkeypatch, "after")
    view(room, "review_auto", True)
    room.watcher.review()
    for _ in range(5):  # Jarvis was closed for more than a week, then opened: one catch-up, however often it looks
        room.clock.now = MONDAY + 9 * DAY
        room.watcher.review()
    assert [kind for kind, outcome, _ in runs(room)] == ["first", "weekly"] and counts(room) == [0, 0, 0]
    reused = [one["reused"] for one in view(room)["review"]["last"]["checked"]]
    assert all(reused), "nothing changed, so nothing was worked out again"
    from_source(room, monkeypatch, "before")  # the source changed
    room.clock.now += 3600
    view(room, "review_now")
    room.watcher.review()
    assert view(room)["review"]["last"]["found"] >= 4 and runs(room)[-1][0] != "weekly"


def test_speech_private_and_stop_leave_no_card_and_cost_nothing_and_growth_off_leaves_jarvis_alone(room, monkeypatch):  # noqa: F811
    from_source(room, monkeypatch, "before")
    view(room, "review_auto", True)
    busy = {"why": None}
    real = room.watcher.not_now
    room.watcher.not_now = lambda *args, **more: busy["why"] or real(*args, **more)
    real_review = code_review.review

    def interrupted(scope):
        busy["why"] = ("Waiting for a quiet moment", "Jarvis is speaking.")  # speech begins while the check reads
        return real_review(scope)

    monkeypatch.setattr(reviews, "sources", lambda: [("code", interrupted), ("ui", room.ui)])
    room.watcher.review()
    assert view(room)["cards"] == {} and runs(room)[-1][1] == "interrupted", "what was read during speech is not kept"
    busy["why"] = None

    room.app.private = True  # private chat: nothing is read and nothing is shown
    room.watcher.review()
    assert view(room) == {"private": True}
    room.app.private = False

    view(room, "review_stop")
    view(room, "toggle", False)  # Growth off
    room.watcher.review()
    assert view(room) == {"enabled": False} and counts(room) == [0, 0, 0]
    assert room.store.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == 0
    view(room, "toggle", True)
    assert view(room)["review"]["auto"] is True, "the owner's choices are still there"

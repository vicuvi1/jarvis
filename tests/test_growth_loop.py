"""One real improvement, end to end (handoff 04): with no chat at all, the minute timer finds a defect that was
seeded into a throwaway checkout, makes one proposal, builds one candidate apart from that checkout, walks the
failing journey again before and after in a real browser, and leaves a receipt and a decision the owner can take
back. Again after a restart. The same defect is never worked on twice.

The worker is a stand-in that answers like a model on this PC would; no provider is used."""
import difflib
import json
import subprocess

import pytest

from plugins.growth import (
    coordinator,
    ledger,
    planner,
    prepare,
    reviewer,
    reviews,
    screens,
    ui_review,
)
from plugins.growth.watcher import Watcher
from tests.test_growth_reviews import room, view  # noqa: F401
from tests.test_growth_screens import FIXTURES, PHONE_CSS, REPO
from tests.test_growth_source_change import pc, tick  # noqa: F401

pytestmark = [pytest.mark.slow, pytest.mark.skipif(bool(screens.available(REPO)), reason="needs Playwright and Jarvis's source")]
RULE = "phone.call.end_unreachable"


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=test", "-c", "user.email=test@example.com", "-c", "core.autocrlf=false",
                           *args], check=True, capture_output=True).stdout.decode()


def as_patch(before, after):
    """A change of the phone's stylesheet as the text a worker hands back."""
    lines = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True), f"a/{PHONE_CSS}", f"b/{PHONE_CSS}")
    return f"diff --git a/{PHONE_CSS} b/{PHONE_CSS}\n" + "".join(lines)


@pytest.fixture
def broken(pc, monkeypatch, tmp_path):  # noqa: F811
    """A checkout whose phone stylesheet pushes End call off the screen, and a worker that knows the fix."""
    root = tmp_path / "broken"
    screens.copy(REPO, root)
    clean = (REPO / PHONE_CSS).read_text(encoding="utf-8")
    seeded = clean + (FIXTURES / "call_end_pushed_off.css").read_text(encoding="utf-8")
    (root / PHONE_CSS).write_text(seeded, encoding="utf-8", newline="\n")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "a checkout with a seeded defect")
    seeded = (root / PHONE_CSS).read_text(encoding="utf-8")
    patch = as_patch(seeded, clean)
    asked = []

    def send(entry, payload, timeout):
        asked.append(payload)
        answer = {"explanation": "The rule that pushed the call's buttons below the screen is removed.", "assumptions": [], "tests": [],
                  "files": [PHONE_CSS], "patch": patch}
        return {"kind": "ok", "body": {"model": "stand-in", "usage": {"prompt_tokens": 900, "completion_tokens": 120},
                                       "choices": [{"message": {"content": json.dumps(answer)}}]}}

    who = {"job": "ui_review", "route": {"model": "stand-in", "local": True, "name": "This PC", "provider": "p1"}, "entry": {"base_url": "http://127.0.0.1:1"}}
    monkeypatch.setattr(coordinator, "worker", lambda watcher, kind: (who, ""))
    monkeypatch.setattr(coordinator, "answered", lambda store, model: True)
    monkeypatch.setattr(coordinator, "PATCHES", tmp_path / "patches")
    monkeypatch.setattr(reviewer.providers, "send", send)
    monkeypatch.setattr(reviews, "sources", lambda: [("ui", ui_review.review)])

    def wire(watcher):
        watcher.source_root = lambda: {"root": root, "same": True}
        watcher.permit = lambda job, quoted=None, image=False: None
        return watcher

    wire(pc.watcher)
    pc.root, pc.asked, pc.wire = root, asked, wire
    return pc


def candidate_jobs(pc):  # noqa: F811
    return [job for job in planner.listing(pc.store) if job["type"] == "candidate"]


async def test_a_seeded_defect_becomes_one_tested_candidate_with_a_receipt_and_a_decision(broken):
    untouched = git(broken.root, "rev-parse", "HEAD")
    await tick(broken, 0)  # the first review walks the screens and sees the defect
    found = [one for one in view(broken)["review"]["findings"] if one["rule"] == RULE]
    assert len(found) == 1 and found[0]["confidence"] == "verified"
    assert view(broken, "overview")["tested"]["words"] == "0 code checks · 4 of 4 screens tested"

    await tick(broken, 60)
    assert candidate_jobs(broken) == [] and prepare.listing(broken.store) == [], "Observe prepares nothing"
    assert "error" not in view(broken, "mode", {"name": "prepare"})
    await tick(broken, 120)

    made = prepare.listing(broken.store)
    assert [(one["stage"], one["kind"], one["where"]) for one in made] == [("ready", "screen", PHONE_CSS)], made[0]["why"]
    assert len(broken.asked) == 1, "the worker was asked once"
    sent = json.dumps(broken.asked[0])
    assert str(broken.root) not in sent and str(broken.tmp) not in sent, "no path of this PC was sent"

    card = view(broken, "candidate", {"id": made[0]["candidate"]})
    assert "top: 130vh" in card["diff"] and card["pictures"]["base"] and card["pictures"]["candidate"]
    run = next(one for one in view(broken, "runs")["items"] if one["kind"] == "candidate")
    receipt = view(broken, "receipt", {"run_id": run["run_id"]})
    kinds = [event["kind"] for event in receipt["events"]]
    assert [kind for kind in kinds if kind in ledger.LIVE] == ["queued", "claimed", "inspecting", "proposed", "preparing", "evaluating",
                                                                "awaiting_approval"]
    assert [(one["role"], one["state"], one["cash"]) for one in receipt["attempts"]] == [("patch_drafting", "settled", 0)]
    assert any("ready for you to read" in one["words"] for one in view(broken, "overview")["since_seen"]["items"])

    for minute in range(3, 12):  # the minute timer goes on: nothing is done twice
        await tick(broken, 60 * minute)
    assert len(candidate_jobs(broken)) == 1 and len(prepare.listing(broken.store)) == 1 and len(broken.asked) == 1

    watcher = Watcher(broken.ctx)  # Jarvis is closed and started again
    watcher.clock = lambda: broken.clock.now
    broken.watcher, broken.plugin = broken.wire(watcher), broken.make(watcher)
    broken.wire(watcher)
    for minute in range(20, 26):
        await tick(broken, 60 * minute)
    assert len(candidate_jobs(broken)) == 1 and len(prepare.listing(broken.store)) == 1 and len(broken.asked) == 1

    told = view(broken, "candidate_export", {"id": made[0]["candidate"]})["decided"]
    written = sorted(path.name for path in coordinator.PATCHES.iterdir())
    assert written == sorted([told["patch"], told["notes"]])
    assert "130vh" in (coordinator.PATCHES / told["patch"]).read_text(encoding="utf-8")
    assert view(broken, "receipt", {"run_id": run["run_id"]})["events"][-1]["kind"] == "done"
    assert git(broken.root, "rev-parse", "HEAD") == untouched and git(broken.root, "status", "--porcelain") == "", "the checkout was never touched"


async def test_a_no_is_remembered_and_a_candidate_that_does_not_help_is_kept_as_a_failed_experiment(broken, monkeypatch):
    def useless(entry, payload, timeout):
        broken.asked.append(payload)
        seeded = (broken.root / PHONE_CSS).read_text(encoding="utf-8")
        patch = as_patch(seeded, seeded + "/* nothing */\n")
        answer = {"explanation": "A comment.", "assumptions": [], "tests": [], "files": [PHONE_CSS], "patch": patch}
        return {"kind": "ok", "body": {"choices": [{"message": {"content": json.dumps(answer)}}]}}

    monkeypatch.setattr(reviewer.providers, "send", useless)
    await tick(broken, 0)
    view(broken, "mode", {"name": "prepare"})
    await tick(broken, 60)
    made = prepare.listing(broken.store)
    assert [one["stage"] for one in made] == ["failed"] and "still there" in made[0]["why"]
    run = next(one for one in view(broken, "runs")["items"] if one["kind"] == "candidate")
    assert run["outcome"] == "failed" and run["cost"]["attempts"] == 1, "a failed experiment has its receipt too"
    for minute in range(2, 8):
        await tick(broken, 60 * minute)
    assert len(broken.asked) == 1, "it is not tried again the next minute"

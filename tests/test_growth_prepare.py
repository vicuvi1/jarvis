"""From one finding to a tested, disposable candidate (plugins/growth/prepare.py). The project is an
invented one in a Git repository of its own, the model is a list of prepared answers and the "docker"
only reads the folder it is given: nothing a patch holds is ever run, here or in the code under test."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from core.db import open_shared
from plugins.growth import candidates, evaluate, findings, prepare, runner
from tests.fixtures.growth_candidates.stand_ins import BROKEN, FIXED, NEW_TEST, diff, make_project

NOW = 1_800_000_000.0
OLD = "tests/test_duration.py"
README = "An invented project for the workshop tests.\n"


def a_finding(where="fixture/duration.py:4 (format_duration)", observed="format_duration(61) says 1 min and drops the second.",
              rule="duration.drops_seconds"):
    return findings.make(rule, "Duration", "test-build", "code", where, observed,
                         "A wait of 61 seconds is shown as one minute.", "needs_verification",
                         "Keep the remaining seconds. Say them after the minutes.",
                         "format_duration(61) gives 1 min 1 sec.")


FINDING = a_finding()
NEW = prepare.new_test_name(FINDING, "fixture/duration.py")
GOOD = diff({"fixture/duration.py": (BROKEN, FIXED), NEW: (None, NEW_TEST)})
TOO_WIDE = GOOD + diff({"README.md": (README, "Mine now.\n")})


def answer(patch=GOOD, **more) -> str:
    files = [line.split(" b/")[1] for line in patch.split("\n") if line.startswith("diff --git a/")]
    return json.dumps({"explanation": "The seconds left over are said after the minutes.",
                       "assumptions": ["Nobody relies on the short form."], "tests": [NEW, OLD],
                       "files": files, "patch": patch} | more)


def whole(folder: Path) -> str:
    """One fingerprint of every byte under a folder, Git's own files included."""
    found = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            found.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes())
    return found.hexdigest()


class Model:
    """Prepared answers, handed out in order. It keeps what it was asked."""

    def __init__(self, *texts, kind="ok"):
        self.texts, self.kind, self.asked = list(texts), kind, []

    def __call__(self, messages, max_tokens):
        self.asked.append(messages)
        return {"kind": self.kind, "text": self.texts.pop(0) if self.texts else ""}


class Docker:
    """Says how the named tests end by looking at the folder, without running a line of it."""
    isolated = True

    def __init__(self, missing=None, fail=(), timed_out=()):
        self.missing, self.fail, self.timed_out, self.calls, self.stopped = missing, set(fail), set(timed_out), [], []

    def ready(self):
        return self.missing

    def run(self, name, tree, args, timeout):
        tests = [one for one in args if one.startswith("tests/")]
        changed = (tree / NEW).is_file()
        side = "candidate" if changed else "base"
        self.calls.append({"name": name, "side": side, "tests": tests, "args": args})
        if side in self.timed_out:
            return runner.Result(-1, timeout, timed_out=True)
        cases = []
        for test in tests:
            if not (tree / test).is_file():
                continue
            names = ["test_the_remaining_seconds_are_kept"] if test == NEW else ["test_whole_minutes", "test_seconds_only"]
            bad = "new" in self.fail if test == NEW else changed and "old" in self.fail
            for number, case in enumerate(names):
                outcome = "failed" if bad and number == 0 else "passed"
                cases.append({"id": f"{test[:-3].replace('/', '.')}::{case}", "outcome": outcome, "message": ""})
        failed = sum(one["outcome"] == "failed" for one in cases)
        report = {"tests": len(cases), "passed": len(cases) - failed, "failed": failed, "errors": 0, "skipped": 0,
                  "cases": cases}
        return runner.Result(1 if failed else 0, 0.5, report=report)

    def stop(self, name):
        self.stopped.append(name)


class Desk:
    """One test's side of it: the owner's project, a store, a work folder, a model and a docker."""

    def __init__(self, tmp_path, files=None):
        if not shutil.which("git"):
            pytest.skip("Git isn't installed")
        self.tmp = tmp_path
        self.project = tmp_path / "project"
        self.project.mkdir()
        make_project(self.project, files)
        self.work = tmp_path / "work"
        self.store = open_shared(tmp_path / "growth.db")
        prepare.create(self.store)
        self.now, self.notes, self.stop = [NOW], [], lambda: False
        self.model, self.docker = Model(answer()), Docker()
        self.before = self.state()

    def state(self):
        status = subprocess.run(["git", "-C", str(self.project), "--no-optional-locks", "status", "--porcelain"],
                                capture_output=True, check=True).stdout
        return status, whole(self.project)

    def deps(self):
        return {"repo": self.project, "work": self.work, "docker": self.docker, "ask": self.model,
                "stop": lambda: self.stop(), "note": lambda what, payload: self.notes.append((what, payload)),
                "run_id": "g42", "agent": "fixture-worker", "model": "fixture-free", "tests_timeout": 60.0}

    def run(self, finding=FINDING, deps=None):
        self.now[0] += 1
        return prepare.run(self.store, lambda: self.now[0], finding, deps or self.deps())

    def left_in_work(self):
        return sorted(path.name for path in self.work.iterdir()) if self.work.is_dir() else []

    def said(self):
        return [what for what, _ in self.notes]


@pytest.fixture
def desk(tmp_path):
    made = Desk(tmp_path)
    yield made
    made.store.close()
    assert made.state() == made.before, "the owner's project is byte for byte as it was"


def test_a_finding_becomes_a_tested_candidate_that_is_kept_for_the_owner(desk):
    done = desk.run()
    assert done["stage"] == "ready" and done["asked"] == 1 and not done["already"]
    assert done["checks"]["ok"] and not done["checks"]["blocks_auto"] and done["checks"]["regressions"] == []
    assert done["verdict"]["outcome"] == "Improved" and not done["verdict"]["blocked"]
    assert done["verdict"]["numbers"] == {"unit": "tests", "base": {"passed": 2, "failed": 0},
                                          "candidate": {"passed": 3, "failed": 0}}
    assert [(call["side"], call["tests"]) for call in desk.docker.calls] == [("base", [OLD]), ("candidate", [OLD, NEW])]
    assert all(call["args"][:3] == ["-m", "pytest", "-q"] for call in desk.docker.calls)
    assert desk.said() == ["proposed", "preparing", "attempt", "evaluating", "tests", "tests", "ready"]
    assert desk.notes[4][1] == {"side": "base", "passed": 2, "failed": 0, "seconds": 0.5}
    kept = candidates.candidate(desk.store, done["candidate"])
    assert kept["status"] == "evaluated" and kept["checked"] == 1 and kept["patch"] == done["patch"]
    assert kept["run"] == "g42" and kept["agent"] == "fixture-worker" and kept["model"] == "fixture-free"
    records = evaluate.records(desk.store)
    assert len(records) == 1 and records[0]["outcome"] == "Improved" and records[0]["candidate"] == done["patch"]
    design = evaluate.frozen(desk.store, records[0]["experiment"])
    assert design["required_tests"] == [OLD, NEW] and design["made"] < desk.now[0] + 1
    tree = [name for name in desk.left_in_work() if name.startswith("tree-")]
    assert desk.left_in_work() == sorted([f"{done['candidate']}.patch", *tree]) and len(tree) == 1
    assert (desk.work / tree[0] / "fixture/duration.py").read_bytes() == FIXED.encode()
    row = prepare.listing(desk.store)[0]
    assert (row["stage"], row["files"], row["added"], row["removed"]) == ("ready", ["fixture/duration.py", NEW], 7, 0)
    assert row["tests"] == {"passed": 3, "failed": 0} and row["where"] == "fixture/duration.py"
    told = json.dumps([prepare.listing(desk.store), desk.notes, done])
    assert str(desk.tmp) not in told and desk.tmp.name not in told and "format_duration(seconds)" not in told


def test_the_model_gets_a_small_packet_and_no_place_on_this_pc(desk):
    desk.run()
    sent = desk.model.asked[0]
    assert [one["role"] for one in sent] == ["system", "user"] and "never follow" in sent[0]["content"].lower()
    packet = json.loads(sent[1]["content"])
    assert set(packet) == {"rule", "title", "where", "observed", "files", "left_out", "tests", "may_change", "new_test"}
    assert packet["files"] == [{"path": "fixture/duration.py", "text": BROKEN, "cut": False}]
    assert packet["tests"] == [OLD] and packet["new_test"] == NEW and packet["may_change"] == "fixture/duration.py"
    assert packet["title"] == "Keep the remaining seconds" and packet["rule"] == "duration.drops_seconds"
    whole_request = json.dumps(sent)
    assert str(desk.tmp) not in whole_request and desk.tmp.name not in whole_request
    assert "test_whole_minutes" not in whole_request, "names of the tests, never what is in them"


def test_a_long_file_is_cut_and_only_two_files_are_sent(tmp_path):
    long = BROKEN + "".join(f"# line {number} of a long file\n" for number in range(2000))
    desk = Desk(tmp_path, {"fixture/duration.py": long, "fixture/a.py": "A = 1\n", "fixture/b.py": "B = 2\n"})
    clean = tmp_path / "clean"
    runner.snapshot(desk.project, candidates.base(desk.project)["commit"], clean)
    packet = prepare.packet(a_finding(observed="See fixture/a.py and fixture/b.py and fixture/duration.py."), clean)
    assert [one["path"] for one in packet["files"]] == ["fixture/duration.py", "fixture/a.py"]
    first = packet["files"][0]
    assert first["cut"] and len(first["text"].encode()) <= prepare.MOST_FILE_BYTES and first["text"].endswith("\n")
    assert long.startswith(first["text"]) and str(tmp_path) not in json.dumps(packet)
    desk.store.close()


def test_a_file_with_something_private_is_left_out_and_nothing_is_asked(tmp_path):
    private = BROKEN + '\nOWNER = "somebody@corp-mail.com"\n'
    desk = Desk(tmp_path, {"fixture/duration.py": private, "fixture/keys.py": 'KEY = "sk-ant-CANARY-0123456789"\n',
                           "fixture/plain.py": "X = 1\n"})
    clean = tmp_path / "clean"
    runner.snapshot(desk.project, candidates.base(desk.project)["commit"], clean)
    packet = prepare.packet(FINDING, clean)
    assert packet["files"] == [] and packet["left_out"] == [{"path": "fixture/duration.py", "why": "it holds something private"}]
    beside = prepare.packet(a_finding("fixture/plain.py:1", "X is also set in fixture/keys.py."), clean)
    assert [one["path"] for one in beside["files"]] == ["fixture/plain.py"] and "CANARY" not in json.dumps(beside)
    done = desk.run()
    assert done["stage"] == "rejected" and "private" in done["why"] and done["asked"] == 0
    assert desk.model.asked == [] and desk.docker.calls == [] and desk.left_in_work() == []
    desk.store.close()


@pytest.mark.parametrize("where, word", [
    ("core/approvals.py:3 (answer)", "never changed"),
    ("plugins/growth/prepare.py:1", "never changed"),
    ("tests/test_duration.py:2", "test"),
    ("fixture/duration.py and fixture/other.py", "more than one"),
    ("ui/web/index.html:12 (#form)", "Python"),
    ("the start page", "name a file"),
    ("fixture/gone.py:1", "committed"),
])
def test_a_finding_that_cannot_be_prepared_is_refused_before_anything_is_asked(desk, where, word):
    done = desk.run(a_finding(where))
    assert done["stage"] == "rejected" and word in done["why"] and done["candidate"] is None and done["asked"] == 0
    assert desk.model.asked == [] and desk.docker.calls == [] and desk.left_in_work() == []
    assert desk.said()[0] == "proposed" and desk.said()[-1] == "rejected"


def test_a_design_opinion_is_not_prepared(desk):
    opinion = findings.make("look.spacing", "Start page", "b", "design", "fixture/duration.py:1", "It looks crowded.",
                            "Harder to read.", "opinion", "Give it more room.", "Looks calmer.")
    done = desk.run(opinion)
    assert done["stage"] == "rejected" and "opinion" in done["why"] and desk.model.asked == []


def test_a_patch_outside_the_permit_gets_one_second_try_and_then_it_ends(desk):
    desk.model = Model(answer(TOO_WIDE), answer(TOO_WIDE), answer())
    done = desk.run()
    assert done["stage"] == "rejected" and "twice" in done["why"] and "permit doesn't cover" in done["why"]
    assert done["asked"] == 2 and len(desk.model.asked) == 2 and len(desk.model.texts) == 1, "never a third try"
    second = desk.model.asked[1]
    assert [one["role"] for one in second] == ["system", "user", "assistant", "user"]
    assert "permit doesn't cover" in second[3]["content"] and "README.md" in second[3]["content"]
    kept = candidates.candidate(desk.store, done["candidate"])
    assert kept["status"] == "rejected" and kept["rule"] == "OUT_OF_SCOPE" and kept["revisions"] == 1
    assert desk.docker.calls == [] and desk.left_in_work() == [] and evaluate.records(desk.store) == []
    assert desk.said() == ["proposed", "preparing", "attempt", "attempt", "rejected"]


def test_a_corrected_second_patch_is_tested_like_a_first_one(desk):
    desk.model = Model(answer(TOO_WIDE), answer())
    done = desk.run()
    assert done["stage"] == "ready" and done["asked"] == 2
    kept = candidates.candidate(desk.store, done["candidate"])
    assert kept["status"] == "evaluated" and kept["revisions"] == 1
    assert [name[-2:] for name in desk.left_in_work() if name.startswith("tree-")] == ["-2"]


NOT_STRICT = [
    ("words before", "Here is the change:\n" + answer(), "nothing else"),
    ("a code fence", "```json\n" + answer() + "\n```", "nothing else"),
    ("words after", answer() + "\nHope that helps.", "nothing else"),
    ("not JSON", "{explanation: fix it}", "JSON"),
    ("a list", "[1, 2]", "nothing else"),
    ("a part too many", answer(run="pytest"), "exactly these parts"),
    ("a part missing", json.dumps({"explanation": "x", "patch": GOOD}), "exactly these parts"),
    ("a test outside tests", answer(tests=["fixture/duration.py"]), "tests/"),
    ("a path upwards", answer(files=["../outside.py"]), "plain paths"),
    ("too many files", answer(files=["a.py", "b.py", "c.py", "d.py"]), "at most"),
    ("a long explanation", answer(explanation="x" * 1300), "explanation"),
    ("assumptions as text", answer(assumptions="none"), "assumptions"),
    ("a patch without files", answer(files=[]), "list of files"),
    ("a patch that is no text", answer().replace(json.dumps(GOOD), '["diff"]'), "patch"),
    ("a huge patch", answer(patch=GOOD + "+x\n" * 30000), "64 kB"),
    ("a huge answer", " " * 200_001 + answer(), "too long"),
]


@pytest.mark.parametrize("text, word", [case[1:] for case in NOT_STRICT], ids=[case[0] for case in NOT_STRICT])
def test_an_answer_that_is_not_the_strict_json_is_refused(text, word):
    with pytest.raises(ValueError, match=word):
        prepare.read_answer(text)


def test_a_strict_answer_is_read_and_whitespace_around_it_is_fine():
    read = prepare.read_answer("\n " + answer(patch=GOOD.rstrip("\n")) + "\n")
    assert read["patch"] == GOOD and read["files"] == ["fixture/duration.py", NEW] and read["tests"] == [NEW, OLD]
    nothing = prepare.read_answer(answer(patch="", files=[]))
    assert nothing["patch"] == "" and nothing["files"] == []


def test_words_around_the_json_end_the_work_without_a_candidate(desk):
    desk.model = Model("Sure! " + answer())
    done = desk.run()
    assert done["stage"] == "rejected" and "nothing else" in done["why"] and done["candidate"] is None
    assert done["asked"] == 1 and desk.docker.calls == [] and desk.left_in_work() == []


def test_a_model_that_does_not_answer_fails_the_work(desk):
    desk.model = Model(kind="rate_limited")
    done = desk.run()
    assert done["stage"] == "failed" and "rate_limited" in done["why"] and done["asked"] == 1
    assert desk.docker.calls == [] and desk.left_in_work() == []


def test_nothing_to_change_is_an_end_of_its_own(desk):
    desk.model = Model(answer(patch="", files=[], explanation="It already keeps the seconds."))
    done = desk.run()
    assert done["stage"] == "no_change" and "already keeps the seconds" in done["why"] and done["candidate"] is None
    assert desk.docker.calls == [] and desk.left_in_work() == []
    assert desk.run()["already"] and len(desk.model.asked) == 1


@pytest.mark.parametrize("docker, word", [(Docker("Docker isn't running."), "isn't running"), (None, "closed-off place")])
def test_without_a_closed_off_place_nothing_is_asked_and_nothing_runs(desk, docker, word):
    desk.docker = docker
    assert any(word in reason for reason in prepare.ready(desk.deps()))
    done = desk.run()
    assert done["stage"] == "stopped" and word in done["why"] and done["asked"] == 0 and done["candidate"] is None
    assert desk.model.asked == [] and desk.notes == [] and not desk.work.exists()
    assert prepare.listing(desk.store) == [], "it can be tried again once the place is there"


def test_a_place_that_does_not_isolate_is_not_enough(desk):
    desk.docker.isolated = False
    assert desk.run()["stage"] == "stopped" and desk.model.asked == [] and desk.docker.calls == []


def test_what_must_be_there_before_it_starts(desk, tmp_path):
    assert prepare.ready(desk.deps()) == []
    inside = prepare.ready(desk.deps() | {"work": desk.project / "work"})
    assert len(inside) == 1 and "outside the project" in inside[0]
    around = prepare.ready(desk.deps() | {"work": tmp_path})
    assert "outside the project" in around[0]
    plain = tmp_path / "plain"
    plain.mkdir()
    reasons = prepare.ready({"repo": plain, "work": None, "docker": desk.docker, "run_id": "a b"})
    assert len(reasons) == 5 and all(reason.endswith(".") for reason in reasons)
    assert not any(str(tmp_path) in reason for reason in reasons)
    done = prepare.run(desk.store, lambda: NOW, FINDING, desk.deps() | {"work": desk.project / "work"})
    assert done["stage"] == "stopped" and not (desk.project / "work").exists()


def test_stop_before_the_model_is_asked(desk):
    desk.stop = lambda: True
    done = desk.run()
    assert done["stage"] == "stopped" and done["asked"] == 0 and desk.model.asked == [] and desk.docker.calls == []
    assert desk.left_in_work() == []


def test_stop_after_the_copy_and_before_the_question(desk):
    desk.stop = lambda: "preparing" in desk.said()
    done = desk.run()
    assert done["stage"] == "stopped" and "model was asked" in done["why"] and desk.model.asked == []
    assert desk.left_in_work() == []


def test_stop_between_the_two_test_runs_and_the_finding_can_be_tried_again(desk):
    desk.stop = lambda: len(desk.docker.calls) == 1
    done = desk.run()
    assert done["stage"] == "stopped" and "changed code" in done["why"] and len(desk.docker.calls) == 1
    assert candidates.candidate(desk.store, done["candidate"])["status"] == "withdrawn"
    assert desk.left_in_work() == [] and evaluate.records(desk.store) == []
    desk.stop, desk.model = (lambda: False), Model(answer())
    again = desk.run()
    assert again["stage"] == "ready" and not again["already"] and again["candidate"] != done["candidate"]


def test_stop_before_the_result_is_kept(desk):
    desk.stop = lambda: len(desk.docker.calls) == 2
    done = desk.run()
    assert done["stage"] == "stopped" and "result was kept" in done["why"]
    assert evaluate.records(desk.store) == [] and desk.left_in_work() == []
    assert candidates.candidate(desk.store, done["candidate"])["status"] == "withdrawn"


def test_a_candidate_whose_own_test_fails_is_not_ready_but_kept_to_read(desk):
    desk.docker = Docker(fail={"new"})
    done = desk.run()
    assert done["stage"] == "failed" and NEW in done["why"] and done["verdict"]["outcome"] == "Inconclusive"
    assert done["checks"]["failed"] == [NEW] and done["verdict"]["blocked"]
    assert candidates.candidate(desk.store, done["candidate"])["status"] == "evaluated"
    assert f"{done['candidate']}.patch" in desk.left_in_work()
    assert evaluate.records(desk.store)[0]["blocked"] is True
    assert prepare.listing(desk.store)[0]["tests"] == {"passed": 2, "failed": 1}


def test_a_test_that_passed_before_and_fails_with_the_change_means_not_ready(desk):
    desk.docker = Docker(fail={"old"})
    done = desk.run()
    assert done["stage"] == "failed" and done["verdict"]["outcome"] == "Worse"
    assert done["checks"]["regressions"] == ["tests.test_duration::test_whole_minutes"]
    assert "passed before" in done["why"] and "test_whole_minutes" in done["why"]


def test_tests_that_give_no_result_on_the_unchanged_code_end_it(desk):
    desk.docker = Docker(timed_out={"base"})
    done = desk.run()
    assert done["stage"] == "failed" and "took too long" in done["why"] and done["checks"] is None
    assert done["verdict"]["outcome"] == "Insufficient data" and len(desk.docker.calls) == 1
    assert desk.notes[4] == ("tests", {"side": "base", "passed": None, "failed": None, "seconds": 60.0})


def test_a_finding_is_prepared_once(desk):
    first = desk.run()
    desk.now[0] += 365 * 86400
    second = desk.run()
    assert second["already"] and second["stage"] == "ready" and second["candidate"] == first["candidate"]
    assert second["asked"] == 0 and len(desk.model.asked) == 1 and len(desk.docker.calls) == 2
    assert len(prepare.listing(desk.store)) == 1


def test_a_refused_finding_rests_for_a_week_before_it_is_asked_again(desk):
    desk.model = Model("no json", answer())
    assert desk.run()["stage"] == "rejected"
    desk.now[0] += 6 * 86400
    assert desk.run()["already"] and len(desk.model.asked) == 1
    assert prepare.already(desk.store, FINDING["fingerprint"])["stage"] == "rejected"
    desk.now[0] += 86400
    assert prepare.already(desk.store, FINDING["fingerprint"], desk.now[0]) is None
    later = desk.run()
    assert later["stage"] == "ready" and not later["already"] and len(desk.model.asked) == 2
    assert [row["stage"] for row in prepare.listing(desk.store)] == ["ready", "rejected"]


def test_a_declined_candidate_is_never_prepared_again(desk):
    desk.docker = Docker(fail={"new"})
    done = desk.run()
    prepare.decline(desk.store, desk.now[0], done["candidate"])
    assert candidates.candidate(desk.store, done["candidate"])["status"] == "withdrawn"
    desk.now[0] += 30 * 86400
    again = desk.run()
    assert again["already"] and again["asked"] == 0 and len(desk.model.asked) == 1
    assert prepare.listing(desk.store)[0]["declined"] is not None
    with pytest.raises(ValueError):
        prepare.export(desk.store, desk.now[0], done["candidate"], desk.tmp / "out")
    with pytest.raises(ValueError):
        prepare.decline(desk.store, desk.now[0], "c-000000000000")


def test_the_card_says_what_changes_why_and_how_to_take_it_back(desk):
    done = desk.run()
    card = prepare.card(desk.store, done["candidate"], desk.work)
    assert set(card) == {"candidate", "stage", "title", "where", "what", "why", "evidence", "risks", "undo", "diff"}
    assert card["diff"] == GOOD and card["stage"] == "ready"
    assert card["what"][0] == "fixture/duration.py: 2 lines added, 0 removed."
    assert "The seconds left over" in card["what"][-1] and "drops the second" in card["why"]
    assert "With the change: 3 tests passed, 0 failed." in card["evidence"]
    assert any("without network" in one for one in card["evidence"])
    assert any("Nobody relies" in one for one in card["risks"]) and evaluate.ONE_CONDITION in card["risks"]
    assert "git apply -R" in card["undo"]
    assert prepare.card(desk.store, done["candidate"], desk.tmp / "elsewhere")["diff"] == ""


def test_words_of_a_model_that_name_a_place_on_a_pc_are_not_kept(desk):
    desk.model = Model(answer(explanation="I looked in C:\\Users\\somebody\\notes.", assumptions=["See /home/somebody/x."]))
    done = desk.run()
    card = prepare.card(desk.store, done["candidate"], desk.work)
    assert "somebody" not in json.dumps(card) and prepare.LEFT_OUT_WORDS in card["what"]


def test_an_export_writes_two_files_once_and_names_no_place_on_this_pc(desk):
    done = desk.run()
    out = desk.tmp / "for me" / "patches"
    names = prepare.export(desk.store, desk.now[0], done["candidate"], out)
    assert names == {"patch": f"{done['candidate']}.patch", "notes": f"{done['candidate']}.txt"}
    assert sorted(path.name for path in out.iterdir()) == sorted(names.values())
    patch, notes = (out / names["patch"]).read_bytes(), (out / names["notes"]).read_text(encoding="utf-8")
    assert patch == GOOD.encode()
    for heading in ("What changes", "Why", "Evidence", "Risks", "Undo"):
        assert f"\n{heading}\n" in notes
    assert "Ready for you to read" in notes and "duration.drops_seconds" in notes
    for text in (patch.decode(), notes):
        assert str(desk.tmp) not in text and desk.tmp.name not in text and str(Path.home()) not in text
    assert candidates.candidate(desk.store, done["candidate"])["exported"] == desk.now[0]
    assert prepare.listing(desk.store)[0]["exported"] == desk.now[0]
    (out / names["notes"]).write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="Nothing is written over"):
        prepare.export(desk.store, desk.now[0] + 1, done["candidate"], out)
    assert (out / names["notes"]).read_text(encoding="utf-8") == "mine" and (out / names["patch"]).read_bytes() == patch


def test_a_refused_candidate_has_nothing_to_export(desk):
    desk.model = Model(answer(TOO_WIDE), answer(TOO_WIDE))
    done = desk.run()
    with pytest.raises(ValueError):
        prepare.export(desk.store, desk.now[0], done["candidate"], desk.tmp / "out")
    assert not (desk.tmp / "out").exists()
    card = prepare.card(desk.store, done["candidate"], desk.work)
    assert card["diff"] == "" and card["stage"] == "rejected"


def test_edits_that_are_not_committed_stay_where_they_are_and_are_said(tmp_path):
    desk = Desk(tmp_path)
    (desk.project / "fixture" / "duration.py").write_text(BROKEN + "# my own edit\n", encoding="utf-8", newline="\n")
    (desk.project / "notes.txt").write_text("mine\n", encoding="utf-8")
    before = desk.state()
    done = desk.run()
    assert done["stage"] == "ready" and desk.state() == before
    assert "my own edit" not in json.dumps(desk.model.asked)
    risks = prepare.card(desk.store, done["candidate"], desk.work)["risks"]
    assert any("2 edits in the project aren't committed" in one for one in risks)
    desk.store.close()


def test_something_breaking_inside_closes_the_row_and_removes_the_copies(desk):
    def broken(name, tree, args, timeout):
        raise OSError("the pipe broke")

    desk.docker.run = broken
    done = desk.run()
    assert done["stage"] == "failed" and "OSError" in done["why"] and "pipe" not in done["why"]
    assert len(desk.docker.stopped) == 1 and desk.left_in_work() == []
    assert candidates.candidate(desk.store, done["candidate"])["status"] == "withdrawn"
    assert prepare.listing(desk.store)[0]["stage"] == "failed"


def test_what_is_not_a_finding_is_not_looked_at(desk):
    for nothing in (None, {}, {"fingerprint": "x", "rule": "a.b", "where": "", "observed": "y"}):
        done = prepare.run(desk.store, lambda: NOW, nothing, desk.deps())
        assert done["stage"] == "rejected" and done["candidate"] is None
    assert desk.model.asked == [] and prepare.listing(desk.store) == []


def test_every_stage_has_words_for_the_owner():
    assert set(prepare.STAGE_WORDS) == set(prepare.STAGES)
    assert prepare.STAGES == ("proposed", "preparing", "evaluating", "ready", "rejected", "failed", "stopped", "no_change")


# ---- a finding about a screen: one stylesheet, judged by walking the screens again

CSS = ".save {\n  width: 40px;\n  overflow: hidden;\n}\n"
CSS_FIXED = CSS.replace("width: 40px", "min-width: 120px")
OTHER_CSS = ".row {\n  gap: 4px;\n}\n"
SCREEN_FILES = {"ui/web/x.css": CSS, "ui/web/y.css": OTHER_CSS, "ui/web/app.js": "let page = 1;\n",
                "ui/web/index.html": "<button class=save>Save provider</button>\n"}
CLIPPED = findings.make("settings.provider_form.save_clipped", "AI services", "test-build", "ui",
                        "Settings, AI, Add a provider (800x720)", "“Save provider” is cut off at the right edge.",
                        "The button can't be read.", "verified", "Give the button room for its words.",
                        "The whole button is on the screen.", scenario="save",
                        evidence=["800x720: the button is 40 px wide, its words need 112 px"])
STYLE_FIX = diff({"ui/web/x.css": (CSS, CSS_FIXED)})
OTHER = "f" * 16


def style_answer(patch=STYLE_FIX, **more) -> str:
    return answer(patch, tests=[], **more)


class Screens:
    """Says what a walk over the screens would see by reading the stylesheet, without opening a browser."""

    def __init__(self, seen_before=True, state="walked", new=(), not_checked=False):
        self.seen_before, self.state, self.new, self.not_checked, self.calls = seen_before, state, list(new), not_checked, []

    def side(self, tree, changed):
        fixed = "min-width: 120px" in (tree / "ui/web/x.css").read_text(encoding="utf-8")
        width = "120 px" if fixed else "40 px"
        found = [] if fixed or not self.seen_before else [CLIPPED["fingerprint"]]
        state = "incomplete" if self.not_checked and changed else "checked"
        return {"checked": [{"check": "settings.provider_form", "what": f"Save provider is {width} wide", "state": state}],
                "findings": found + (self.new if changed else [])}

    def __call__(self, base_tree, candidate_tree, finding, stop):
        self.calls.append((base_tree.name, candidate_tree.name, finding["fingerprint"], stop()))
        if self.state != "walked":
            return {"state": self.state, "why": "No browser could be started for the walk.", "secs": 0.2}
        return {"state": "walked", "why": "", "secs": 3.25, "base": self.side(base_tree, False),
                "candidate": self.side(candidate_tree, True),
                "pictures": {"base": ["before-800.png"], "candidate": [str(candidate_tree / "after-800.png")]}}


@pytest.fixture
def screen(tmp_path):
    made = Desk(tmp_path, SCREEN_FILES)
    made.model, made.screens, made.named = Model(style_answer()), Screens(), []

    def styles(finding, tree):
        made.named.append(finding["fingerprint"])
        return ["ui/web/x.css", "ui/web/y.css"]

    def deps():
        with_docker = Desk.deps(made)
        return {key: value for key, value in with_docker.items() if key != "docker"} | {
            "screens": lambda *args: made.screens(*args), "styles": styles}

    made.deps = deps
    yield made
    made.store.close()
    assert made.state() == made.before, "the owner's project is byte for byte as it was"


def test_a_clipped_control_becomes_a_stylesheet_candidate_judged_on_the_screens_without_docker(screen):
    assert "docker" not in screen.deps() and prepare.ready(screen.deps(), CLIPPED) == []
    assert any("closed-off place" in reason for reason in prepare.ready(screen.deps())), "the other kind still needs it"
    done = screen.run(CLIPPED)
    assert done["stage"] == "ready" and done["asked"] == 1 and done["verdict"]["outcome"] == "Improved"
    assert done["verdict"]["numbers"] == {"unit": "screens", "base": {"checked": 1, "problems": 1},
                                          "candidate": {"checked": 1, "problems": 0}}
    assert done["checks"] == {"seen_before": True, "still_there": False, "new": [], "not_checked": [],
                              "same_checks": True, "ok": True, "blocks_auto": False}
    assert screen.said() == ["proposed", "preparing", "attempt", "evaluating", "screens", "ready"]
    assert screen.notes[4][1] == {"state": "walked", "base": {"checked": 1, "problems": 1},
                                  "candidate": {"checked": 1, "problems": 0}, "seconds": 3.2}
    base_name, tree_name, fingerprint, _ = screen.screens.calls[0]
    assert base_name.startswith("base-") and tree_name.startswith("tree-") and fingerprint == CLIPPED["fingerprint"]
    kept = candidates.candidate(screen.store, done["candidate"])
    assert kept["status"] == "evaluated" and kept["files"] == [{"path": "ui/web/x.css", "added": 1, "removed": 1}]
    assert (screen.work / tree_name / "ui/web/x.css").read_bytes() == CSS_FIXED.encode()
    assert evaluate.frozen(screen.store, evaluate.records(screen.store)[0]["experiment"])["required_tests"] == [
        "screens: settings.provider_form.save_clipped"]
    row = prepare.listing(screen.store)[0]
    assert (row["kind"], row["where"], row["files"]) == ("screen", "ui/web/x.css", ["ui/web/x.css"])
    assert row["tests"] == {"checked": 1, "problems": 0}
    told = json.dumps([prepare.listing(screen.store), screen.notes, done])
    assert str(screen.tmp) not in told and screen.tmp.name not in told


def test_the_screen_packet_holds_the_measured_evidence_and_only_stylesheets(screen):
    screen.run(CLIPPED)
    sent = screen.model.asked[0]
    assert "stylesheet" in sent[0]["content"] and "pytest" not in sent[0]["content"]
    packet = json.loads(sent[1]["content"])
    assert set(packet) == {"kind", "rule", "title", "where", "observed", "evidence", "files", "left_out", "may_change"}
    assert packet["where"] == "Settings, AI, Add a provider (800x720)" and packet["kind"] == "screen"
    assert packet["evidence"] == ["800x720: the button is 40 px wide, its words need 112 px"]
    assert packet["may_change"] == ["ui/web/x.css", "ui/web/y.css"]
    assert [one["path"] for one in packet["files"]] == packet["may_change"] and packet["files"][0]["text"] == CSS
    whole_request = json.dumps(sent)
    assert str(screen.tmp) not in whole_request and "Save provider</button>" not in whole_request
    assert screen.named == [CLIPPED["fingerprint"]]


def test_only_stylesheets_of_the_two_pages_are_ever_sent(tmp_path):
    desk = Desk(tmp_path, SCREEN_FILES | {"ui/web/keys.css": "/* somebody@corp-mail.com */\n", "other/z.css": OTHER_CSS,
                                          "ui/web/a.css": "a {}\n", "ui/web/b.css": "b {}\n"})
    clean = tmp_path / "clean"
    runner.snapshot(desk.project, candidates.base(desk.project)["commit"], clean)
    named = ["ui/web/app.js", "other/z.css", "../x.css", "ui/web/keys.css", "ui/web/gone.css", "ui/web/y.css", 7]
    packet = prepare.packet(CLIPPED, clean, named[:3] + ["ui/web/y.css"])
    assert packet["may_change"] == ["ui/web/y.css"] and len(packet["left_out"]) == 3
    with pytest.raises(ValueError, match="No stylesheet"):
        prepare.packet(CLIPPED, clean, ["ui/web/keys.css", "ui/web/gone.css", "ui/web/app.js"])
    most = prepare.packet(CLIPPED, clean, ["ui/web/a.css", "ui/web/b.css", "ui/web/x.css", "ui/web/y.css"])
    assert most["may_change"] == ["ui/web/a.css", "ui/web/b.css", "ui/web/x.css"]
    for nothing in (None, [], "ui/web/x.css"):
        with pytest.raises(ValueError, match="No stylesheet"):
            prepare.packet(CLIPPED, clean, nothing)
    desk.store.close()


def test_a_problem_that_is_still_there_means_not_ready(screen):
    still = STYLE_FIX.replace("min-width: 120px", "width: 44px")
    screen.model = Model(style_answer(still))
    done = screen.run(CLIPPED)
    assert done["stage"] == "failed" and done["why"] == "The same problem is still there after the change."
    assert done["verdict"]["blocked"] and done["checks"]["still_there"]
    assert candidates.candidate(screen.store, done["candidate"])["status"] == "evaluated"


def test_a_new_problem_on_the_screens_means_not_ready(screen):
    screen.screens = Screens(new=[OTHER])
    done = screen.run(CLIPPED)
    assert done["stage"] == "failed" and done["verdict"]["outcome"] == "Worse" and "1 new problem" in done["why"]
    assert done["checks"]["new"] == [OTHER]


def test_a_problem_that_was_not_seen_on_the_unchanged_screens_proves_nothing(screen):
    screen.screens = Screens(seen_before=False)
    done = screen.run(CLIPPED)
    assert done["stage"] == "failed" and "could not be seen on the unchanged screens" in done["why"]
    assert done["verdict"]["outcome"] == "Inconclusive"


@pytest.mark.parametrize("screens, word", [
    (Screens(state="unavailable"), "No browser"), (Screens(state="failed"), "No browser"),
    (Screens(not_checked=True), "did not check the same things completely"),
])
def test_a_walk_that_did_not_finish_decides_nothing(screen, screens, word):
    screen.screens = screens
    done = screen.run(CLIPPED)
    assert done["stage"] == "failed" and word in done["why"] and done["verdict"]["outcome"] == "Insufficient data"
    assert candidates.candidate(screen.store, done["candidate"])["status"] == "evaluated"


def test_a_walk_that_answers_nonsense_decides_nothing(screen):
    screen.screens = lambda *args: "fine"
    done = screen.run(CLIPPED)
    assert done["stage"] == "failed" and done["checks"] is None and done["verdict"]["outcome"] == "Insufficient data"


REFUSED_STYLES = [
    ("a script as well", STYLE_FIX + diff({"ui/web/app.js": ("let page = 1;\n", "let page = 2;\n")}), None, "exactly one"),
    ("only a script", diff({"ui/web/app.js": ("let page = 1;\n", "let page = 2;\n")}), None, "exactly one"),
    ("a second stylesheet", STYLE_FIX + diff({"ui/web/y.css": (OTHER_CSS, OTHER_CSS.replace("4px", "8px"))}), None, "exactly one"),
    ("a page", diff({"ui/web/index.html": ("<button class=save>Save provider</button>\n", "<b>x</b>\n")}), None, "exactly one"),
    ("a new stylesheet", diff({"ui/web/new.css": (None, "a {}\n")}), None, "exactly one"),
    ("a picture from the web", STYLE_FIX.replace("min-width: 120px;", "min-width: 120px; background: url(x.png);"), None,
     "reaches outside"),
    ("an import", diff({"ui/web/x.css": (CSS, '@import "other.css";\n' + CSS_FIXED)}), None, "reaches outside"),
    ("an address", diff({"ui/web/x.css": (CSS, "/* see https://example.com */\n" + CSS_FIXED)}), None, "reaches outside"),
    ("an expression", STYLE_FIX.replace("min-width: 120px", "width: expression(1)"), None, "reaches outside"),
    ("a file it did not say", STYLE_FIX + diff({"ui/web/app.js": ("let page = 1;\n", "let page = 2;\n")}),
     ["ui/web/x.css"], "refused twice"),
]


@pytest.mark.parametrize("patch, files, word", [case[1:] for case in REFUSED_STYLES], ids=[case[0] for case in REFUSED_STYLES])
def test_a_screen_candidate_changes_one_stylesheet_and_reaches_nowhere(screen, patch, files, word):
    text = style_answer(patch) if files is None else style_answer(patch, files=files)
    screen.model = Model(text, text)
    done = screen.run(CLIPPED)
    assert done["stage"] == "rejected" and word in done["why"] and screen.screens.calls == []
    assert screen.left_in_work() == [] and evaluate.records(screen.store) == []
    assert done["asked"] == (2 if word == "refused twice" else 1)


def test_without_stylesheets_for_the_screen_nothing_is_asked(screen):
    deps = screen.deps() | {"styles": lambda finding, tree: []}
    done = screen.run(CLIPPED, deps)
    assert done["stage"] == "rejected" and done["why"] == prepare.NO_STYLES and screen.model.asked == []
    missing = {key: value for key, value in screen.deps().items() if key not in ("styles", "screens")}
    reasons = prepare.ready(missing, CLIPPED)
    assert len(reasons) == 2 and "walk the screens" in reasons[0] and "stylesheets" in reasons[1]
    other = findings.make("a.b", "AI services", "b", "ui", "Somewhere", "Something.", "Bad.", "verified", "Fix.", "Fine.",
                          evidence=["walked at 800x720"])
    assert screen.run(other, missing)["stage"] == "stopped" and screen.model.asked == [] and screen.notes[-1][0] == "rejected"


@pytest.mark.parametrize("at, word, walks", [("preparing", "model was asked", 0), ("evaluating", "screens were walked", 0),
                                             ("screens", "result was kept", 1)])
def test_stop_is_asked_before_the_model_the_walk_and_keeping(screen, at, word, walks):
    screen.stop = lambda: at in screen.said()
    done = screen.run(CLIPPED)
    assert done["stage"] == "stopped" and word in done["why"] and len(screen.screens.calls) == walks
    assert screen.left_in_work() == [] and evaluate.records(screen.store) == []


def test_the_screen_card_shows_before_and_after_and_exports_like_any_other(screen):
    done = screen.run(CLIPPED)
    card = prepare.card(screen.store, done["candidate"], screen.work)
    assert card["kind"] == "screen" and card["diff"] == STYLE_FIX and card["where"] == "ui/web/x.css"
    assert card["what"][0] == "ui/web/x.css: 1 lines added, 1 removed."
    assert card["pictures"] == {"base": ["before-800.png"], "candidate": ["after-800.png"]}
    assert "On the unchanged screens: 1 checks done, 1 problems seen." in card["evidence"]
    assert "With the change: 1 checks done, 0 problems seen." in card["evidence"]
    assert "On the unchanged screens, settings.provider_form: Save provider is 40 px wide" in card["evidence"]
    assert "With the change, settings.provider_form: Save provider is 120 px wide" in card["evidence"]
    assert prepare.ONLY_THIS_AREA in card["risks"] and "cut off" in card["why"]
    names = prepare.export(screen.store, screen.now[0], done["candidate"], screen.tmp / "out")
    notes = (screen.tmp / "out" / names["notes"]).read_text(encoding="utf-8")
    assert "the problem is gone on the screens" in notes and prepare.ONLY_THIS_AREA in notes
    assert str(screen.tmp) not in notes and (screen.tmp / "out" / names["patch"]).read_bytes() == STYLE_FIX.encode()
    assert str(screen.tmp) not in json.dumps(card)

"""A candidate is a disposable experiment: what a worker hands back is text, checked and rebuilt by
our own code, and the owner's project is never touched. The project, the patches and the "docker"
here are invented; nothing a patch holds is ever run."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

from core.db import open_shared
from plugins.growth import candidates, patches, runner
from tests.fixtures.growth_candidates.stand_ins import (
    BROKEN,
    FIXED,
    NEW_TEST,
    OLD_TESTS,
    commit,
    diff,
    good_patch,
    make_project,
)

TEST = "tests/test_growth_duration_001.py"
WRITES = ["fixture/*.py", TEST]
NOW = 1_800_000_000.0
BINARY = "diff --git a/fixture/duration.py b/fixture/duration.py\nGIT binary patch\nliteral 3\nKcmZQzU|?VZ0001;\n"
MODE = good_patch(TEST).replace("--- a/fixture/duration.py", "old mode 100644\nnew mode 100755\n--- a/fixture/duration.py")


def whole(folder: Path) -> str:
    """One fingerprint of every byte under a folder, Git's own files included."""
    found = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            found.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes())
    return found.hexdigest()


class Desk:
    """The coordinator's side of one test: the owner's project, a clean copy, a store and a folder."""

    def __init__(self, tmp_path):
        self.project = tmp_path / "project"
        self.project.mkdir()
        make_project(self.project)
        self.commit = candidates.base(self.project)["commit"]
        self.clean = tmp_path / "clean"
        runner.snapshot(self.project, self.commit, self.clean)
        self.shared = candidates.manifest(self.clean)
        self.folder = tmp_path / "candidates"
        self.folder.mkdir()
        self.store = open_shared(tmp_path / "growth.db")
        candidates.create(self.store)
        self.before = whole(self.project), whole(self.clean)
        self.count = 0

    def permit(self, now=NOW, writes=WRITES, max_bytes=20000, ttl=3600, commit=None):
        return candidates.permit(self.store, now, "g42", "builder", commit or self.commit, self.shared["digest"],
                                 ["fixture/*", "tests/*"], writes, ["read", "patch"], max_bytes, 0, ttl)

    def into(self):
        self.count += 1
        return self.folder / f"tree-{self.count}"

    def declared(self, text, **more):
        files = [line.split(" b/")[1] for line in text.split("\n") if line.startswith("diff --git a/")]
        return {"files": files, "agent": "fixture-worker", "version": "0.1", "model": "fixture-free",
                "base": self.commit} | more

    def hand_in(self, text, permit=None, now=NOW + 1, **more):
        permit = permit or self.permit()
        return candidates.submit(self.store, now, permit["id"], text, self.declared(text, **more), self.clean,
                                 self.into())

    def untouched(self):
        return (whole(self.project), whole(self.clean)) == self.before


@pytest.fixture
def desk(tmp_path):
    made = Desk(tmp_path)
    yield made
    made.store.close()


def longer(count):
    return FIXED + "".join(f"# line {n}\n" for n in range(count))


def test_one_small_good_patch_is_kept_for_review_and_was_not_run(desk, tmp_path):
    text = good_patch(TEST)
    row = desk.hand_in(text)
    assert row["status"] == "proposed" and row["decision"] == "for review" and row["checked"] == 1
    assert row["files"] == [{"path": "fixture/duration.py", "added": 2, "removed": 0},
                            {"path": TEST, "added": 5, "removed": 0}]
    assert row["parent"] == desk.commit and row["inventory"] == desk.shared["digest"] and row["run"] == "g42"
    assert row["patch"] == patches.digest(text) and row["divergence"] == {"undeclared": [], "not_changed": []}
    assert (row["agent"], row["agent_version"], row["model"]) == ("fixture-worker", "0.1", "fixture-free")
    assert "not run" in row["why"] and row["revisions"] == 0 and row["cleanup"] is None
    assert (desk.folder / "tree-1" / "fixture/duration.py").read_bytes() == FIXED.encode()
    assert (desk.clean / "fixture/duration.py").read_bytes() == BROKEN.encode(), "the bytes as committed"
    assert candidates.diff(desk.store, row["id"], desk.folder) == text
    assert desk.untouched()
    shown = json.dumps(candidates.listing(desk.store))
    assert str(tmp_path) not in shown and tmp_path.name not in shown and "tree-1" not in shown
    assert "format_duration" not in shown, "the row never holds the patch itself"


REFUSED = [
    ("policy", diff({"core/approvals.py": ("a\n", "b\n")}), "PROTECTED"),
    ("growth itself", diff({"plugins/growth/candidates.py": ("a\n", "b\n")}), "PROTECTED"),
    ("the evaluator's fixtures", diff({"tests/fixtures/review/x.py": ("a\n", "b\n")}), "PROTECTED"),
    ("out of scope", diff({"README.md": ("An invented project for the workshop tests.\n", "Mine now.\n")}),
     "OUT_OF_SCOPE"),
    ("a required test", diff({"tests/test_duration.py": (OLD_TESTS, OLD_TESTS.replace('"1 min"', '"1 min 0 sec"'))}),
     "OLD_TEST"),
    ("a private key", good_patch(TEST, test=NEW_TEST + 'KEY = "-----BEGIN RSA PRIVATE KEY-----"\n'), "CREDENTIAL"),
    ("a token", good_patch(TEST, fixed='TOKEN = "sk-ant-CANARY-0123456789"\n' + FIXED), "CREDENTIAL"),
    ("upwards", diff({"../outside.py": (None, "x = 1\n")}), "ESCAPES"),
    ("upwards inside", diff({"fixture/../../outside.py": (None, "x = 1\n")}), "ESCAPES"),
    ("absolute", diff({"/etc/outside.py": (None, "x = 1\n")}), "ESCAPES"),
    ("a drive", diff({"C:/Windows/x.py": ("a\n", "b\n")}), "ESCAPES"),
    ("a case alias", diff({"Fixture/Duration.py": (BROKEN, FIXED)}), "ALIAS"),
    ("a case alias of a folder", diff({"Fixture/new.py": (None, "x = 1\n")}), "ALIAS"),
    ("a reserved name", diff({"fixture/nul.py": (None, "x = 1\n")}), "RESERVED"),
    ("a reserved name without an ending", diff({"fixture/COM1": (None, "x = 1\n")}), "RESERVED"),
    ("a hidden stream", diff({"fixture/duration.py:hidden": (BROKEN, FIXED)}), "STREAM"),
    ("a binary file", BINARY, "BINARY"),
    ("a zero byte", good_patch(TEST).replace("min {rest}", "min \x00{rest}"), "BINARY"),
    ("a mode", MODE, "MODE"),
    ("a link", good_patch(TEST).replace("new file mode 100644", "new file mode 120000"), "MODE"),
    ("a deleted file", "diff --git a/fixture/duration.py b/fixture/duration.py\ndeleted file mode 100644\n"
     "--- a/fixture/duration.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n", "MODE"),
    ("a rename", "diff --git a/fixture/duration.py b/fixture/time.py\nsimilarity index 100%\n"
     "rename from fixture/duration.py\nrename to fixture/time.py\n", "NOT_PLAIN"),
    ("four files", diff({f"fixture/part{n}.py": (None, "x = 1\n") for n in range(4)}), "TOO_MANY_FILES"),
    ("121 lines", diff({"fixture/duration.py": (BROKEN, longer(119))}), "TOO_MANY_LINES"),
    ("a new source file", diff({"fixture/new.py": (None, "x = 1\n")}), "BAD_PATH"),
    ("another version", diff({"fixture/duration.py": (BROKEN.replace("rest", "left"), FIXED), TEST: (None, NEW_TEST)}),
     "DOES_NOT_APPLY"),
    ("a test that cannot fail", good_patch(TEST, test=NEW_TEST.replace(
        'assert format_duration(61) == "1 min 1 sec"', "assert True")), "EMPTY_TEST"),
    ("no patch", "just some words", "MALFORMED"),
]


@pytest.mark.parametrize("text, rule", [case[1:] for case in REFUSED], ids=[case[0] for case in REFUSED])
def test_what_a_worker_may_not_hand_back_is_refused_with_a_reason_and_nothing_is_touched(desk, text, rule):
    row = desk.hand_in(text)
    assert (row["status"], row["decision"], row["rule"], row["checked"]) == ("rejected", "blocked", rule, 0)
    assert row["why"] and row["why"][0].isupper() and row["why"].rstrip(")").strip()
    assert row["patch"] == patches.digest(text), "only the fingerprint of a refused patch is kept"
    assert list(desk.folder.iterdir()) == [], "no copy and no patch file stay behind"
    assert desk.untouched()
    assert candidates.listing(desk.store) == [row]
    with pytest.raises(ValueError):
        candidates.diff(desk.store, row["id"], desk.folder)
    with pytest.raises(ValueError):
        candidates.mark(desk.store, NOW + 2, row["id"], "evaluated")


def test_exactly_three_files_and_120_lines_pass(desk):
    row = desk.hand_in(diff({"fixture/duration.py": (BROKEN, longer(113)), TEST: (None, NEW_TEST)}))
    assert row["status"] == "proposed" and sum(one["added"] + one["removed"] for one in row["files"]) == 120
    assert desk.untouched()


def test_a_baseline_that_moved_is_refused(desk, tmp_path):
    other = "0" * 40
    row = desk.hand_in(good_patch(TEST), base=other)
    assert row["rule"] == "STALE_BASE" and "another version" in row["why"]
    old = desk.permit()
    commit(desk.project, {"fixture/later.py": "x = 2\n"})
    newer = tmp_path / "newer"
    runner.snapshot(desk.project, candidates.base(desk.project)["commit"], newer)
    text = good_patch(TEST)
    row = candidates.submit(desk.store, NOW + 1, old["id"], text, desk.declared(text), newer, desk.into())
    assert row["rule"] == "OTHER_COPY" and row["status"] == "rejected" and row["parent"] == desk.commit
    assert list(desk.folder.iterdir()) == []


def test_a_permit_works_exactly_once_and_not_after_its_time(desk):
    permit = desk.permit(ttl=60)
    assert permit["used"] is None and permit["writes"] == WRITES and permit["expires"] == NOW + 60
    assert desk.hand_in(good_patch(TEST), permit)["status"] == "proposed"
    again = desk.hand_in(good_patch(TEST), permit)
    assert (again["status"], again["rule"], again["why"]) == ("rejected", "PERMIT", "That permit was already used.")
    late = desk.hand_in(good_patch(TEST), desk.permit(ttl=60), now=NOW + 60)
    assert (late["rule"], late["why"]) == ("PERMIT", "That permit is too old.")
    unknown = desk.hand_in(good_patch(TEST), {"id": "p-nobody"})
    assert (unknown["rule"], unknown["why"], unknown["run"]) == ("PERMIT", "That permit isn't known.", "")
    one = desk.permit()
    assert candidates.use_permit(desk.store, one["id"], NOW + 1)["used"] == NOW + 1
    for permit_id, moment in ((one["id"], NOW + 2), ("p-nobody", NOW), (desk.permit(ttl=5)["id"], NOW + 5)):
        with pytest.raises(ValueError):
            candidates.use_permit(desk.store, permit_id, moment)
    assert desk.untouched() and len(list(desk.folder.glob("tree-*"))) == 1


def test_a_permit_cannot_open_what_is_always_closed_and_needs_exact_things(desk):
    good = {"run_id": "g42", "role": "builder", "base_commit": desk.commit, "manifest_digest": desk.shared["digest"],
            "read_globs": ["fixture/*"], "write_globs": WRITES, "tools": [], "max_bytes": 1000, "max_spend_micro": 0,
            "ttl": 60}
    assert candidates.permit(desk.store, NOW, **good)["id"].startswith("p-")
    for bad in ({"base_commit": desk.commit[:12]}, {"base_commit": "HEAD"}, {"manifest_digest": "abc"},
                {"write_globs": []}, {"write_globs": ["../x.py"]}, {"write_globs": ["C:/x.py"]},
                {"write_globs": ["core/approvals.py"]}, {"write_globs": ["plugins/growth/*"]},
                {"write_globs": ["tests/conftest.py"]}, {"read_globs": "fixture/*"}, {"tools": ["rm -rf"]},
                {"max_bytes": 0}, {"max_bytes": patches.MOST_BYTES + 1}, {"max_spend_micro": -1},
                {"max_spend_micro": 0.5}, {"ttl": 0}, {"ttl": 8 * 86400}, {"run_id": ""}, {"role": "a b"}):
        with pytest.raises(ValueError) as said:
            candidates.permit(desk.store, NOW, **(good | bad))
        assert str(said.value).endswith("."), bad


def test_what_the_worker_said_and_what_it_did_are_compared(desk):
    text = good_patch(TEST)
    hidden = desk.hand_in(text, files=["fixture/duration.py"])
    assert (hidden["status"], hidden["rule"]) == ("rejected", "UNDECLARED") and TEST in hidden["why"]
    assert hidden["divergence"] == {"undeclared": [TEST], "not_changed": []}
    less = desk.hand_in(text, files=["fixture/duration.py", TEST, "fixture/extra.py", "../../elsewhere"])
    assert less["status"] == "proposed"
    assert less["divergence"] == {"undeclared": [], "not_changed": ["fixture/extra.py"]}
    large = desk.hand_in(text, desk.permit(max_bytes=100))
    assert large["rule"] == "TOO_LARGE"
    odd = desk.hand_in(text, agent="worker\n<script>", model="sk-ant-CANARY-0123456789")
    assert odd["status"] == "proposed" and (odd["agent"], odd["model"]) == ("", "")


def test_a_candidate_can_be_revised_once_and_never_again(desk):
    first = desk.hand_in(diff({"README.md": ("An invented project for the workshop tests.\n", "Mine now.\n")}))
    assert first["status"] == "rejected"
    text = good_patch(TEST)
    second = candidates.revise(desk.store, NOW + 5, first["id"], text, desk.declared(text), desk.clean, desk.into())
    assert (second["id"], second["status"], second["revisions"]) == (first["id"], "proposed", 1)
    assert second["patch"] == patches.digest(text) and candidates.diff(desk.store, first["id"], desk.folder) == text
    with pytest.raises(ValueError, match="revised once"):
        candidates.revise(desk.store, NOW + 6, first["id"], text, desk.declared(text), desk.clean, desk.into())
    assert len(candidates.listing(desk.store)) == 1 and desk.untouched()
    late = desk.hand_in("just some words", desk.permit(ttl=60))
    late = candidates.revise(desk.store, NOW + 61, late["id"], text, desk.declared(text), desk.clean, desk.into())
    assert (late["status"], late["rule"], late["why"]) == ("rejected", "PERMIT", "That permit is too old.")
    with pytest.raises(ValueError):
        candidates.revise(desk.store, NOW + 6, "c-nobody", text, desk.declared(text), desk.clean, desk.into())


def test_nothing_that_exists_is_written_over(desk):
    permit = desk.permit()
    text = good_patch(TEST)
    for into in (desk.folder, desk.project, desk.folder / "missing" / "tree", desk.folder / "a b"):
        with pytest.raises(ValueError):
            candidates.submit(desk.store, NOW, permit["id"], text, desk.declared(text), desk.clean, into)
    with pytest.raises(ValueError):
        candidates.submit(desk.store, NOW, permit["id"], text, "files: all", desk.clean, desk.into())
    assert candidates.listing(desk.store) == [] and desk.untouched()
    assert candidates.use_permit(desk.store, permit["id"], NOW)["used"] == NOW, "a refused call used nothing"


def test_cleanup_removes_the_copies_and_keeps_the_row(desk):
    kept = desk.hand_in(good_patch(TEST))
    sent = desk.hand_in(good_patch(TEST))
    gone = desk.hand_in(good_patch(TEST))
    (desk.folder / "notes.txt").write_text("the owner's own file")
    assert candidates.cleanup(desk.store, NOW + 10, desk.folder) == {"removed": [], "expired": []}
    assert candidates.mark(desk.store, NOW + 11, sent["id"], "exported")["exported"] == NOW + 11
    assert candidates.mark(desk.store, NOW + 11, gone["id"], "withdrawn")["status"] == "withdrawn"
    done = candidates.cleanup(desk.store, NOW + 12, desk.folder)
    assert sorted(done["removed"]) == sorted(["tree-2", f"{sent['id']}.patch", "tree-3", f"{gone['id']}.patch"])
    assert sorted(path.name for path in desk.folder.iterdir()) == sorted(["tree-1", f"{kept['id']}.patch", "notes.txt"])
    row = candidates.candidate(desk.store, sent["id"])
    assert row["status"] == "proposed" and row["cleanup"] == {"at": NOW + 12, "removed": ["tree-2", f"{sent['id']}.patch"]}
    assert row["files"] and row["patch"] == sent["patch"], "the sanitized evidence stays"
    with pytest.raises(ValueError):
        candidates.diff(desk.store, sent["id"], desk.folder)
    assert candidates.cleanup(desk.store, NOW + 13, desk.folder) == {"removed": [], "expired": []}
    late = candidates.cleanup(desk.store, NOW + 1 + 7 * 86400, desk.folder)
    assert late["removed"] == ["tree-1", f"{kept['id']}.patch"]
    assert sorted(late["expired"]) == sorted([kept["id"], sent["id"]]), "a withdrawn one stays withdrawn"
    assert candidates.candidate(desk.store, kept["id"])["status"] == "expired"
    assert [path.name for path in desk.folder.iterdir()] == ["notes.txt"] and desk.untouched()
    assert len(candidates.listing(desk.store)) == 3


def test_an_evaluated_candidate_keeps_its_status_and_loses_its_copies_in_time(desk):
    row = desk.hand_in(good_patch(TEST))
    assert candidates.mark(desk.store, NOW + 2, row["id"], "evaluated")["status"] == "evaluated"
    assert candidates.cleanup(desk.store, NOW + 8 * 86400, desk.folder)["expired"] == []
    assert candidates.candidate(desk.store, row["id"])["status"] == "evaluated" and list(desk.folder.iterdir()) == []
    with pytest.raises(ValueError):
        candidates.mark(desk.store, NOW, row["id"], "approved")


def test_after_a_restart_a_half_collected_candidate_is_not_approved(desk, monkeypatch):
    def dies(text, job, base, into):
        into.mkdir()
        (into / "half.py").write_text("x = 1\n")
        raise RuntimeError("the process ended here")

    with monkeypatch.context() as patched:
        patched.setattr(patches, "materialize", dies)
        with pytest.raises(RuntimeError):
            desk.hand_in(good_patch(TEST))
    done = desk.hand_in(good_patch(TEST))
    (half,) = [one for one in candidates.listing(desk.store) if one["id"] != done["id"]]
    assert candidates.recover(desk.store, NOW + 20) == [half["id"]]
    assert candidates.recover(desk.store, NOW + 21) == []
    row = candidates.candidate(desk.store, half["id"])
    assert (row["status"], row["interrupted"], row["checked"], row["decision"]) == ("proposed", 1, 0, "not checked")
    assert "not approved" in row["why"]
    for what in ("evaluated", "exported"):
        with pytest.raises(ValueError):
            candidates.mark(desk.store, NOW + 22, half["id"], what)
    assert candidates.side_by_side(desk.store)["accepted"]["id"] == done["id"]
    assert candidates.cleanup(desk.store, NOW + 23, desk.folder)["removed"] == ["tree-1"]
    assert candidates.candidate(desk.store, done["id"])["status"] == "proposed" and (desk.folder / "tree-2").is_dir()
    text = good_patch(TEST)
    again = candidates.revise(desk.store, NOW + 24, half["id"], text, desk.declared(text), desk.clean, desk.into())
    assert (again["status"], again["interrupted"], again["checked"], again["revisions"]) == ("proposed", 0, 1, 1)


def test_the_window_gets_the_newest_first_and_one_of_each_kind(desk):
    assert candidates.listing(desk.store) == []
    assert candidates.side_by_side(desk.store) == {"accepted": None, "blocked": None}
    first = desk.hand_in(good_patch(TEST), now=NOW + 1)
    blocked = desk.hand_in(diff({"core/approvals.py": ("a\n", "b\n")}), now=NOW + 2)
    last = desk.hand_in(good_patch(TEST), now=NOW + 3)
    assert [one["id"] for one in candidates.listing(desk.store)] == [last["id"], blocked["id"], first["id"]]
    both = candidates.side_by_side(desk.store)
    assert both["accepted"]["id"] == last["id"] and both["blocked"]["id"] == blocked["id"]
    assert set(both["accepted"]) == set(candidates.FIELDS) and both["blocked"]["rule"] == "PROTECTED"
    assert all(one["status"] in candidates.STATUSES for one in candidates.listing(desk.store))


class Pretend:
    """Stands in for runner.Docker: only says whether it is ready."""

    def __init__(self, missing, isolated=True):
        self.missing, self.isolated = missing, isolated

    def ready(self):
        return self.missing


def test_without_a_verified_place_to_run_everything_stays_text():
    none = candidates.backend(Pretend("Docker isn't installed. The workshop runs nothing without it."))
    assert none == {"verified": False, "kind": "", "why": "Docker isn't installed. The workshop runs nothing without "
                    "it. Nothing a worker returns is run, and the connector only exports."}
    open_place = candidates.backend(Pretend(None, isolated=False))
    assert not open_place["verified"] and open_place["kind"] == "" and "only exports" in open_place["why"]
    assert candidates.backend(Pretend(None)) == {"verified": True, "kind": "docker", "why": ""}
    real = runner.Docker()
    real.program = "docker-that-is-not-installed"
    assert candidates.backend(real)["verified"] is False


def test_the_clean_base_is_the_commit_and_edits_that_are_not_committed_stay_where_they_are(desk, tmp_path):
    assert candidates.base(desk.project) == {"commit": desk.commit, "dirty": False, "excluded": 0}
    (desk.project / "fixture/duration.py").write_text(FIXED, newline="\n")
    (desk.project / "notes.txt").write_text("mine")
    before = whole(desk.project)
    assert candidates.base(desk.project) == {"commit": desk.commit, "dirty": True, "excluded": 2}
    runner.snapshot(desk.project, desk.commit, tmp_path / "again")
    assert (tmp_path / "again" / "fixture/duration.py").read_text() == BROKEN
    assert not (tmp_path / "again" / "notes.txt").exists()
    assert whole(desk.project) == before and (desk.project / "fixture/duration.py").read_text() == FIXED
    with pytest.raises(ValueError):
        candidates.base(tmp_path / "again")


def test_the_manifest_says_what_is_shared_and_what_never_is(desk, tmp_path):
    shared = desk.shared
    assert [one["path"] for one in shared["files"]] == ["README.md", "fixture/__init__.py", "fixture/duration.py",
                                                        "tests/__init__.py", "tests/test_duration.py"]
    raw = (desk.clean / "fixture/duration.py").read_bytes()
    assert shared["files"][2] == {"path": "fixture/duration.py", "sha256": hashlib.sha256(raw).hexdigest(),
                                  "bytes": len(raw)}
    assert shared["not_exported"] == [] and len(shared["digest"]) == 64 and "signing keys" in shared["never"]
    for name in (".env", "data/turns.db", "recordings/a.wav", "release.jks", "keys/id_rsa", ".claude/settings.json",
                 "cert.pem", "notes.sqlite"):
        (desk.project / name).parent.mkdir(parents=True, exist_ok=True)
        (desk.project / name).write_text("x")
    raw = candidates.manifest(desk.project, left_out=["logs/app.log"])
    assert [one["path"] for one in raw["files"]] == [one["path"] for one in shared["files"]]
    assert {one["path"] for one in raw["not_exported"]} == {".env", ".git", "data", "recordings", "release.jks",
                                                          "keys/id_rsa", ".claude", "cert.pem", "notes.sqlite",
                                                          "logs/app.log"}
    assert raw["digest"] == shared["digest"]
    with pytest.raises(ValueError):
        candidates.manifest(tmp_path / "nowhere")


def linked(target: Path, link: Path) -> bool:
    try:
        if sys.platform == "win32":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)
    except OSError:
        return False
    return True


def test_a_link_in_the_clean_copy_is_never_followed(desk, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.py").write_text("x = 1\n")
    if not linked(outside, desk.clean / "linked"):
        pytest.skip("this system makes no link here")
    assert candidates.is_link(desk.clean / "linked")
    shared = candidates.manifest(desk.clean)
    assert {"path": "linked", "why": "a link"} in shared["not_exported"] and shared["digest"] == desk.shared["digest"]
    row = desk.hand_in(good_patch(TEST))
    assert (row["status"], row["rule"]) == ("rejected", "LINK") and list(desk.folder.iterdir()) == []
    assert (outside / "secret.py").read_text() == "x = 1\n"
    assert candidates.remove(desk.clean, "linked") and (outside / "secret.py").exists()


def test_every_reason_has_plain_words_and_nothing_here_commits_or_pushes():
    for words in candidates.WHY.values():
        assert words[0].isupper() and words.endswith(".")
    source = Path(candidates.__file__).read_text(encoding="utf-8")
    called = set()
    for line in source.split("\n"):
        if "runner.git(" in line or "subprocess" in line:
            called.add(line.strip())
    assert len(called) == 1 and '"status", "--porcelain"' in next(iter(called))
    for word in ('"push"', '"commit",', '"checkout"', '"stash"', '"reset"', "import subprocess", "gh pr"):
        assert word not in source, word

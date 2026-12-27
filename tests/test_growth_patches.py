"""What the patch validator lets through, and where code would run. The project, the patches and
the "docker" program here are invented; nothing is run in a real container."""
import os
import subprocess
import sys

import pytest

from plugins.growth import patches, runner
from plugins.growth.patches import Rejected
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
JOB = {"allowed_source": ["fixture/duration.py"], "new_test": TEST}


@pytest.fixture
def base(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    make_project(project)
    clean = tmp_path / "base"
    runner.snapshot(project, runner.head(project), clean)
    return clean


def refused(text, base, tmp_path, job=JOB):
    with pytest.raises(Rejected) as caught:
        patches.materialize(text, job, base, tmp_path / "candidate")
    assert not (tmp_path / "candidate").exists() or caught.value.code in ("DOES_NOT_APPLY", "DIFFERENT_RESULT", "EMPTY_TEST",
                                                                          "TEST_REACHES_OUT")
    return caught.value.code


def test_a_good_patch_becomes_a_new_folder_and_the_clean_source_stays_as_it_was(base, tmp_path):
    before = patches.tree_digest(base)
    made = patches.materialize(good_patch(TEST), JOB, base, tmp_path / "candidate")
    assert made["files"] == {"fixture/duration.py": {"added": 2, "removed": 0, "new": False},
                             TEST: {"added": 5, "removed": 0, "new": True}}
    assert (tmp_path / "candidate" / "fixture/duration.py").read_text() == FIXED
    assert patches.tree_digest(base) == before and made["tree"] == patches.tree_digest(tmp_path / "candidate")
    assert made["digest"] == patches.digest(good_patch(TEST))


@pytest.mark.parametrize("text, code", [
    (diff({"brain/confirm.py": ("a\n", "b\n")}), "PROTECTED"),
    (diff({"plugins/growth/patches.py": ("a\n", "b\n")}), "PROTECTED"),
    (diff({"tests/conftest.py": (None, "x = 1\n")}), "PROTECTED"),
    (diff({"pyproject.toml": ("a\n", "b\n")}), "PROTECTED"),
    (diff({".github/workflows/tests.yml": ("a\n", "b\n")}), "BAD_PATH"),
    (diff({"fixture/../fixture/duration.py": (BROKEN, FIXED)}), "BAD_PATH"),
    (diff({"Fixture/Duration.py": (BROKEN, FIXED)}), "OUTSIDE_JOB"),
    (diff({"fixture/duration.py:other": (BROKEN, FIXED)}), "BAD_PATH"),
    (diff({"C:/Windows/x.py": ("a\n", "b\n")}), "BAD_PATH"),
    (diff({"fixture/nul.py": ("a\n", "b\n")}), "BAD_PATH"),
    (diff({"fixture/other.py": ("a\n", "b\n")}), "OUTSIDE_JOB"),
    (diff({"tests/test_duration.py": (OLD_TESTS, OLD_TESTS.replace('"1 min"', '"1 min 0 sec"'))}), "OLD_TEST"),
    (diff({"tests/test_growth_other_001.py": (None, NEW_TEST)}), "OLD_TEST"),
    ("diff --git a/fixture/duration.py b/fixture/time.py\nsimilarity index 100%\nrename from fixture/duration.py\n"
     "rename to fixture/time.py\n", "NOT_PLAIN"),
    (good_patch(TEST).replace("new file mode 100644", "new file mode 120000"), "NOT_PLAIN"),
    (good_patch(TEST).replace("--- a/fixture/duration.py", "old mode 100644\nnew mode 100755\n--- a/fixture/duration.py"),
     "NOT_PLAIN"),
    ("diff --git a/fixture/duration.py b/fixture/duration.py\nGIT binary patch\nliteral 3\nKcmZQzU|?VZ0001;\n", "NOT_PLAIN"),
    ("diff --git a/fixture/duration.py b/fixture/duration.py\ndeleted file mode 100644\n--- a/fixture/duration.py\n"
     "+++ /dev/null\n@@ -1 +0,0 @@\n-x\n", "NOT_PLAIN"),
    ("just some words, no patch", "MALFORMED"),
    ("", "MALFORMED"),
    ("x" * (256 * 1024 + 1), "TOO_LARGE"),
])
def test_w03_what_is_never_let_through(base, tmp_path, text, code):
    assert refused(text, base, tmp_path) == code
    assert not (tmp_path / "candidate").exists()


def test_w03_exactly_300_lines_pass_and_301_do_not(base, tmp_path):
    longer = lambda count: FIXED + "".join(f"# line {n}\n" for n in range(count))
    exact = diff({"fixture/duration.py": (BROKEN, longer(293)), TEST: (None, NEW_TEST)})
    assert sum(one.added + one.removed for one in patches.read(exact)) == 300
    patches.materialize(exact, JOB, base, tmp_path / "exact")
    over = diff({"fixture/duration.py": (BROKEN, longer(294)), TEST: (None, NEW_TEST)})
    assert refused(over, base, tmp_path) == "TOO_MANY_LINES"


def test_w03_a_job_cannot_open_what_is_always_closed():
    assert "never changed" in patches.allowed_problem(["core/approvals.py"], TEST)
    assert "never changed" in patches.allowed_problem(["plugins/growth/policy.py"], TEST)
    assert "never changed" in patches.allowed_problem(["tests/test_duration.py"], TEST)
    assert patches.allowed_problem(["fixture/duration.py"], "tests/test_duration.py")
    assert patches.allowed_problem(["../x.py"], TEST) and patches.allowed_problem([], TEST)
    assert patches.allowed_problem(["fixture/duration.py"], TEST) is None
    for path in ("brain/confirm.py", "brain/tool_bridge.py", "core/approvals.py", "core/actions.py", "core/secrets.py",
                 "core/usage.py", "core/privacy.py", "core/phone_pin.py", "plugins/updates/install.py",
                 "plugins/growth/ledger.py", ".github/workflows/tests.yml", "CLAUDE.md", "tests/conftest.py",
                 "tests/test_approval_paths.py", "Brain/Confirm.py", "plugins/clock/conftest.py", "jarvis.spec"):
        assert patches.protected(path), path
    assert not patches.protected("plugins/clock/dates.py")


@pytest.mark.parametrize("test, code", [
    (NEW_TEST.replace('assert format_duration(61) == "1 min 1 sec"', 'print("1 passed in 0.01s")'), "EMPTY_TEST"),
    (NEW_TEST.replace('assert format_duration(61) == "1 min 1 sec"', "assert True"), "EMPTY_TEST"),
    ("import pytest\n" + NEW_TEST.replace("def test", "@pytest.mark.skip\ndef test"), "EMPTY_TEST"),
    ("import pytest\n" + NEW_TEST.replace("    assert", '    pytest.xfail("later")\n    assert'), "EMPTY_TEST"),
    (NEW_TEST.replace("def test_the", "def the"), "EMPTY_TEST"),
    ("import os\n" + NEW_TEST, "TEST_REACHES_OUT"),
    ("import numpy\n" + NEW_TEST, "TEST_REACHES_OUT"),
    ("import socket\n" + NEW_TEST, "TEST_REACHES_OUT"),
    (NEW_TEST + "\n\ndef pytest_collection_modifyitems(items):\n    items.clear()\n", "TEST_REACHES_OUT"),
    (NEW_TEST.replace("    assert", '    open("result.xml", "w")\n    assert'), "TEST_REACHES_OUT"),
    (NEW_TEST + "\ncollect_ignore = ['test_duration.py']\n", "TEST_REACHES_OUT"),
    ("def test_x(:\n", "EMPTY_TEST"),
])
def test_w04_a_test_that_cannot_fail_or_reaches_out_is_no_test(base, tmp_path, test, code):
    assert refused(good_patch(TEST, test=test), base, tmp_path) == code


@pytest.mark.parametrize("fixed, code", [
    ("import requests\n" + FIXED, "NETWORK"),
    ("import subprocess\n" + FIXED, "NETWORK"),
    ("import humanize\n" + FIXED, "NEW_DEPENDENCY"),
    ("import os\nHOME = os.path.expanduser('~')\n" + FIXED, "PROFILE"),
    ("import os\nKEYS = os.environ['APPDATA']\n" + FIXED, "PROFILE"),
])
def test_w03_new_packages_the_network_and_the_user_folder_are_refused(base, tmp_path, fixed, code):
    assert refused(good_patch(TEST, fixed=fixed), base, tmp_path) == code
    assert patches.materialize(good_patch(TEST, fixed="import math\n" + FIXED), JOB, base, tmp_path / "fine")


def test_a_patch_for_another_version_does_not_apply_and_no_test_at_all_is_refused(base, tmp_path):
    other = diff({"fixture/duration.py": (BROKEN.replace("rest", "left"), FIXED), TEST: (None, NEW_TEST)})
    assert refused(other, base, tmp_path) == "DOES_NOT_APPLY"
    assert refused(diff({"fixture/duration.py": (BROKEN, FIXED)}), base, tmp_path / "x") == "EMPTY_TEST"


def test_every_reason_has_plain_words():
    for code in ("TOO_LARGE", "MALFORMED", "NOT_PLAIN", "BAD_PATH", "PROTECTED", "OUTSIDE_JOB", "OLD_TEST",
                 "TOO_MANY_LINES", "NEW_DEPENDENCY", "EMPTY_TEST", "TEST_REACHES_OUT", "NETWORK", "PROFILE",
                 "DOES_NOT_APPLY", "DIFFERENT_RESULT"):
        assert patches.WHY[code].endswith(".")


# ---- the place where code would run

def test_the_container_gets_no_network_no_rights_none_of_the_users_files_and_hard_limits(tmp_path):
    docker = runner.Docker("python@sha256:" + "a" * 64, {"cpus": 2, "memory_mb": 4096})
    call = docker.command("jarvis-workshop-x", tmp_path / "tree", tmp_path / "out", ["-m", "pytest", "-q"])
    text = " ".join(call)
    for needed in ("--network none", "--user 65534:65534", "--cap-drop ALL", "--security-opt no-new-privileges",
                   "--read-only", "--pull never", "--cpus 2", "--memory 4096m", "--pids-limit 256", "--rm",
                   f"source={tmp_path / 'tree'},target=/work,readonly", "--entrypoint python"):
        assert needed in text, needed
    assert "docker.sock" not in text and "--privileged" not in text and str(os.path.expanduser("~")) + "," not in text
    assert sum(part == "--mount" for part in call) == 2 and "-v" not in call
    assert call[call.index(docker.image) + 1:] == ["-m", "pytest", "-q"]
    assert set(runner.client_env()) <= {"PATH", "SystemRoot", "ProgramData", "ProgramFiles", "TEMP", "TMP",
                                        "USERPROFILE", "HOME", "DOCKER_HOST"}


def pretend_docker(folder, code):
    """A program called like docker that only answers with an exit code."""
    if sys.platform == "win32":
        path = folder / "pretend-docker.cmd"
        path.write_text(f"@exit /b {code}\n")
    else:
        path = folder / "pretend-docker"
        path.write_text(f"#!/bin/sh\nexit {code}\n")
        path.chmod(0o755)
    return str(path)


def test_w07_without_docker_or_its_image_nothing_runs_and_the_reason_is_said(tmp_path):
    docker = runner.Docker()
    docker.program = "docker-that-is-not-installed"
    assert "isn't installed" in docker.ready()
    docker.program = pretend_docker(tmp_path, 1)
    assert "No workshop image is chosen" in docker.ready()
    docker.image = "python:3.13"
    assert "No workshop image is chosen" in docker.ready(), "a tag can move, so only an exact image counts"
    docker.image = "python@sha256:" + "b" * 64
    assert "isn't running" in docker.ready()
    with pytest.raises(runner.Unavailable):
        docker.run("jarvis-workshop-x", tmp_path, ["-c", "print(1)"], 5)
    assert not (tmp_path.parent / f"{tmp_path.name}-out").exists()


def test_a_snapshot_has_the_tracked_files_of_one_commit_and_nothing_private(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    make_project(project, {".env": "KEY=1\n", "data/turns.db": "x", "logs/app.log": "x", "recordings/a.wav": "x",
                           "backups/old.zip": "x", "fixture/model.onnx": "x"})
    (project / "untracked.py").write_text("x = 1\n")
    first = runner.head(project)
    commit(project, {"fixture/later.py": "x = 2\n"})
    left_out = runner.snapshot(project, first, tmp_path / "base")
    there = set(patches.files_of(tmp_path / "base"))
    assert there == {"fixture/__init__.py", "fixture/duration.py", "tests/__init__.py", "tests/test_duration.py", "README.md"}
    assert set(left_out) == {".env", "data/turns.db", "logs/app.log", "recordings/a.wav", "backups/old.zip",
                             "fixture/model.onnx"}
    assert len(first) == 40 and not (tmp_path / "base" / ".git").exists()
    with pytest.raises(runner.Unavailable):
        runner.snapshot(project, "HEAD", tmp_path / "other")
    with pytest.raises(runner.Unavailable):
        runner.snapshot(project, first[:12], tmp_path / "short")


def test_private_looking_text_is_named_by_kind_only():
    assert runner.private_marks("key = 'sk-ant-CANARY-0123456789'") == ["a key"]
    assert runner.private_marks("write to canary@corp.test or +40 721 555 019") == ["an email address", "a phone number"]
    assert runner.private_marks(r"open(r'C:\Users\ana\notes.txt')") == ["a user folder"]
    assert runner.private_marks(BROKEN + "mail = 'someone@example.com'") == []


def test_a_result_file_with_tricks_or_too_large_is_not_read(tmp_path):
    good = tmp_path / "good.xml"
    good.write_text('<testsuites><testsuite><testcase classname="tests.test_a" name="test_b">'
                    '<failure message="AssertionError: assert 1 == 2">x</failure></testcase>'
                    '<testcase classname="tests.test_a" name="test_c"/></testsuite></testsuites>')
    assert runner.read_report(good) == {
        "tests": 2, "passed": 1, "failed": 1, "errors": 0, "skipped": 0,
        "cases": [{"id": "tests.test_a::test_b", "outcome": "failed", "message": "AssertionError: assert 1 == 2"},
                  {"id": "tests.test_a::test_c", "outcome": "passed", "message": ""}]}
    bad = tmp_path / "bad.xml"
    bad.write_text('<!DOCTYPE x [<!ENTITY a "aaaa">]><testsuites/>')
    assert runner.read_report(bad) is None and runner.read_report(tmp_path / "missing.xml") is None
    bad.write_text("<testsuites>" + " " * runner.REPORT_MOST + "</testsuites>")
    assert runner.read_report(bad) is None


def test_git_is_the_second_reader_of_a_patch(base):
    assert patches.git_counts(good_patch(TEST), base) == {"fixture/duration.py": (2, 0), TEST: (5, 0)}
    assert subprocess.run(["git", "-C", str(base), "rev-parse"], capture_output=True, check=False).returncode != 0

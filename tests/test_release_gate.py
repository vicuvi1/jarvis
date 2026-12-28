"""A release is published only from a commit whose tests passed in that very run
(scripts/release_gate.py, .github/workflows/release.yml and tests.yml)."""
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts.release_gate import decide

ROOT = Path(__file__).resolve().parent.parent
TAG = "refs/tags/v0.12.3"
A, B = "a" * 40, "b" * 40


def test_green_tests_on_the_tagged_commit_publish():
    publish, why = decide(TAG, "success", A, A, A)
    assert publish and "v0.12.3" in why and A[:12] in why


@pytest.mark.parametrize("tests, tested, tagged, built, word", [
    ("failure", A, A, A, "failure"),
    ("cancelled", A, A, A, "cancelled"),
    ("skipped", A, A, A, "skipped"),
    ("", A, A, A, "missing"),
    ("success", "", A, A, "no commit is known for the tests"),
    ("success", A, A, "", "no commit is known for the installer"),
    ("success", B, A, A, "stale"),       # the tests ran on another commit than the tag
    ("success", A, A, B, "stale"),       # the installer was built from another commit
    ("success", A, B, A, "stale"),       # the tag moved meanwhile
    ("success", "abc", A, A, "no commit"),
    ("Success", A, A, A, "Blocked"),     # only the exact word counts
])
def test_anything_else_blocks(tests, tested, tagged, built, word):
    publish, why = decide(TAG, tests, tested, tagged, built)
    assert not publish and word in why


@pytest.mark.parametrize("ref", ["refs/heads/main", "refs/tags/nightly", "refs/tags/v1.2", "", "refs/tags/v0.12.3-rc1"])
def test_only_a_version_tag_is_a_release(ref):
    publish, why = decide(ref, "success", A, A, A)
    assert not publish and "Not a release" in why


def test_the_exit_code_is_the_answer():
    def run(*args):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "release_gate.py"), *args],
                              capture_output=True, text=True, check=False)

    green = run("--ref", TAG, "--tests", "success", "--tested", A, "--tagged", A, "--built", A)
    red = run("--ref", TAG, "--tests", "failure", "--tested", A, "--tagged", A, "--built", A)
    assert green.returncode == 0 and green.stdout.startswith("Publish v0.12.3")
    assert red.returncode == 1 and red.stdout.startswith("Blocked")
    assert run().returncode == 1


def workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))


def test_the_release_runs_the_same_tests_and_publishes_only_through_the_gate():
    release, tests = workflow("release.yml"), workflow("tests.yml")
    jobs = release["jobs"]
    assert jobs["tests"]["uses"] == "./.github/workflows/tests.yml"
    assert "workflow_call" in tests[True]  # yaml reads the key "on" as True
    assert tests[True]["workflow_call"]["outputs"]["sha"]
    assert release["permissions"] == {"contents": "read"}

    writers = [name for name, job in jobs.items() if (job.get("permissions") or {}).get("contents") == "write"]
    assert writers == ["publish"]
    publish = jobs["publish"]
    assert set(publish["needs"]) == {"tests", "installer"}
    assert "startsWith(github.ref, 'refs/tags/')" in publish["if"]
    steps = [step.get("run", "") for step in publish["steps"]]
    gate = next(index for index, run in enumerate(steps) if "scripts/release_gate.py" in run)
    attach = next(index for index, run in enumerate(steps) if "gh release" in run)
    assert gate < attach
    assert "needs.tests.result" in steps[gate] and "needs.tests.outputs.sha" in steps[gate]
    assert "needs.installer.outputs.sha" in steps[gate] and "^{commit}" in steps[gate]
    assert not any(step.get("continue-on-error") for job in jobs.values() for step in job.get("steps", []))
    for name in ("installer", "tests"):  # nothing but the publish job can touch a release
        assert "gh release" not in str(jobs[name])


def test_a_tag_builds_only_after_green_tests_and_a_branch_build_never_publishes():
    installer = workflow("release.yml")["jobs"]["installer"]
    assert installer["needs"] == "tests"
    assert "needs.tests.result == 'success' || !startsWith(github.ref, 'refs/tags/')" in installer["if"]
    assert any("upload-artifact" in step.get("uses", "") for step in installer["steps"])

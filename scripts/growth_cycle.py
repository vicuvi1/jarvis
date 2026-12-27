"""One whole improvement cycle of Growth's workshop on a made-up project, by hand, to see that the parts
work together for real: a frozen experiment, a proposal from a model that costs nothing, our own rebuild
and checks of it, and both sides measured in a closed-off container.

    python scripts/growth_cycle.py --image python@sha256:<digest> --model-url http://127.0.0.1:8089/v1 \\
        --model qwen2.5-coder-1.5b-instruct [--out <folder>]

It needs two things this script never fetches or starts: a Docker image that is already on this PC, named
exactly (name@sha256:...), and a model server on this PC (an address of this PC only: anything else is
refused, so nothing leaves the PC and nothing can be charged). The profile is an empty temporary one.

What happens, each step by the app's own modules (plugins/growth):
  1. a made-up Git project with one defect and the tests that judge it (stats.py: average([]) crashes)
  2. evaluate.design freezes the experiment before anybody edits: metric, direction, the tests' hash
  3. the baseline is measured in the container, 30 runs (runner.Docker: no network, read-only, no rights)
  4. candidates.permit allows one worker one change to one file of that exact commit
  5. the model is asked once for the corrected file (core.providers.send); the attempt, its tokens and its
     cost of 0 go into Growth's ledger; this script turns the returned file into a patch (git diff)
  6. candidates.submit: our code reads the patch as text, checks it against the permit and rebuilds it
  7. the candidate is measured the same way, 30 runs; evaluate.verdict compares by the frozen design
  8. the verdict is recorded. Nothing is applied to the project: a change to code waits for the owner.
Then what must not work: the same permit a second time, a patch outside the permit, a model that is gone
(no other model is tried), and a second request for work that is already evaluated.

This is not started by anything in the app, and it switches nothing on: modes above Observe stay as they are.
"""
import argparse
import hashlib
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

os.environ.setdefault("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")  # the empty profile has no keys
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost,::1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import providers
from core.db import open_shared
from plugins.growth import candidates, center, evaluate, ledger, runner

RUNS = evaluate.ENOUGH
STATS = '''def average(numbers):
    """The mean of the numbers; 0 for no numbers at all."""
    total = 0
    for number in numbers:
        total += number
    return total / len(numbers)
'''
TESTS = '''import unittest

from stats import average


class Average(unittest.TestCase):
    def test_average_of_numbers(self):
        self.assertEqual(average([2, 4, 6]), 4)

    def test_average_of_nothing_is_zero(self):
        self.assertEqual(average([]), 0)
'''
CONTROL, DEFECT = "test_average_of_numbers", "test_average_of_nothing_is_zero"
ASK = """This Python file has one defect. The test at the end fails with ZeroDivisionError.

stats.py:
```python
{source}```

The failing test:
    self.assertEqual(average([]), 0)

Reply with the whole corrected stats.py in one ```python block and nothing else. Change as little as possible.
Keep the function's name and its docstring. Use no imports."""


def say(step: str, **facts):
    print(json.dumps({"step": step, **facts}, ensure_ascii=False), flush=True)


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=growth", "-c", "user.email=growth@example.invalid",
                           "-c", "core.autocrlf=false", *args], capture_output=True, text=True, check=True)
    return done.stdout


def on_this_pc(address: str) -> bool:
    """Is every address behind this URL this PC itself? Only then nothing leaves it and nothing is billed."""
    host = urlparse(address).hostname or ""
    try:
        found = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except OSError:
        return False
    return bool(found) and all(ipaddress.ip_address(one).is_loopback for one in found)


def measure(docker, tree: Path, name: str, runs: int) -> dict:
    """The tests in the container, `runs` times. One sample a run: how many of the required tests failed."""
    samples, errors, statuses = [], 0, {}
    for number in range(runs):
        result = docker.run(f"{name}-{number}", tree, ["-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"], 120)
        found = dict(re.findall(r"^(test_\w+) \(.*\) \.\.\. (ok|FAIL|ERROR)$", result.log, re.MULTILINE))
        if result.timed_out or set(found) != {CONTROL, DEFECT}:
            errors += 1
            continue
        statuses = {test: "passed" if state == "ok" else "failed" for test, state in found.items()}
        samples.append(sum(state == "failed" for state in statuses.values()))
    return {"samples": samples, "errors": errors, "n": runs, "statuses": statuses, "flaky": len(set(samples)) > 1}


def ask_model(store, run_id: str, provider: dict, source: str, now) -> tuple[str | None, dict]:
    """One request to the model on this PC, written into the ledger whatever comes of it. Gives the file it
    returned (None when it gave none) and the attempt's line."""
    attempt = ledger.attempt(store, now(), run_id, "patch", "This PC", provider["model"], "api", quota="local", price="local")
    ledger.sent(store, attempt, now())
    began = time.monotonic()
    answer = providers.send(provider, {"model": provider["model"], "temperature": 0, "max_tokens": 400,
                                       "messages": [{"role": "user", "content": ASK.format(source=source)}]}, timeout=180)
    took = round((time.monotonic() - began) * 1000)
    if answer["kind"] != "ok":
        ledger.close(store, attempt, now(), "unknown", latency_ms=took)  # sent, and nothing known came back
        return None, {"attempt": attempt, "kind": answer["kind"], "latency_ms": took}
    body = answer["body"]
    ledger.close(store, attempt, now(), "settled", usage=ledger.counts(body.get("usage")), model=str(body.get("model", "")),
                 cash=0, charge_source="a model on this PC", latency_ms=took)
    words = str(((body.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    block = re.search(r"```(?:python)?\n(.*?)```", words, re.DOTALL)
    row = ledger.attempts(store, "WHERE a.attempt_id = ?", (attempt,))[0]
    return (block[1] if block else None), {"attempt": attempt, "kind": "ok", "latency_ms": took, "model": row["model"],
                                           "tokens_in": row["input"], "tokens_out": row["output"], "cash_microusd": row["cash"],
                                           "token_source": row["token_source"]}


def patch_of(base_tree: Path, work: Path, new_source: str) -> str:
    """The returned file as a patch against the clean copy: this script's part, not the model's."""
    import shutil

    shutil.copytree(base_tree, work)
    git(work, "init", "-q")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "base")
    (work / "stats.py").write_text(new_source, encoding="utf-8", newline="\n")
    return git(work, "diff", "--no-color", "--", "stats.py")


def main() -> int:
    asked = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    asked.add_argument("--image", required=True)
    asked.add_argument("--model-url", required=True)
    asked.add_argument("--model", required=True)
    asked.add_argument("--out", type=Path)
    wanted = asked.parse_args()
    now = time.time
    home = Path(tempfile.mkdtemp(prefix="growth-cycle-"))
    home.chmod(0o755)
    store = open_shared(home / "growth.db")
    center.create(store)

    # What has to be there, in words, before anything is asked or run
    docker = runner.Docker(wanted.image)
    backend = candidates.backend(docker)
    local = on_this_pc(wanted.model_url)
    say("conditions", sandbox=backend, model_on_this_pc=local, model=wanted.model)
    if not backend["verified"]:
        say("blocked", why=backend["why"])
        return 2
    if not local:
        say("blocked", why="The model's address is not this PC. A model elsewhere is never asked here.")
        return 2

    # 1. the made-up project
    repo = home / "project"
    (repo / "tests").mkdir(parents=True)
    (repo / "stats.py").write_text(STATS, encoding="utf-8", newline="\n")
    (repo / "tests" / "__init__.py").write_text("", encoding="utf-8")
    (repo / "tests" / "test_stats.py").write_text(TESTS, encoding="utf-8", newline="\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "A made-up project with one defect")
    commit = runner.head(repo)
    base_tree = home / "base"
    runner.snapshot(repo, commit, base_tree)
    for folder in (base_tree, base_tree / "tests"):
        folder.chmod(0o755)
    shared = candidates.manifest(base_tree)
    bundle = hashlib.sha256((base_tree / "tests" / "test_stats.py").read_bytes()).hexdigest()

    # 2. the experiment, frozen before anybody edits
    cohort = f"the tests in {wanted.image[:19]}… without network"
    experiment_id = evaluate.design(store, now(), {
        "target": "stats.py average()", "defect": "average([]) raises ZeroDivisionError instead of giving 0",
        "metric": "required tests that fail", "metric_version": 1, "direction": "lower", "unit": "tests", "cohort": cohort,
        "minimum_change": 1, "constraints": [], "baseline_hash": commit, "bundle_hash": bundle, "required_tests": [CONTROL, DEFECT]})
    experiment = evaluate.frozen(store, experiment_id)
    say("experiment frozen", id=experiment_id, base=commit[:12], tests_hash=bundle[:12])

    # 3. the baseline
    began = time.monotonic()
    before = measure(docker, base_tree, "growth-base", RUNS)
    say("baseline measured", runs=RUNS, failed_tests_per_run=sorted(set(before["samples"])), statuses=before["statuses"],
        errors=before["errors"], secs=round(time.monotonic() - began, 1))

    # 4.-6. the permit, the model's proposal, our rebuild
    run_id = ledger.open_run(store, now(), "candidate", "other", "made-up project")
    ledger.append(store, run_id, "claimed", now(), {"why": "by hand"})
    ledger.append(store, run_id, "inspecting", now(), {"source_folder": True})
    permit = candidates.permit(store, now(), run_id, "patch", commit, shared["digest"], ["stats.py", "tests/test_stats.py"],
                               ["stats.py"], [], 20_000, 0, 3600)
    provider = {"id": "this-pc", "name": "A model on this PC", "base_url": wanted.model_url, "model": wanted.model}
    returned, line = ask_model(store, run_id, provider, STATS, now)
    say("model asked", **line)
    folder = home / "candidates"
    folder.mkdir()
    folder.chmod(0o755)
    if returned is None:
        ledger.append(store, run_id, "blocked", now(), {"why": "The model on this PC gave no file. No other model was asked."})
        say("blocked", why="The model on this PC gave no file. No other model was asked.", requests=1)
        return 3
    patch = patch_of(base_tree, home / "scratch", returned)
    say("patch made from the returned file", lines=patch.count("\n"), patch=patch)
    ledger.append(store, run_id, "proposed", now(), {"files": 1})
    row = candidates.submit(store, now(), permit["id"], patch, {"base": commit, "files": ["stats.py"], "agent": "local model",
                                                               "model": wanted.model}, base_tree, folder / "first")
    say("candidate checked by our code", id=row["id"], status=row["status"], why=row["why"], files=row["files"])
    if row["status"] != "proposed":
        ledger.append(store, run_id, "rejected", now(), {"why": row["why"]})
        return 3
    (folder / "first").chmod(0o755)
    (folder / "first" / "tests").chmod(0o755)

    # 7.-8. the candidate, measured the same way, and the verdict by the frozen design
    ledger.append(store, run_id, "preparing", now(), {})
    ledger.append(store, run_id, "evaluating", now(), {"runs": RUNS})
    began = time.monotonic()
    after = measure(docker, folder / "first", "growth-candidate", RUNS)
    say("candidate measured", runs=RUNS, failed_tests_per_run=sorted(set(after["samples"])), statuses=after["statuses"],
        errors=after["errors"], secs=round(time.monotonic() - began, 1))
    side = lambda one: {"samples": one["samples"], "errors": one["errors"], "n": one["n"], "metric_version": 1,
                        "bundle_hash": hashlib.sha256((base_tree / "tests" / "test_stats.py").read_bytes()).hexdigest(),
                        "cohort": cohort, "flaky": one["flaky"]}
    fixed = evaluate.reproduced({"condition": DEFECT, "passed": before["statuses"].get(DEFECT) == "passed",
                                 "control": before["statuses"].get(CONTROL) == "passed"},
                                {"condition": DEFECT, "passed": after["statuses"].get(DEFECT) == "passed",
                                 "control": after["statuses"].get(CONTROL) == "passed"})
    required = evaluate.checks([{"name": name, "status": status} for name, status in after["statuses"].items()], experiment["required_tests"])
    verdict = evaluate.verdict(experiment, side(before), side(after))
    record = evaluate.record(store, now(), experiment_id, row["patch"] or hashlib.sha256(patch.encode()).hexdigest(), verdict,
                             [{"name": "candidate.patch", "hash": hashlib.sha256(patch.encode()).hexdigest()},
                              {"name": "test_stats.py", "hash": bundle},
                              {"name": "image", "hash": wanted.image.rsplit(":", 1)[-1]}])
    candidates.mark(store, now(), row["id"], "evaluated")
    ledger.append(store, run_id, "awaiting_approval", now(), {"why": "A change to code waits for the owner."})
    say("verdict", outcome=verdict["outcome"], blocked=verdict["blocked"], why=verdict["why"], limits=verdict["limits"],
        defect_reproduced_and_fixed=fixed, required_tests=required["why"], evaluation=record.get("id"))
    say("not applied", project_file_unchanged=(repo / "stats.py").read_text(encoding="utf-8") == STATS,
        candidate_status=candidates.candidate(store, row["id"])["status"], run_state=ledger.run(store, run_id)["state"])

    # What must not work
    again = candidates.submit(store, now(), permit["id"], patch, {"base": commit, "files": ["stats.py"]}, base_tree, folder / "second")
    say("the same permit a second time", status=again["status"], why=again["why"])
    other = candidates.permit(store, now(), run_id, "patch", commit, shared["digest"], ["stats.py"], ["stats.py"], [], 20_000, 0, 3600)
    outside = patch.replace("stats.py", "tests/test_stats.py")
    wrong = candidates.submit(store, now(), other["id"], outside, {"base": commit, "files": ["tests/test_stats.py"]}, base_tree,
                              folder / "third")
    say("a patch to the tests that judge it", status=wrong["status"], why=wrong["why"])
    gone = dict(provider, base_url="http://127.0.0.1:9/v1")  # nothing listens there: the free model is unavailable
    nothing, line = ask_model(store, run_id, gone, STATS, now)
    say("the model is unavailable", returned_a_file=nothing is not None, **line, other_models_asked=0)
    done = [one for one in evaluate.records(store, experiment_id) if one["outcome"] in evaluate.MAY_GO_ON]
    say("a second clean run", already_evaluated=bool(done), new_requests=0,
        why="This experiment has a verdict for this candidate: nothing is asked again until the source or the design changes.")

    total = ledger.add_up(ledger.attempts(store, "WHERE a.run_id = ?", (run_id,)))
    say("receipt", run=run_id, attempts=total["attempts"], reported=total["reported"], tokens=total["tokens"],
        cash_microusd=total["cash_microusd"], unresolved_microusd=total["unresolved_microusd"],
        events=[one["kind"] for one in ledger.receipt(store, run_id)["events"]])
    if wanted.out:
        wanted.out.mkdir(parents=True, exist_ok=True)
        (wanted.out / "candidate.patch").write_text(patch, encoding="utf-8")
    store.close()
    return 0 if verdict["outcome"] == "Improved" else 1


if __name__ == "__main__":
    sys.exit(main())

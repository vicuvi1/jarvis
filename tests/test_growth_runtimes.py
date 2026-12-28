"""The broker for coding tools (plugins/growth/runtimes.py), against a pretend tool only
(tests/fixtures/growth_cli/fake_cli.py). No real tool is started and no account is touched."""
import subprocess
import sys
import time
from pathlib import Path

import pytest

from core.db import open_shared
from plugins.growth import runtimes
from plugins.growth.runtimes import Decoder, Refused

HERE = Path(__file__).parent / "fixtures" / "growth_cli"
FAKE = HERE / "fake_cli.py"
NOW = 1_800_000_000.0
JOB = {"role": "review", "prompt": "Explain the price table.", "model": "fixture-model-1"}
GRANT = {"max_secs": 120, "max_spend_micro": 0, "tools": []}
ISOLATED = {"verified": True, "kind": "fixture"}


def transcript(case) -> bytes:
    return (HERE / "transcripts" / f"{case}.jsonl").read_bytes()


def decoded(case, schema=1, step=None):
    """A transcript through the decoder, whole or `step` bytes at a time."""
    decoder = Decoder("fake", schema)
    data = transcript(case)
    events = []
    for at in range(0, len(data), step or len(data)):
        events += decoder.feed(data[at:at + (step or len(data))])
    return events + decoder.close(), decoder


@pytest.fixture
def store(tmp_path):
    store = open_shared(tmp_path / "growth.db")
    runtimes.create(store)
    return store


@pytest.fixture
def fake(monkeypatch):
    """The pretend tool as a fifth adapter, started with this Python. `calls` keeps what was asked of it."""
    monkeypatch.setitem(runtimes.ADAPTERS, "fake", {
        **runtimes.ADAPTERS["codex"], "title": "Fake", "executables": ("fake-cli",),
        "help_args": ["run", "--help"], "needs": ("--json", "--model")})
    calls = []

    def run(argv, timeout):
        calls.append(argv[1:])
        return runtimes.run_quiet([sys.executable, *argv], timeout)

    return {"which": lambda name: str(FAKE) if name == "fake-cli" else None, "run": run, "calls": calls,
            "places": [HERE]}


# probe

def test_a_tool_that_is_not_installed_is_missing_and_nothing_runs():
    ran = []
    found = runtimes.probe("codex", which=lambda name: None, run=lambda argv, timeout: ran.append(argv))
    assert found["state"] == "missing" and found["version"] is None and found["executable"] is None
    assert ran == []


def test_an_installed_tool_gives_its_version_and_what_its_help_shows(fake):
    found = runtimes.probe("fake", fake["which"], fake["run"], fake["places"])
    assert found["state"] == "untested" and found["blockers"] == []
    assert found["version"] == "1.4.2"
    assert found["executable"] == "fake_cli.py" and found["trusted_location"] is True
    assert found["capabilities"] == {"json": True, "model": True, "agent": False, "sandbox": True}
    assert found["login"] == "unknown" and found["schemas"] == [1]


def test_probing_sends_no_prompt(fake):
    runtimes.probe("fake", fake["which"], fake["run"], fake["places"])
    assert fake["calls"] == [["--version"], ["run", "--help"]]


def test_a_probed_tool_gets_no_key_and_no_home_path(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    names = runtimes.run_quiet([sys.executable, str(FAKE), "--env"])["out"].upper().split()
    assert "PATH" in names
    assert not any("KEY" in name or "TOKEN" in name or name in ("USERPROFILE", "HOME") for name in names)
    assert set(runtimes.small_env()) <= set(runtimes.KEPT_ENV)


def test_the_result_never_holds_the_folder_of_the_executable(fake):
    found = runtimes.probe("fake", fake["which"], fake["run"], fake["places"])
    assert str(HERE) not in str(found) and str(Path.home()) not in str(found)


def test_a_tool_outside_an_install_folder_is_blocked(fake):
    found = runtimes.probe("fake", fake["which"], fake["run"], places=[Path.home() / "nowhere"])
    assert found["state"] == "policy_blocked" and found["trusted_location"] is False
    assert "not in a folder where programs are installed" in found["blockers"][0]


def test_a_version_without_an_option_the_plan_uses_is_blocked(fake, monkeypatch):
    monkeypatch.setitem(runtimes.ADAPTERS["fake"], "needs", ("--json", "--agent"))
    found = runtimes.probe("fake", fake["which"], fake["run"], fake["places"])
    assert found["state"] == "policy_blocked" and found["blockers"] == ["This version shows no --agent option."]


def test_a_tool_that_says_no_version_is_only_installed():
    found = runtimes.probe("codex", which=lambda name: "/usr/bin/codex",
                           run=lambda argv, timeout: {"exit": 1, "out": "boom", "timed_out": False})
    assert found["state"] == "installed" and found["version"] is None


def test_sign_in_is_only_known_where_the_tool_documents_a_check(fake, monkeypatch):
    monkeypatch.setitem(runtimes.ADAPTERS["fake"], "login", ["auth", "status"])
    assert runtimes.probe("fake", fake["which"], fake["run"], fake["places"])["login"] == "signed_in"

    def signed_out(argv, timeout):
        answer = fake["run"](argv, timeout)
        return {**answer, "exit": 1} if argv[1:] == ["auth", "status"] else answer

    found = runtimes.probe("fake", fake["which"], signed_out, fake["places"])
    assert found["state"] == "needs_sign_in" and found["login"] == "signed_out"


def test_a_probe_that_hangs_ends_at_its_time_limit():
    began = time.monotonic()
    answer = runtimes.run_quiet([sys.executable, "-c", "import time; time.sleep(30)"], timeout=1)
    assert answer == {"exit": None, "out": "", "timed_out": True} and time.monotonic() - began < 10
    assert runtimes.run_quiet(["no-such-program-here"])["exit"] is None


def test_an_unknown_tool_name_is_refused():
    with pytest.raises(ValueError, match="knows no coding tool"):
        runtimes.probe("rm")


# plan

def test_every_adapter_says_where_it_was_read_and_why_it_is_not_unattended():
    assert set(runtimes.ADAPTERS) == {"opencode", "claude", "codex", "agy"}
    for adapter in runtimes.ADAPTERS.values():
        assert adapter["docs"].startswith("https://") and adapter["checked"] in (None, "2026-12-27")
        assert adapter["unattended"] is False and adapter["why_not"]
        assert adapter["egress"] and adapter["unknown"]


def test_the_plan_for_opencode():
    made = runtimes.plan("opencode", {**JOB, "model": "fixture/model-1"}, GRANT)
    assert made["argv"] == ["opencode", "run", "--format", "json", "--agent", "plan", "--model", "fixture/model-1",
                            "Explain the price table."]
    assert made["stdin"] is None and made["expects"] == "jsonl"


def test_the_plan_for_claude_code():
    made = runtimes.plan("claude", JOB, GRANT)
    assert made["argv"] == ["claude", "-p", "--output-format", "stream-json", "--verbose", "--model", "fixture-model-1",
                            "--tools", "", "--disallowedTools", "mcp__*", "--permission-mode", "dontAsk",
                            "--strict-mcp-config", "--no-session-persistence"]
    assert made["stdin"] == "Explain the price table."
    reading = runtimes.plan("claude", JOB, {**GRANT, "tools": ["read"]})
    assert reading["argv"][8] == "Read" and reading["tools"] == ["read"]


def test_the_plan_for_codex():
    made = runtimes.plan("codex", JOB, GRANT)
    assert made["argv"] == ["codex", "exec", "--json", "--sandbox", "read-only", "--ephemeral", "--model",
                            "fixture-model-1", "-"]
    assert made["stdin"] == "Explain the price table."


def test_the_plan_for_antigravity():
    made = runtimes.plan("agy", JOB, GRANT)
    assert made["argv"] == ["agy", "-p", "Explain the price table.", "--output-format", "stream-json", "--model",
                            "fixture-model-1", "--sandbox"]
    assert made["stdin"] is None


def test_a_plan_launches_nothing_and_carries_its_limits_and_a_brief():
    made = runtimes.plan("codex", JOB, GRANT)
    assert made["launch"] is False and made["workdir"] == "<isolated>" and made["tools"] == []
    assert made["max_secs"] == 120 and made["max_spend_micro"] == 0
    assert made["max_output_bytes"] == runtimes.MAX_OUTPUT
    assert "Explain the price table." in made["handoff"] and "Jarvis did not run this" in made["handoff"]
    assert all(type(part) is str for part in made["argv"])
    assert not any("approve" in part or "danger" in part or "auto" == part.strip("-") for part in made["argv"])


@pytest.mark.parametrize("model", ["", "auto", "default", "latest", "openrouter/auto", "some-model-latest",
                                   "model:latest", "two words", "-m", None, 7])
def test_a_model_that_is_not_one_exact_model_is_refused(model):
    with pytest.raises(ValueError, match="exact model"):
        runtimes.plan("codex", {**JOB, "model": model}, GRANT)


def test_opencode_needs_the_provider_with_the_model():
    with pytest.raises(ValueError, match="provider/model"):
        runtimes.plan("opencode", JOB, GRANT)


@pytest.mark.parametrize("name", ["opencode", "agy"])
def test_words_that_start_with_a_dash_are_refused_as_an_argument(name):
    with pytest.raises(ValueError, match="dash"):
        runtimes.plan(name, {**JOB, "model": "fixture/model-1", "prompt": " --auto and then"}, GRANT)
    assert runtimes.plan("codex", {**JOB, "prompt": "- a list item"}, GRANT)["stdin"] == "- a list item"


def test_words_that_are_too_long_or_empty_are_refused():
    with pytest.raises(ValueError, match="longer than 8000"):
        runtimes.plan("codex", {**JOB, "prompt": "x" * 8001}, GRANT)
    assert runtimes.plan("codex", {**JOB, "prompt": "x" * 8000}, GRANT)["stdin"] == "x" * 8000
    for prompt in ("", "   ", None, "a\x00b"):
        with pytest.raises(ValueError, match="no words"):
            runtimes.plan("codex", {**JOB, "prompt": prompt}, GRANT)


@pytest.mark.parametrize("tools", [["write"], ["read", "bash"], ["Bash(rm *)"], "read", [["read"]]])
def test_any_tool_but_reading_is_refused(tools):
    with pytest.raises(ValueError, match="Only reading"):
        runtimes.plan("claude", JOB, {**GRANT, "tools": tools})


def test_limits_must_be_whole_and_sensible():
    for grant in ({**GRANT, "max_secs": 0}, {**GRANT, "max_secs": 99999}, {**GRANT, "max_secs": 1.5},
                  {"max_spend_micro": 0}):
        with pytest.raises(ValueError, match="time limit"):
            runtimes.plan("codex", JOB, grant)
    for spend in (-1, 0.5, "0"):
        with pytest.raises(ValueError, match="most it may cost"):
            runtimes.plan("codex", JOB, {**GRANT, "max_spend_micro": spend})
    with pytest.raises(ValueError, match="role"):
        runtimes.plan("codex", {**JOB, "role": "--flag"}, GRANT)


# Decoder

@pytest.mark.parametrize("schema, case", [(1, "v1"), (2, "v2")])
def test_both_versions_of_the_tool_become_the_same_events(schema, case):
    events, decoder = decoded(case, schema)
    kinds = [event["kind"] for event in events]
    assert kinds == ["start", "usage", "read", "usage", "usage", "edit" if schema == 1 else "tool",
                     "tool" if schema == 1 else "edit", "usage", "result", "end"]
    assert all(event["v"] == 1 and event["id"] for event in events)
    assert [event["target"] for event in events if event["kind"] in ("read", "edit")] == ["core/usage.py"] * 2
    assert decoder.counts["invalid"] == decoder.counts["unknown"] == decoder.counts["children"] == 0


@pytest.mark.parametrize("schema, case", [(1, "v1"), (2, "v2")])
def test_nothing_named_like_thinking_is_kept(schema, case):
    events, decoder = decoded(case, schema)
    assert "secret plan" not in str(events) and "private chain of thought" not in str(events)
    assert decoder.counts["hidden"] == (1 if schema == 1 else 0)


@pytest.mark.parametrize("step", [1, 3, 7, 4096])
def test_a_line_or_a_character_split_over_two_pieces_is_put_together(step):
    whole, _ = decoded("v1")
    pieces, decoder = decoded("v1", step=step)
    assert pieces == whole
    assert next(event for event in pieces if event["kind"] == "result")["text"] == "Changed the price table — café ✓"
    assert decoder.counts["invalid"] == 0


def test_a_last_line_without_a_line_break_still_counts():
    decoder = Decoder("fake", 1)
    assert decoder.feed(b'{"type":"end","id":"e9"}') == []
    assert [event["kind"] for event in decoder.close()] == ["end"]


def test_a_line_longer_than_64_kb_is_dropped_and_counted():
    decoder = Decoder("fake", 1)
    long_line = b'{"type":"read","id":"big","path":"' + b"x" * 70000 + b'"}\n'
    events = decoder.feed(b'{"type":"start","id":"e1"}\n' + long_line[:40000])
    events += decoder.feed(long_line[40000:] + b'{"type":"end","id":"e2"}\n')
    events += decoder.feed(long_line + b'{"type":"end","id":"e3"}\n')
    assert [event["kind"] for event in events] == ["start", "end", "end"]
    assert decoder.counts["oversized"] == 2 and decoder.counts["invalid"] == 0


def test_output_over_the_cap_stops_the_decoding():
    decoder = Decoder("fake", 1, max_output=110)
    events = decoder.feed(transcript("v1"))
    assert [event["kind"] for event in events] == ["start", "usage"]
    assert decoder.truncated and decoder.feed(b'{"type":"end","id":"zz"}\n') == [] and decoder.close() == []
    assert decoder.summary()["truncated"] is True and decoder.counts["bytes"] == 110


def test_bad_lines_unknown_events_repeats_and_nested_sessions_are_counted():
    events, decoder = decoded("invalid")
    assert [event["kind"] for event in events] == ["start", "unknown", "read", "result", "end"]
    assert decoder.counts["invalid"] == 2 and decoder.counts["unknown"] == 1
    assert decoder.counts["duplicates"] == 1 and decoder.counts["children"] == 1
    assert [event.get("child") for event in events] == [None, None, True, None, None]


def test_progress_on_stderr_is_only_counted():
    decoder = Decoder("fake", 1)
    decoder.feed_err(b"working... 40%\n")
    assert decoder.counts["stderr_bytes"] == 15 and decoder.close() == []


def test_a_tool_or_version_without_a_reader_is_refused():
    for name, schema in (("fake", 3), ("nobody", 1)):
        with pytest.raises(ValueError, match="can't read"):
            Decoder(name, schema)
    for name, adapter in runtimes.ADAPTERS.items():
        assert all((name, schema) in runtimes.SCHEMAS for schema in adapter["schemas"])


def lines(decoder, *rows):
    import json
    return decoder.feed("".join(json.dumps(row) + "\n" for row in rows).encode()) + decoder.close()


def test_claude_codes_stream_is_read():
    usage = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 0}
    message = {"id": "msg_1", "usage": usage}
    decoder = Decoder("claude", 1)
    events = lines(
        decoder,
        {"type": "system", "subtype": "init", "session_id": "s", "uuid": "u1"},
        {"type": "assistant", "session_id": "s", "uuid": "u2", "parent_tool_use_id": None, "message": {
            **message, "content": [{"type": "thinking", "thinking": "hidden words"},
                                   {"type": "tool_use", "name": "Read", "input": {"file_path": "core/usage.py"}}]}},
        {"type": "assistant", "session_id": "s", "uuid": "u3", "parent_tool_use_id": None, "message": {
            **message, "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
        {"type": "assistant", "session_id": "s", "uuid": "u4", "parent_tool_use_id": "toolu_9", "message": {
            "id": "msg_2", "usage": usage, "content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "a.py"}}]}},
        {"type": "result", "subtype": "success", "is_error": False, "session_id": "s", "uuid": "u5", "result": "All good.",
         "usage": {"input_tokens": 30, "output_tokens": 40, "cache_read_input_tokens": 200}})
    assert [(e["kind"], e.get("target")) for e in events if e["kind"] in ("read", "edit", "tool")] == [
        ("read", "core/usage.py"), ("tool", "Bash"), ("edit", "a.py")]
    assert "hidden words" not in str(events) and decoder.counts["children"] == 2
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["explanation"] == "All good."
    assert report["usage"] | {"cache_in_input": False} == {
        "input": 30, "output": 40, "cache_read": 200, "cache_write": None, "reasoning": None,
        "requests": 2, "reported": 2, "of": 2, "cache_in_input": False}
    assert report["complete"] is False and "nested sessions" in " ".join(report["uncertain"])


def test_codexs_stream_is_read():
    decoder = Decoder("codex", 1)
    events = lines(
        decoder,
        {"type": "thread.started", "thread_id": "t1"}, {"type": "turn.started"},
        {"type": "item.started", "item": {"id": "item_1", "type": "command_execution", "command": "bash -lc ls"}},
        {"type": "item.completed", "item": {"id": "item_1", "type": "command_execution", "command": "bash -lc ls"}},
        {"type": "item.completed", "item": {"id": "item_2", "type": "reasoning", "text": "hidden words"}},
        {"type": "item.completed", "item": {"id": "item_3", "type": "agent_message", "text": "Repo has docs."}},
        {"type": "turn.completed", "usage": {"input_tokens": 24763, "cached_input_tokens": 24448, "output_tokens": 122,
                                             "reasoning_output_tokens": 0}})
    assert [event["kind"] for event in events] == ["start", "tool", "result", "usage", "end"]
    assert "hidden words" not in str(events) and decoder.counts["unknown"] == 0
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["complete"] and report["explanation"] == "Repo has docs."
    assert (report["usage"]["input"], report["usage"]["cache_read"], report["usage"]["reasoning"]) == (24763, 24448, 0)
    assert report["usage"]["cache_in_input"] is True and report["usage"]["cache_write"] is None


def test_antigravitys_and_opencodes_streams_are_read():
    decoder = Decoder("agy", 1)
    events = lines(
        decoder, {"event": "init", "cwd": "x", "tools": []},
        {"event": "step_update", "conversation_id": "c1", "state": "DONE", "step_type": "tool", "tool_name": "view_file"},
        {"event": "step_update", "conversation_id": "c1", "state": "ACTIVE", "step_type": "agent_response", "text_delta": "Hi"},
        {"event": "result", "conversation_id": "c1", "status": "SUCCESS", "response": "Three systems.",
         "usage": {"input_tokens": 9, "output_tokens": 4, "thinking_tokens": 2, "cache_read_tokens": 0, "total_tokens": 15}})
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["complete"] and report["explanation"] == "Three systems."
    assert (report["usage"]["input"], report["usage"]["reasoning"], report["usage"]["of"]) == (9, 2, 0)

    decoder = Decoder("opencode", 1)
    events = lines(
        decoder, {"type": "step_start", "sessionID": "ses_1", "part": {"messageID": "m1"}},
        {"type": "tool_use", "sessionID": "ses_1", "part": {"tool": "read", "state": {"input": {"filePath": "a.py"}}}},
        {"type": "text", "sessionID": "ses_1", "part": {"text": "It adds prices."}},
        {"type": "step_finish", "sessionID": "ses_1", "part": {"messageID": "m1", "reason": "stop", "tokens": {
            "input": 50, "output": 6, "reasoning": 0, "cache": {"read": 7, "write": 1}}}})
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["complete"] and [e["target"] for e in events if e["kind"] == "read"] == ["a.py"]
    assert [report["usage"][name] for name in runtimes.COUNTS] == [50, 6, 7, 1, 0]


# collect

def test_usage_is_added_up_once_per_request():
    events, decoder = decoded("v1")
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["usage"] == {"input": 5500, "output": 1050, "cache_read": 800, "cache_write": 0, "reasoning": None,
                               "requests": 2, "reported": 2, "of": 2, "cache_in_input": False}
    assert report["complete"] is True and report["uncertain"] == []
    assert report["explanation"] == "Changed the price table — café ✓"
    assert report["patch"].startswith("--- a/core/usage.py")
    assert runtimes.collect(events + events, 0)["usage"] == report["usage"]


def test_running_totals_count_once_as_the_last_total():
    events, _ = decoded("v2", 2)
    usage = runtimes.collect(events, 0)["usage"]
    assert [usage[name] for name in runtimes.COUNTS] == [250, 40, 0, 0, 12]
    assert (usage["reported"], usage["of"]) == (2, 2)


def test_numbers_that_disagree_stay_unknown_and_missing_ones_are_counted():
    events, decoder = decoded("conflict")
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["usage"]["input"] is None and report["usage"]["output"] == 60
    assert report["usage"]["cache_read"] is None
    assert (report["usage"]["reported"], report["usage"]["of"]) == (3, 5)
    assert "Usage: 3 of 5 requests reported." in report["uncertain"]
    assert "Its token counts are unknown or disagree." in report["uncertain"]
    assert report["complete"] is False


def test_a_zero_exit_code_is_never_called_proof():
    events, decoder = decoded("v1")
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["note"] == runtimes.NOT_PROOF and "proposal" in runtimes.NOT_PROOF
    assert not any("verif" in key or "proven" in key or "tested" in key for key in report)


def piped(case):
    process = subprocess.Popen([sys.executable, str(FAKE), "run", case], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, **runtimes.quiet_kwargs())
    decoder = Decoder("fake", 1)
    events = []
    while data := process.stdout.read(65536):
        events += decoder.feed(data)
    decoder.feed_err(process.stderr.read())
    return events + decoder.close(), decoder, process.wait(30)


def test_a_run_that_fails_says_so():
    events, decoder, exit_code = piped("exit3")
    report = runtimes.collect(events, exit_code, decoder.summary())
    assert exit_code == 3 and decoder.counts["stderr_bytes"] > 0
    assert report["complete"] is False and report["explanation"] == "" and report["patch"] is None
    assert report["uncertain"][:3] == ["The tool ended with exit code 3.", "It gave no final answer.",
                                       "Its output stopped before the end."]


def test_huge_output_is_cut_at_the_limit():
    events, decoder, exit_code = piped("huge")
    report = runtimes.collect(events, exit_code, decoder.summary())
    assert decoder.truncated and decoder.counts["bytes"] == runtimes.MAX_OUTPUT
    assert "Its output was cut off at the size limit." in report["uncertain"] and not report["complete"]


def test_lines_that_could_not_be_read_make_the_run_uncertain():
    events, decoder = decoded("invalid")
    report = runtimes.collect(events, 0, decoder.summary())
    assert report["explanation"] == "Done." and report["complete"] is False
    assert report["uncertain"] == ["2 lines could not be read.", "1 events were of a kind Jarvis does not know.",
                                   "It started nested sessions: what they used may be missing.",
                                   "Its token counts are unknown or disagree."]


# start and permits

def test_without_a_verified_isolation_nothing_starts_and_the_permit_is_kept(store):
    made = runtimes.plan("codex", JOB, GRANT)
    permit = runtimes.issue(store, made, NOW)
    spawned = []
    for isolation in (None, {}, {"verified": False, "kind": "x"}, {"verified": "yes", "kind": "x"}, {"verified": True}):
        with pytest.raises(Refused, match="export-only"):
            runtimes.start(permit, isolation, spawned.append, store=store, now=NOW)
    assert spawned == []
    assert store.execute("SELECT used FROM runtime_permits").fetchone() == (None,)


def test_a_permit_starts_its_plan_exactly_once(store):
    made = runtimes.plan("codex", JOB, GRANT)
    permit = runtimes.issue(store, made, NOW)
    spawned = []
    answer = runtimes.start(permit, ISOLATED, lambda a_plan: spawned.append(a_plan) or "started", store=store, now=NOW + 1)
    assert answer == "started" and len(spawned) == 1
    assert spawned[0]["argv"] == made["argv"] and spawned[0]["launch"] is True and spawned[0]["isolation"] == "fixture"
    with pytest.raises(Refused, match="used already"):
        runtimes.start(permit, ISOLATED, spawned.append, store=store, now=NOW + 2)
    assert len(spawned) == 1


def test_an_expired_or_foreign_permit_is_refused(store):
    made = runtimes.plan("codex", JOB, GRANT)
    spawned = []
    with pytest.raises(Refused, match="expired"):
        runtimes.start(runtimes.issue(store, made, NOW), ISOLATED, spawned.append, store=store, now=NOW + 300)
    permit = runtimes.issue(store, made, NOW)
    other = runtimes.plan("codex", {**JOB, "prompt": "Delete everything."}, GRANT)
    with pytest.raises(Refused, match="another run"):
        runtimes.start({**permit, "plan": other}, ISOLATED, spawned.append, store=store, now=NOW)
    with pytest.raises(Refused, match="no such permit"):
        runtimes.start({"id": "made-up", "plan": made}, ISOLATED, spawned.append, store=store, now=NOW)
    with pytest.raises(Refused, match="no such permit"):
        runtimes.start("permit", ISOLATED, spawned.append, store=store, now=NOW)
    assert spawned == []
    assert runtimes.use(store, permit["id"], made, NOW) is True


def test_this_build_has_no_worker_of_its_own(store):
    permit = runtimes.issue(store, runtimes.plan("codex", JOB, GRANT), NOW)
    with pytest.raises(Refused, match="No confined worker is installed in this build."):
        runtimes.start(permit, ISOLATED, store=store, now=NOW)


def test_a_switched_off_tool_does_not_start(store):
    permit = runtimes.issue(store, runtimes.plan("codex", JOB, GRANT), NOW)
    runtimes.disable(store, "codex", "It left something out.", NOW)
    with pytest.raises(Refused, match="switched off"):
        runtimes.start(permit, ISOLATED, lambda a_plan: "started", store=store, now=NOW)
    runtimes.enable(store, "codex", NOW)
    assert runtimes.start(permit, ISOLATED, lambda a_plan: "started", store=store, now=NOW) == "started"


# cancel

def alive(pid) -> bool:
    if sys.platform != "win32":
        try:
            import os
            os.kill(pid, 0)
        except OSError:
            return False
        return True
    import ctypes
    handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)
    if not handle:
        return False
    waiting = ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 258
    ctypes.windll.kernel32.CloseHandle(handle)
    return waiting


def started(case):
    """The pretend tool, playing `case`, once it said it is ready: (process, its own pid, its child's pid)."""
    process = subprocess.Popen([sys.executable, str(FAKE), "run", case], stdout=subprocess.PIPE,
                               **{**runtimes.quiet_kwargs(), "stdin": subprocess.PIPE})
    own, child = (int(pid) for pid in process.stdout.readline().split())
    assert alive(own) and alive(child)  # in a venv on Windows `own` is itself started by the launcher
    return process, own, child


def gone(process, own, child):
    """Waits up to five seconds for the tool and what it started to be over, then cleans up whatever is left."""
    try:
        deadline = time.monotonic() + 5
        while (alive(child) or alive(own)) and time.monotonic() < deadline:
            time.sleep(0.05)
        return not alive(child) and not alive(own) and process.poll() is not None
    finally:
        runtimes.kill_tree(process, runtimes.own_group(process))
        process.stdout.close()


def test_cancel_ends_a_tool_that_does_not_listen_and_what_it_started():
    process, own, child = started("stuck")
    began = time.monotonic()
    try:
        answer = runtimes.cancel(process, grace=0.5)
        took = time.monotonic() - began
    finally:
        over = gone(process, own, child)
    assert answer["stopped"] is True and answer["how"] == "killed"
    assert 0.5 <= took < 0.5 + 2 * runtimes.KILL_WAIT, "it was given its grace, and no more than the bound"
    assert over, "neither the tool nor what it started is left"


def test_cancel_lets_a_tool_that_listens_end_by_itself():
    process, own, child = started("polite")
    began = time.monotonic()
    try:
        answer = runtimes.cancel(process, grace=5.0)
        took = time.monotonic() - began
    finally:
        over = gone(process, own, child)
    assert answer["stopped"] is True and answer["how"] == "asked" and took < 5.0
    assert over


def test_cancelling_what_is_over_does_nothing():
    process = subprocess.Popen([sys.executable, "-c", "pass"], **runtimes.quiet_kwargs())
    process.wait(30)
    assert runtimes.cancel(process) == {"stopped": True, "how": "already_over", "exit": 0, "secs": 0.0}


# what it said and what it did

def test_an_action_the_tool_did_not_report_switches_it_off(store):
    events, _ = decoded("unreported")
    observed = [{"kind": "read", "target": ".\\a.py"}, {"kind": "edit", "target": "b.py"}]
    assert runtimes.disagrees(events, observed) == [
        {"kind": "edit", "target": "b.py", "problem": "unreported", "label": runtimes.INCOMPLETE}]
    assert runtimes.state(store, "codex") == {"name": "codex", "disabled": False, "why": "", "at": None}
    verdict = runtimes.judge(store, "codex", events, observed, NOW)
    assert verdict["incomplete"] is True and verdict["disabled"] is True
    off = runtimes.state(store, "codex")
    assert off["disabled"] is True and "not the same" in off["why"] and off["at"] == NOW
    runtimes.enable(store, "codex", NOW + 5)
    assert runtimes.state(store, "codex")["disabled"] is False


def test_a_report_that_matches_what_was_seen_changes_nothing(store):
    events, _ = decoded("unreported")
    assert runtimes.judge(store, "codex", events, [{"kind": "read", "target": "a.py"}], NOW) == {
        "differences": [], "incomplete": False, "disabled": False}
    assert runtimes.disagrees(events, []) == [
        {"kind": "read", "target": "a.py", "problem": "not_observed", "label": runtimes.NOT_SEEN}]
    assert runtimes.state(store, "codex")["disabled"] is False


# the window's rows

def test_connections_never_call_an_installed_tool_offline(store, fake):
    runtimes.disable(store, "fake", "It left something out.", NOW)
    rows = {row["name"]: row for row in runtimes.connections(store, fake["which"], fake["run"], fake["places"])}
    assert set(rows) == {"opencode", "claude", "codex", "agy", "fake"}
    assert rows["codex"]["state"] == "missing" and rows["codex"]["wording"] == "Not installed"
    row = rows["fake"]
    assert row["wording"] == "Installed locally · sends data to provider" and row["version"] == "1.4.2"
    assert (row["runner"], row["inference"], row["billing"]) == ("this PC", "provider", "unknown")
    assert row["state"] == "policy_blocked" and row["blockers"] == ["It left something out."]
    for row in rows.values():
        assert row["handoff_only"] is True and row["why_handoff"] and row["unattended"] is False
        assert "offline" not in str(row).lower() and "local model" not in str(row).lower()
        assert str(Path.home()) not in str(row)

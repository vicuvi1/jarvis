import asyncio
import json
from pathlib import Path

import pytest

from plugins.coding.plugin import command, parse_folders, read_answer, spoken
from tests.test_first_plugins import jarvis  # noqa: F401


class FakeProcess:
    """A coding agent that answers at once, and remembers what it was given on stdin."""

    def __init__(self, out: str, returncode: int = 0, slow: bool = False):
        self.out, self.returncode, self.slow, self.pid = out, None, slow, 4242
        self.final_code = returncode
        self.stdin_text = ""

    async def communicate(self, data: bytes):
        self.stdin_text = data.decode()
        if self.slow:
            await asyncio.sleep(3600)
        self.returncode = self.final_code
        return self.out.encode(), b""


@pytest.fixture
async def coding(jarvis, tmp_path, monkeypatch):  # noqa: F811
    """The coding plugin with one project folder, Claude Code "installed" and a fake agent."""
    (tmp_path / "site").mkdir()
    await jarvis.manager.update_setting("coding", "folders", f"Site={tmp_path / 'site'}, bad")
    monkeypatch.setattr("shutil.which", lambda name: f"C:\\bin\\{name}.exe")
    plugin = jarvis.manager.plugins["coding"].plugin
    plugin.started = []
    plugin.fake = FakeProcess(json.dumps({"result": "Added the test. It passes.\n\nDetails.",
                                          "is_error": False, "permission_denials": []}))

    async def start(*line, **options):
        plugin.started.append((line, options))
        return plugin.fake

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    return plugin


def test_folders_are_name_equals_path():
    assert parse_folders('Jarvis = C:\\code\\jarvis, "x", site="D:\\s"') == {
        "jarvis": Path("C:\\code\\jarvis"), "site": Path("D:\\s")}


def test_the_job_is_never_on_the_command_line():
    claude = command("claude", "claude.exe", Path("C:/p"), "", False, Path("a.txt"))
    assert claude == ["claude.exe", "-p", "--output-format", "json",
                      "--permission-mode", "acceptEdits"]
    assert "auto" in command("claude", "claude.exe", Path("C:/p"), "", True, Path("a.txt"))
    codex = command("codex", "codex.exe", Path("C:/p"), "gpt-x", False, Path("a.txt"))
    assert codex[:4] == ["codex.exe", "exec", "-s", "workspace-write"]
    assert codex[-3:] == ["-m", "gpt-x", "-"]


def test_answers_and_failures_are_read(tmp_path):
    out = json.dumps({"result": "Done.", "is_error": False,
                      "permission_denials": [{"tool": "Bash"}]})
    answer, failed = read_answer("claude", out, "", 0, tmp_path / "none")
    assert not failed and answer.startswith("Done.") and "1 thing" in answer
    assert read_answer("claude", "not json", "boom", 1, tmp_path / "none") == ("boom", True)
    (tmp_path / "a.txt").write_text("Fixed it.")
    assert read_answer("codex", "", "", 0, tmp_path / "a.txt") == ("Fixed it.", False)
    err = 'ERROR: {"message":"model not supported"}'
    assert read_answer("codex", "", err, 1, tmp_path / "missing") == (err, True)
    assert spoken("One. Two.\n\nMore") == "One. Two."
    assert len(spoken("word " * 200)) <= 301


async def test_a_job_needs_a_yes(coding, jarvis):  # noqa: F811
    tools = jarvis.manager.tools()
    assert tools["coding__start"][1].risk == "confirm"
    assert tools["coding__status"][1].risk == "safe"
    assert coding.prompt_context() == "Project folders for coding jobs: site."
    assert coding.preview({"folder": "site", "job": "Add a test"}).startswith("Claude Code in")


async def test_a_job_runs_in_its_folder_and_is_announced(coding, jarvis, tmp_path):  # noqa: F811
    result = await coding.start({"folder": "SITE", "job": "Add a test for the menu"})
    assert not result.is_error and "started" in result.content
    await coding.running
    line, options = coding.started[0]
    assert line[0] == "C:\\bin\\claude.exe" and options["cwd"] == tmp_path / "site"
    assert "ANTHROPIC_API_KEY" not in options["env"]
    assert coding.fake.stdin_text.endswith("The job:\nAdd a test for the menu")
    assert jarvis.announced[-1] == "The coding job in site is done. Added the test. It passes."
    status = await coding.status({})
    assert status.untrusted and "Details." in status.content and "(done" in status.content


async def test_only_listed_folders_and_one_job_at_a_time(coding):
    assert (await coding.start({"folder": "bad", "job": "x"})).is_error
    assert (await coding.start({"folder": "other", "job": "x"})).is_error
    coding.fake = FakeProcess("", slow=True)
    assert not (await coding.start({"folder": "site", "job": "x"})).is_error
    await asyncio.sleep(0)
    again = await coding.start({"folder": "site", "job": "y"})
    assert again.is_error and "already running" in again.content
    assert "working in site" in (await coding.status({})).content
    await coding.stop({})
    await asyncio.gather(coding.running, return_exceptions=True)
    assert (await coding.status({})).content.startswith("Last job, in site (stopped")

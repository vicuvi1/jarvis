"""Coding jobs for Claude Code or Codex, run by their own command-line programs.

Jarvis starts the program in one of the folders the user listed, gives it the job on stdin
(never on the command line, so no text in it is read as an option), waits in the background
and announces the result. One job at a time. The agent is told not to commit or push.

Claude Code: `claude -p --output-format json`, file edits allowed, commands only with the
"allow_commands" setting (then in its auto mode). ANTHROPIC_API_KEY is taken out of its
environment, so it uses the user's own Claude Code login instead of Jarvis's API key.
Codex: `codex exec` in its workspace-write sandbox, which can only change the folder.
"""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from core.plugin import BasePlugin, Tool, ToolResult

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SPOKEN_CHARS = 300
KEPT_CHARS = 20000
AGENT_NAMES = {"claude": "Claude Code", "codex": "Codex"}
INSTRUCTIONS = (
    "You are working alone for Jarvis, the user's voice assistant. The user is not there to "
    "answer questions: when something is unclear, choose the most sensible reading and say "
    "what you assumed. Work only in this folder. Do not commit, push or publish anything.\n"
    "End with a summary. Its first one or two sentences are read aloud: plain words, no "
    "markdown, no file paths. Then the details: what you changed, in which files, and what "
    "the user should check.\n\nThe job:\n"
)


def parse_folders(text: str) -> dict[str, Path]:
    """ "jarvis=C:\\code\\jarvis, site=D:\\site" -> {"jarvis": Path(...)}. Entries without a
    name or a folder are left out; whether the folder exists is checked when a job starts."""
    folders = {}
    for entry in text.split(","):
        name, _, folder = entry.partition("=")
        name, folder = name.strip().lower(), folder.strip().strip('"')
        if name and folder:
            folders[name] = Path(folder)
    return folders


def command(agent: str, program: str, folder: Path, model: str, commands: bool,
            answer_file: Path) -> list[str]:
    """The command line that runs the agent on a job it reads from stdin."""
    if agent == "codex":
        line = [program, "exec", "-s", "workspace-write", "-C", str(folder),
                "--skip-git-repo-check", "-o", str(answer_file)]
        return line + (["-m", model] if model else []) + ["-"]
    line = [program, "-p", "--output-format", "json",
            "--permission-mode", "auto" if commands else "acceptEdits"]
    return line + (["--model", model] if model else [])


def read_answer(agent: str, out: str, err: str, exit_code: int, answer_file: Path) -> tuple[str, bool]:
    """(the agent's final message, whether it failed)."""
    if agent == "codex":
        answer = answer_file.read_text("utf-8", "replace").strip() if answer_file.exists() else ""
        if exit_code == 0 and answer:
            return answer, False
        errors = [line for line in (err + "\n" + out).splitlines() if "ERROR" in line]
        return (errors[-1] if errors else (err or out).strip()[-500:]) or "Codex stopped.", True
    try:
        result = json.loads(out)
    except json.JSONDecodeError:
        return (err or out).strip()[-500:] or "Claude Code stopped without an answer.", True
    answer = str(result.get("result") or "").strip()
    denied = len(result.get("permission_denials") or [])
    if denied:
        answer += (f"\n\n(It was not allowed to do {denied} thing(s), such as running a "
                   "command. \"Let Claude Code run commands\" in Jarvis settings allows that.)")
    return answer or "Claude Code gave no answer.", bool(result.get("is_error")) or exit_code != 0


def spoken(answer: str) -> str:
    """The first paragraph, short enough to say out loud."""
    first = answer.strip().split("\n\n", 1)[0].replace("\n", " ")
    return first if len(first) <= SPOKEN_CHARS else first[:SPOKEN_CHARS].rsplit(" ", 1)[0] + "…"


class CodingPlugin(BasePlugin):
    """Starts one coding job at a time and keeps the results."""

    async def setup(self):
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY, folder TEXT, job TEXT, "
            "agent TEXT, status TEXT, answer TEXT, started REAL, finished REAL)")
        self.ctx.store.execute(
            "UPDATE jobs SET status = 'stopped', answer = 'Jarvis was closed before it finished.' "
            "WHERE status = 'running'")
        self.running: asyncio.Task | None = None
        self.process: asyncio.subprocess.Process | None = None

    async def teardown(self):
        await self.stop_process()
        if self.running:
            self.running.cancel()

    def agent(self) -> str:
        return self.ctx.settings.get("agent")

    def folders(self) -> dict[str, Path]:
        return parse_folders(self.ctx.settings.get("folders") or "")

    def not_ready(self) -> str | None:
        if not self.folders():
            return "No project folders yet: list them in the coding plugin's settings."
        if not shutil.which(self.agent()):
            return f"{AGENT_NAMES[self.agent()]} isn't installed on this PC."
        return None

    def prompt_context(self) -> str:
        names = ", ".join(self.folders())
        return f"Project folders for coding jobs: {names}." if names else ""

    def tools(self) -> list[Tool]:
        return [
            Tool(name="start",
                 description="Hand a programming job to a coding agent (Claude Code or Codex) "
                             "that works by itself in one of the user's project folders and "
                             "changes files there: fix a bug, add a feature or a test, tidy "
                             "code, explain how something works. It runs in the background "
                             "and Jarvis says when it is done, often after several minutes. "
                             "Write the job as a clear instruction with everything the user "
                             "said about it. The project folders are listed with the "
                             "plugin data.",
                 input_schema={"type": "object",
                               "properties": {"folder": {"type": "string",
                                                         "description": "A project name"},
                                              "job": {"type": "string"}},
                               "required": ["folder", "job"]},
                 handler=self.start, risk="confirm",
                 confirm_prompt="Let the coding agent change files in {folder}: {job}?",
                 preview=self.preview),
            Tool(name="status",
                 description="How the coding job is going, or the full result of the last one.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.status),
            Tool(name="stop",
                 description="Stop the coding job that is running. Files it already changed "
                             "stay changed.",
                 input_schema={"type": "object", "properties": {}},
                 handler=self.stop),
        ]

    def preview(self, args: dict) -> str:
        folder = self.folders().get(str(args.get("folder", "")).strip().lower())
        return (f"{AGENT_NAMES[self.agent()]} in {folder or args.get('folder')}\n\n"
                f"{args.get('job', '')}")

    async def start(self, args: dict) -> ToolResult:
        if reason := self.ctx.pause_reason():
            return ToolResult(reason, is_error=True)
        if self.running and not self.running.done():
            return ToolResult("A coding job is already running. Wait for it, or stop it first.",
                              is_error=True)
        folders = self.folders()
        name = str(args["folder"]).strip().lower()
        folder = folders.get(name)
        if folder is None:
            return ToolResult(f"{args['folder']!r} is not one of the project folders in Jarvis "
                              f"settings: {', '.join(folders) or 'none yet'}.", is_error=True)
        if not folder.is_dir():
            return ToolResult(f"The folder for {name} doesn't exist: {folder}", is_error=True)
        program = shutil.which(self.agent())
        if not program:
            return ToolResult(f"{AGENT_NAMES[self.agent()]} isn't installed on this PC.",
                              is_error=True)
        job = str(args["job"]).strip()
        if not job:
            return ToolResult("The job is empty.", is_error=True)
        cursor = self.ctx.store.execute(
            "INSERT INTO jobs (folder, job, agent, status, started) VALUES (?, ?, ?, 'running', ?)",
            (name, job, self.agent(), time.time()))
        self.running = asyncio.create_task(
            self.work(cursor.lastrowid, name, folder, program, job))
        return ToolResult(f"{AGENT_NAMES[self.agent()]} started on it in {name}. Jarvis will "
                          "say when it is done.")

    async def work(self, job_id: int, name: str, folder: Path, program: str, job: str):
        agent = self.agent()
        with tempfile.TemporaryDirectory() as scratch:
            answer_file = Path(scratch) / "answer.txt"
            line = command(agent, program, folder, self.ctx.settings.get("model").strip(),
                           self.ctx.settings.get("allow_commands"), answer_file)
            env = {key: value for key, value in os.environ.items()
                   if key != "ANTHROPIC_API_KEY"}
            try:
                self.process = await asyncio.create_subprocess_exec(
                    *line, cwd=folder, env=env, creationflags=NO_WINDOW,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE)
                out, err = await asyncio.wait_for(
                    self.process.communicate((INSTRUCTIONS + job).encode()),
                    self.ctx.settings.get("max_minutes") * 60)
                answer, failed = read_answer(
                    agent, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"),
                    self.process.returncode, answer_file)
                status = "failed" if failed else "done"
            except TimeoutError:
                await self.stop_process()
                answer, status = "It took too long and was stopped.", "stopped"
            except asyncio.CancelledError:
                await self.stop_process()
                answer, status = "Stopped.", "stopped"
            except OSError as error:
                answer, status = f"It couldn't start: {error}", "failed"
            finally:
                self.process = None
        self.ctx.store.execute(
            "UPDATE jobs SET status = ?, answer = ?, finished = ? WHERE id = ?",
            (status, answer[:KEPT_CHARS], time.time(), job_id))
        if status == "done":
            text = f"The coding job in {name} is done. {spoken(answer)}"
        elif status == "failed":
            text = f"The coding job in {name} failed. {spoken(answer)}"
        else:
            text = f"The coding job in {name} was stopped."
        await self.ctx.bus.publish("announce", text)

    async def stop_process(self):
        """The agent starts programs of its own: stop the whole tree, not only the agent."""
        if self.process and self.process.returncode is None:
            await asyncio.to_thread(
                subprocess.run, ["taskkill", "/T", "/F", "/PID", str(self.process.pid)],
                capture_output=True, creationflags=NO_WINDOW)

    async def status(self, args: dict) -> ToolResult:
        row = self.ctx.store.execute(
            "SELECT folder, job, agent, status, answer, started, finished FROM jobs "
            "ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return ToolResult("No coding job yet.")
        folder, job, agent, status, answer, started, finished = row
        minutes = round(((finished or time.time()) - started) / 60)
        if status == "running":
            return ToolResult(f"{AGENT_NAMES.get(agent, agent)} has been working in {folder} "
                              f"for {minutes} minutes on: {job}")
        return ToolResult(f"Last job, in {folder} ({status}, {minutes} minutes): {job}\n\n"
                          f"{answer}", untrusted=True)

    async def stop(self, args: dict) -> ToolResult:
        if not (self.running and not self.running.done()):
            return ToolResult("No coding job is running.")
        self.running.cancel()
        return ToolResult("Stopping the coding job.")

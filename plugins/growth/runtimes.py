"""A narrow broker for coding tools the owner may have installed: OpenCode, Claude Code, Codex, Antigravity.

Such a tool is somebody else's program with its own rules, its own sign-in and its own way to the internet.
None of them is a sandbox, and one that is "installed locally" still sends what it reads to its provider.
So in this build nothing is started against a real account: every tool is "handoff only" (a brief the owner
pastes in themselves). What is here already:

- `probe` asks a tool only for its version and its help text, with an environment that holds no key.
- `plan` writes down exactly what would run (a list of arguments, never a command line) without running it.
- `Decoder` reads a tool's stream of JSON lines into the same few events for every tool; `collect` sums them up.
- `start` refuses unless it is handed an isolation that somebody verified and a permit that works once.
  There is no worker in this build, so the default `spawn` refuses too.
- `cancel` stops a process and whatever it started. `disagrees` compares what a tool said it did with what
  was seen; a tool that left something out is switched off until the owner switches it on again.

Nothing a repository contains chooses the program, its options, the model or the folder: the arguments come
from the table below and from values checked here.
"""
import hashlib
import itertools
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

CHECKED = "2026-12-27"  # the day the tools' own pages were read for the table below
PROBE_SECS = 10
LONGEST_PROMPT = 8000
MOST_SECS = 1800
MAX_LINE = 64 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
LONGEST_TEXT = 4000
ALLOWED_TOOLS = ("read",)
VAGUE_MODELS = ("auto", "default", "latest", "best", "free")
KILL_WAIT = 5.0
KEPT_ENV = ("PATH", "SYSTEMROOT", "TEMP", "TMP")
KINDS = ("start", "read", "edit", "tool", "result", "usage", "end", "error", "unknown")
COUNTS = ("input", "output", "cache_read", "cache_write", "reasoning")
NOT_PROOF = "The tool said it finished. That is a proposal: nothing here was run or tested."
EXPORT_ONLY = "No verified isolation: this connector stays export-only."
NO_WORKER = "No confined worker is installed in this build."
WHY_HANDOFF = ("Jarvis writes a brief and you paste it into the tool yourself. Starting it for you needs "
               "a confined worker, which this build does not have.")
SENDS = "Installed locally · sends data to provider"
INCOMPLETE = "Incomplete: the tool did this without reporting it."
NOT_SEEN = "The tool reported this, but it was not seen."
SUBSCRIPTION = "A consumer subscription login is not known to allow unattended third-party automation."
HIDDEN = re.compile(r"(?i)reasoning|thinking|thought")
VERSION = re.compile(r"\d+\.\d+(?:\.\d+)?[\w.+-]*")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{1,99}")
ROLE = re.compile(r"[a-z][a-z_]{0,29}")


class Refused(ValueError):
    """A tool may not be started. The words are for the owner."""


def opencode_args(model, prompt, tools):
    """The "plan" agent is OpenCode's own read-only one. `--auto` (approve everything) is never passed."""
    return ["opencode", "run", "--format", "json", "--agent", "plan", "--model", model, prompt]


def claude_args(model, prompt, tools):
    """No built-in tool unless "read" was granted, no MCP tool, and what would ask is denied."""
    return ["claude", "-p", "--output-format", "stream-json", "--verbose", "--model", model,
            "--tools", "Read" if "read" in tools else "", "--disallowedTools", "mcp__*",
            "--permission-mode", "dontAsk", "--strict-mcp-config", "--no-session-persistence"]


def codex_args(model, prompt, tools):
    return ["codex", "exec", "--json", "--sandbox", "read-only", "--ephemeral", "--model", model, "-"]


def agy_args(model, prompt, tools):
    """`--dangerously-skip-permissions` is never passed."""
    return ["agy", "-p", prompt, "--output-format", "stream-json", "--model", model, "--sandbox"]


# One entry per tool. `args` builds the argument list, `needs` are the options it uses (looked for in the
# help text), `login` is a documented command that says whether somebody is signed in (None: not documented).
ADAPTERS = {
    "opencode": {
        "title": "OpenCode", "executables": ("opencode",),
        "version_args": ["--version"], "help_args": ["run", "--help"], "login": None,
        "args": opencode_args, "needs": ("--format", "--agent", "--model"),
        "schemas": (1,), "stdin": False, "expects": "jsonl", "model_has_provider": True,
        "egress": ("the model provider chosen in the tool", "opencode.ai", "MCP servers and plugins of its own",
                   "any address a tool call opens"),
        "unknown": ("whether credits or a balance can be seen", "what nested agent calls cost",
                    "the shape of its JSON events: not on its pages, written from output seen elsewhere",
                    "the flag that prints its version"),
        "docs": "https://opencode.ai/docs/cli/commands/", "checked": CHECKED,
        "unattended": False,
        "why_not": "Free or promotional models there are limited offers with their own data rules. " + SUBSCRIPTION,
    },
    "claude": {
        "title": "Claude Code", "executables": ("claude",),
        "version_args": ["--version"], "help_args": ["--help"], "login": ["auth", "status"],
        "args": claude_args, "needs": ("--output-format", "--model", "--tools", "--permission-mode"),
        "schemas": (1,), "stdin": True, "expects": "jsonl", "model_has_provider": False,
        "egress": ("Anthropic, or the cloud provider set up in the tool", "MCP servers of the owner's settings",
                   "hooks in the folder's .claude/settings.json unless --bare is used"),
        "unknown": ("how much of a subscription's allowance is left", "what subagents cost",
                    "its cost figure is the tool's own estimate, not the bill"),
        "docs": "https://code.claude.com/docs/en/headless", "checked": CHECKED,
        "unattended": False, "why_not": SUBSCRIPTION,
    },
    "codex": {
        "title": "Codex", "executables": ("codex",),
        "version_args": ["--version"], "help_args": ["exec", "--help"], "login": None,
        "args": codex_args, "needs": ("--json", "--sandbox", "--model"),
        "schemas": (1,), "stdin": True, "expects": "jsonl", "model_has_provider": False,
        "egress": ("OpenAI", "MCP servers of the owner's settings", "web search when the tool uses it"),
        "unknown": ("how much of a plan's allowance is left", "what a turn cost in money",
                    "the options --model and \"--sandbox read-only\" are not on the page that was read"),
        "docs": "https://developers.openai.com/codex/noninteractive/", "checked": CHECKED,
        "unattended": False, "why_not": SUBSCRIPTION,
    },
    "agy": {
        "title": "Antigravity", "executables": ("agy",),
        "version_args": ["--version"], "help_args": ["--help"], "login": None,
        "args": agy_args, "needs": ("--output-format", "--model", "--sandbox"),
        "schemas": (1,), "stdin": False, "expects": "jsonl", "model_has_provider": False,
        "egress": ("Google", "any address a tool call opens"),
        "unknown": ("how much of a plan's allowance is left", "what subagents cost",
                    "which of its tools read and which change files", "the flag that prints its version"),
        "docs": "https://antigravity.google/docs/cli/headless/", "checked": CHECKED,
        "unattended": False, "why_not": SUBSCRIPTION,
    },
}


def create(store):
    store.execute("CREATE TABLE IF NOT EXISTS runtime_permits (id TEXT PRIMARY KEY, digest TEXT, expires REAL, used REAL)")
    store.execute("CREATE TABLE IF NOT EXISTS adapters (name TEXT PRIMARY KEY, disabled INTEGER, why TEXT, at REAL)")


# Looking at what is installed. Only the version and the help text are asked for: no prompt, no key.

def small_env() -> dict:
    """What a probed tool gets from our environment: where programs are and where temporary files go."""
    return {name: os.environ[name] for name in KEPT_ENV if name in os.environ}


def quiet_kwargs() -> dict:
    """How a tool is started: no shell, no window, nothing to read on stdin, no key in its environment,
    and as the head of its own group, so that `cancel` reaches what it starts."""
    kwargs = {"stdin": subprocess.DEVNULL, "env": small_env(), "shell": False}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return kwargs


def run_quiet(argv, timeout=PROBE_SECS) -> dict:
    """Run a version or help command and give its exit code and what it printed. Never raises."""
    try:
        done = subprocess.run(argv, check=False, capture_output=True, timeout=timeout, **quiet_kwargs())
    except subprocess.TimeoutExpired:
        return {"exit": None, "out": "", "timed_out": True}
    except OSError:
        return {"exit": None, "out": "", "timed_out": False}
    out = (done.stdout + b"\n" + done.stderr)[:20000].decode("utf-8", "replace")
    return {"exit": done.returncode, "out": out, "timed_out": False}


def trusted_places() -> list:
    """Folders where an installer puts programs. A program in a download, a temporary or a project
    folder is not one we would start."""
    home = Path.home()
    places = [home / ".local" / "bin", home / ".bun" / "bin", home / ".opencode" / "bin", home / ".cargo" / "bin",
              home / ".npm-global" / "bin", home / "scoop" / "shims"]
    if sys.platform == "win32":
        for name, rest in (("ProgramFiles", ""), ("ProgramFiles(x86)", ""), ("LOCALAPPDATA", "Programs"),
                           ("APPDATA", "npm")):
            if os.environ.get(name):
                places.append(Path(os.environ[name]) / rest)
    else:
        places += [Path("/usr/bin"), Path("/usr/local/bin"), Path("/opt/homebrew/bin"), Path("/opt")]
    return places


def in_trusted_place(path, places=None) -> bool:
    folder = Path(path).resolve().parent
    return any(folder.is_relative_to(Path(place).resolve()) for place in places or trusted_places())


def probe(name, which=shutil.which, run=run_quiet, places=None) -> dict:
    """What is known about one tool on this PC without sending it anything.
    State: missing, installed (found, version unreadable), needs_sign_in, untested, policy_blocked."""
    adapter = known(name)
    found = {"name": name, "state": "missing", "version": None, "executable": None, "trusted_location": False,
             "capabilities": dict.fromkeys(("json", "model", "agent", "sandbox"), False),
             "schemas": list(adapter["schemas"]), "login": "unknown", "blockers": []}
    path = next((path for path in map(which, adapter["executables"]) if path), None)
    if not path:
        return found
    found["executable"] = Path(path).name
    found["trusted_location"] = in_trusted_place(path, places)
    version = VERSION.search(run([path, *adapter["version_args"]], PROBE_SECS)["out"])
    if not version:
        found["state"] = "installed"
        found["blockers"].append("It did not say which version it is.")
        return found
    found["version"] = version.group()[:40]
    help_text = run([path, *adapter["help_args"]], PROBE_SECS)["out"]
    found["capabilities"] = {"json": any(flag in help_text for flag in ("--json", "--format", "--output-format")),
                             "model": "--model" in help_text, "agent": "--agent" in help_text,
                             "sandbox": "--sandbox" in help_text}
    for flag in adapter["needs"]:
        if flag not in help_text:
            found["blockers"].append(f"This version shows no {flag} option.")
    if not found["trusted_location"]:
        found["blockers"].append("It is not in a folder where programs are installed.")
    if not adapter["stdin"] and Path(path).suffix.lower() in (".cmd", ".bat"):
        found["blockers"].append("It starts through a .cmd script, which can't take a prompt as an argument safely.")
    if adapter["login"]:
        found["login"] = "signed_in" if run([path, *adapter["login"]], PROBE_SECS)["exit"] == 0 else "signed_out"
    if found["blockers"]:
        found["state"] = "policy_blocked"
    elif found["login"] == "signed_out":
        found["state"] = "needs_sign_in"
    else:
        found["state"] = "untested"
    return found


def known(name) -> dict:
    if name not in ADAPTERS:
        raise ValueError("Jarvis knows no coding tool by that name.")
    return ADAPTERS[name]


# Writing down what would run.

def plan(name, job, grant) -> dict:
    """The exact run that is proposed, as a list of arguments. Nothing is started.
    job = {"role", "prompt", "model"}; grant = {"max_secs", "max_spend_micro", "tools": []}."""
    adapter = known(name)
    role, prompt, model = (job.get(key) for key in ("role", "prompt", "model"))
    if type(role) is not str or not ROLE.fullmatch(role):
        raise ValueError("Give the job a role in a word or two, like review.")
    if type(prompt) is not str or not prompt.strip() or "\x00" in prompt:
        raise ValueError("The job has no words.")
    if len(prompt) > LONGEST_PROMPT:
        raise ValueError(f"The job's words are longer than {LONGEST_PROMPT} characters.")
    if not adapter["stdin"] and prompt.lstrip().startswith("-"):
        raise ValueError("The job's words may not start with a dash: the tool would read them as an option.")
    exact_model(model, adapter)
    tools = grant.get("tools", [])
    if type(tools) is not list or any(tool not in ALLOWED_TOOLS for tool in tools):
        raise ValueError("Only reading can be allowed. Every other tool is refused.")
    secs, spend = grant.get("max_secs"), grant.get("max_spend_micro", 0)
    if type(secs) is not int or not 0 < secs <= MOST_SECS:
        raise ValueError(f"Give a time limit from 1 to {MOST_SECS} seconds.")
    if type(spend) is not int or spend < 0:
        raise ValueError("Give the most it may cost, in millionths of a dollar, from 0 on.")
    return {"name": name, "role": role, "model": model,
            "argv": adapter["args"](model, prompt, tools), "stdin": prompt if adapter["stdin"] else None,
            "expects": adapter["expects"], "tools": sorted(set(tools)), "max_secs": secs,
            "max_output_bytes": MAX_OUTPUT, "max_spend_micro": spend, "workdir": "<isolated>",
            "launch": False, "handoff": brief(adapter, role, model, prompt)}


def exact_model(model, adapter):
    """One exact model. A word that lets the tool or a service pick ("auto", "latest") is refused."""
    if type(model) is not str or not MODEL.fullmatch(model):
        raise ValueError("Name one exact model.")
    words = re.split(r"[/:]", model.lower())
    if any(word in VAGUE_MODELS for word in words) or words[-1].endswith(("-latest", "-auto")):
        raise ValueError("Name one exact model, not a word like auto or latest.")
    if adapter["model_has_provider"] and "/" not in model:
        raise ValueError("This tool needs the model as provider/model.")


def brief(adapter, role, model, prompt) -> str:
    """What the owner can paste into the tool themselves."""
    return (f"Brief for {adapter['title']} ({role})\nModel: {model}\n"
            "Jarvis did not run this. Paste it into the tool yourself; what comes back is a proposal.\n\n"
            f"{prompt.strip()}\n")


def digest(a_plan) -> str:
    """A plan's fingerprint: a permit is for exactly this run and no other."""
    kept = {key: a_plan.get(key) for key in ("name", "argv", "stdin", "tools", "max_secs", "max_output_bytes",
                                             "max_spend_micro", "workdir")}
    return hashlib.sha256(json.dumps(kept, sort_keys=True).encode()).hexdigest()


# Permits: one run each.

def issue(store, a_plan, now, ttl=300) -> dict:
    """A permit for this exact plan, good once and for a few minutes."""
    if type(ttl) not in (int, float) or not 0 < ttl <= 3600:
        raise ValueError("A permit lasts at most an hour.")
    permit = {"id": secrets.token_hex(16), "digest": digest(a_plan), "expires": now + ttl, "plan": a_plan}
    store.execute("INSERT INTO runtime_permits (id, digest, expires, used) VALUES (?, ?, ?, NULL)",
                  (permit["id"], permit["digest"], permit["expires"]))
    return permit


def use(store, permit_id, a_plan, now) -> bool:
    """Spend a permit. One statement decides, so two starts can't both have it."""
    spent = store.execute("UPDATE runtime_permits SET used=? WHERE id=? AND used IS NULL AND expires > ? AND digest=?",
                          (now, permit_id, now, digest(a_plan))).rowcount == 1
    if spent:
        return True
    row = store.execute("SELECT digest, expires, used FROM runtime_permits WHERE id=?", (permit_id,)).fetchone()
    if not row:
        raise Refused("There is no such permit.")
    if row[2] is not None:
        raise Refused("That permit was used already.")
    if row[1] <= now:
        raise Refused("That permit has expired.")
    raise Refused("That permit is for another run.")


def no_worker(a_plan):
    raise Refused(NO_WORKER)


def start(permit, isolation, spawn=None, *, store, now):
    """Start a planned run through `spawn`, or refuse. It needs an isolation somebody verified, a tool that
    is not switched off and a permit for exactly this plan that was never used. Without `spawn` it refuses:
    this build has nothing that runs a real tool."""
    if type(isolation) is not dict or isolation.get("verified") is not True or not isolation.get("kind"):
        raise Refused(EXPORT_ONLY)
    if type(permit) is not dict or type(permit.get("plan")) is not dict:
        raise Refused("There is no such permit.")
    a_plan = permit["plan"]
    if state(store, a_plan.get("name"))["disabled"]:
        raise Refused("That tool is switched off until you switch it on again.")
    use(store, permit.get("id"), a_plan, now)
    return (spawn or no_worker)({**a_plan, "launch": True, "isolation": isolation["kind"]})


# Reading what a tool prints. Each `*_events` function turns one JSON line of one tool into
# (kind, fields) pairs: None for a line it does not know, an empty list for one it knows and skips.

def fake_v1(line, n):
    kind = line.get("type")
    if kind == "request":
        return [("usage", {"request": line.get("request")})]
    if kind == "usage":
        return [("usage", {"request": line.get("request"), "counts": line})]
    if kind in ("read", "edit"):
        return [(kind, {"target": line.get("path")})]
    if kind == "tool":
        return [("tool", {"target": line.get("name")})]
    if kind == "result":
        return [("result", {"text": line.get("text"), "patch": line.get("patch")})]
    if kind == "error":
        return [("error", {"text": line.get("message")})]
    return [(kind, {})] if kind in ("start", "end") else None


def fake_v2(line, n):
    """The same tool one version later: other names, tokens in a group, totals that add up as it goes."""
    kind = line.get("event")
    tokens = line.get("tokens") or {}
    names = {"session.started": "start", "session.ended": "end"}
    if kind == "model.request":
        return [("usage", {"request": line.get("request_id")})]
    if kind == "model.usage":
        counts = {"input": tokens.get("in"), "output": tokens.get("out"), **tokens}
        return [("usage", {"request": line.get("request_id"), "counts": counts, "cumulative": bool(line.get("totals"))})]
    if kind in ("file.read", "file.write"):
        return [("read" if kind == "file.read" else "edit", {"target": line.get("file")})]
    if kind == "tool.call":
        return [("tool", {"target": line.get("tool")})]
    if kind == "message.final":
        return [("result", {"text": line.get("text"), "patch": line.get("patch")})]
    if kind == "error":
        return [("error", {"text": line.get("message")})]
    return [(names[kind], {})] if kind in names else None


def claude_events(line, n):
    """Claude Code's stream-json: system/init, assistant messages with tool calls, one result at the end."""
    kind = line.get("type")
    child = {"child": True} if line.get("parent_tool_use_id") else {}
    if kind == "system":
        return [("start", {})] if line.get("subtype") == "init" else None
    if kind == "user":
        return []
    if kind == "assistant":
        message = line.get("message") or {}
        usage = message.get("usage") or {}
        events = [("usage", {"request": message.get("id"), **child, "counts": {
            "input": usage.get("input_tokens"), "output": usage.get("output_tokens"),
            "cache_read": usage.get("cache_read_input_tokens"), "cache_write": usage.get("cache_creation_input_tokens")}})]
        for block in message.get("content") or []:
            if type(block) is dict and block.get("type") == "tool_use":
                tool = block.get("name")
                target = (block.get("input") or {}).get("file_path")
                what = "read" if tool == "Read" else "edit" if tool in ("Edit", "Write", "NotebookEdit") else "tool"
                events.append((what, {"target": target if what != "tool" else tool, **child}))
        return events
    if kind == "result":
        usage = line.get("usage") or {}
        events = [("result", {"text": line.get("result")}), ("usage", {"cumulative": True, "counts": {
            "input": usage.get("input_tokens"), "output": usage.get("output_tokens"),
            "cache_read": usage.get("cache_read_input_tokens"), "cache_write": usage.get("cache_creation_input_tokens")}})]
        if line.get("is_error"):
            events.append(("error", {"text": line.get("result")}))
        return [*events, ("end", {})]
    return None


def codex_events(line, n):
    """Codex's `exec --json`: a thread, turns, and items (messages, commands, file changes, tool calls)."""
    kind = line.get("type")
    item = line.get("item") or {}
    if kind == "thread.started":
        return [("start", {})]
    if kind in ("turn.started", "item.started", "item.updated"):
        return []
    if kind == "turn.completed":
        usage = line.get("usage") or {}
        return [("usage", {"request": f"turn-{n}", "cache_in_input": True, "counts": {
            "input": usage.get("input_tokens"), "output": usage.get("output_tokens"),
            "cache_read": usage.get("cached_input_tokens"), "reasoning": usage.get("reasoning_output_tokens")}}),
            ("end", {})]
    if kind in ("turn.failed", "error"):
        return [("error", {"text": line.get("message") or (line.get("error") or {}).get("message")})]
    if kind != "item.completed":
        return None
    what = item.get("type")
    if what == "agent_message":
        return [("result", {"text": item.get("text")})]
    if what == "command_execution":
        return [("tool", {"target": item.get("command")})]
    if what == "file_change":
        return [("edit", {"target": change.get("path")}) for change in item.get("changes") or [] if type(change) is dict]
    if what in ("mcp_tool_call", "web_search"):
        return [("tool", {"target": item.get("tool") or what})]
    return []


def agy_events(line, n):
    """Antigravity's stream-json: init, step_update per step, one result with the totals."""
    kind = line.get("event")
    if kind == "init":
        return [("start", {})]
    if kind == "step_update":
        if line.get("state") != "DONE" or line.get("step_type") != "tool":
            return []
        child = {"child": True} if line.get("subagent_info") else {}
        return [("tool", {"target": line.get("tool_name") or (line.get("tool_info") or {}).get("name"), **child})]
    if kind == "result":
        usage = line.get("usage") or {}
        events = [("result", {"text": line.get("response")}), ("usage", {"cumulative": True, "counts": {
            "input": usage.get("input_tokens"), "output": usage.get("output_tokens"),
            "cache_read": usage.get("cache_read_tokens"), "reasoning": usage.get("thinking_tokens")}})]
        if line.get("status") != "SUCCESS":
            events.append(("error", {"text": line.get("error") or line.get("status")}))
        return [*events, ("end", {})]
    return None


def opencode_events(line, n):
    """OpenCode's `--format json`, as seen in its output (its pages don't describe it): steps and parts."""
    kind = line.get("type")
    part = line.get("part") or {}
    if kind == "step_start":
        return [("usage", {"request": part.get("messageID")})]
    if kind == "text":
        return [("result", {"text": part.get("text")})]
    if kind == "tool_use":
        tool = part.get("tool")
        target = ((part.get("state") or {}).get("input") or {}).get("filePath")
        what = "read" if tool == "read" else "edit" if tool in ("edit", "write", "patch") else "tool"
        return [(what, {"target": target if what != "tool" else tool})]
    if kind == "step_finish":
        tokens = part.get("tokens") or {}
        cache = tokens.get("cache") or {}
        events = [("usage", {"request": part.get("messageID"), "counts": {
            "input": tokens.get("input"), "output": tokens.get("output"), "reasoning": tokens.get("reasoning"),
            "cache_read": cache.get("read"), "cache_write": cache.get("write")}})]
        return [*events, ("end", {})] if part.get("reason") == "stop" else events
    if kind == "error":
        return [("error", {"text": (line.get("error") or {}).get("name")})]
    return None


# (tool, schema version) -> how its lines are read, and where a line keeps its own id and its session
SCHEMAS = {
    ("fake", 1): (fake_v1, ("id",), ("session",)),
    ("fake", 2): (fake_v2, ("event_id",), ("session_id",)),
    ("claude", 1): (claude_events, ("uuid",), ("session_id",)),
    ("codex", 1): (codex_events, (), ("thread_id",)),
    ("agy", 1): (agy_events, (), ("conversation_id",)),
    ("opencode", 1): (opencode_events, (), ("sessionID",)),
}


def without_thoughts(value):
    """A copy without anything named like reasoning or thinking. Only its token count, a number, stays."""
    if type(value) is list:
        return [without_thoughts(item) for item in value
                if not (type(item) is dict and HIDDEN.search(str(item.get("type", ""))))]
    if type(value) is not dict:
        return value
    kept = {}
    for key, inner in value.items():
        thought = type(inner) is dict and HIDDEN.search(str(inner.get("type", "")))
        if thought or (HIDDEN.search(str(key)) and type(inner) not in (int, float, type(None))):
            continue
        kept[key] = without_thoughts(inner)
    return kept


class Decoder:
    """Reads one tool's JSON lines, piece by piece, into events
    `{"v": 1, "kind", "id", ...}`. It never raises on what a tool prints: it counts.
    `counts` says how many lines were unreadable, unknown, too long, repeated or from a nested session."""

    def __init__(self, name, schema, max_output=MAX_OUTPUT):
        if (name, schema) not in SCHEMAS:
            raise ValueError("Jarvis can't read that tool's output in that version.")
        self.read, self.id_keys, self.session_keys = SCHEMAS[(name, schema)]
        self.max_output = max_output
        self.rest = b""
        self.skipping = False
        self.truncated = False
        self.session = None
        self.seen_ids = set()
        self.counts = dict.fromkeys(("bytes", "lines", "invalid", "unknown", "oversized", "duplicates",
                                     "children", "hidden", "stderr_bytes"), 0)

    def feed(self, data: bytes) -> list:
        """Take the next bytes of stdout and give the events of every line that is complete now."""
        if self.truncated:
            return []
        room = self.max_output - self.counts["bytes"]
        if len(data) > room:
            data, self.truncated = data[:room], True
        self.counts["bytes"] += len(data)
        events = []
        *lines, self.rest = (self.rest + data).split(b"\n")
        for raw in lines:
            if self.skipping:
                self.skipping = False
            elif len(raw) > MAX_LINE:
                self.counts["oversized"] += 1
            else:
                events += self.line(raw)
        if len(self.rest) > MAX_LINE and not self.skipping:
            self.skipping = True
            self.counts["oversized"] += 1
        if self.skipping or self.truncated:
            self.rest = b""
        return events

    def feed_err(self, data: bytes):
        """Progress on stderr is only counted, never read or kept."""
        self.counts["stderr_bytes"] += len(data)

    def close(self) -> list:
        """The stream is over: a last line without a line break still counts."""
        rest, self.rest = self.rest, b""
        return self.line(rest) if rest and not self.skipping and not self.truncated else []

    def summary(self) -> dict:
        return {**self.counts, "truncated": self.truncated}

    def line(self, raw) -> list:
        words = raw.decode("utf-8", "replace").strip()
        if not words:
            return []
        self.counts["lines"] += 1
        try:
            line = json.loads(words)
        except ValueError:
            line = None
        if type(line) is not dict:
            self.counts["invalid"] += 1
            return []
        if HIDDEN.search(str(line.get("type", "")) + str(line.get("event", ""))):
            self.counts["hidden"] += 1
            return []
        line = without_thoughts(line)
        own_id = next((str(line[key])[:80] for key in self.id_keys if line.get(key)), None)
        if own_id in self.seen_ids:
            self.counts["duplicates"] += 1
            return []
        if own_id:
            self.seen_ids.add(own_id)
        session = next((str(line[key])[:80] for key in self.session_keys if line.get(key)), None)
        self.session = self.session or session
        other = bool(session and session != self.session)
        found = self.read(line, self.counts["lines"])
        if found is None:
            self.counts["unknown"] += 1
            found = [("unknown", {})]
        events = [self.event(kind, fields, own_id or f"line-{self.counts['lines']}", place, other)
                  for place, (kind, fields) in enumerate(found)]
        self.counts["children"] += sum(1 for event in events if event.get("child"))
        return events

    def event(self, kind, fields, own_id, place, other) -> dict:
        """One event with only what is kept: a short target or text, counts, and whose session it is."""
        made = {"v": 1, "kind": kind, "id": own_id if place == 0 else f"{own_id}#{place}"}
        if other or fields.get("child"):
            made["child"] = True
        for key, longest in (("target", 300), ("text", LONGEST_TEXT), ("patch", MAX_LINE), ("request", 80)):
            if type(fields.get(key)) in (str, int):
                made[key] = str(fields[key])[:longest]
        if kind == "usage":
            counts = fields.get("counts") or {}
            made["counts"] = {name: counts.get(name) if type(counts.get(name)) is int else None for name in COUNTS}
            made["cumulative"] = bool(fields.get("cumulative"))
            made["cache_in_input"] = bool(fields.get("cache_in_input"))
        return made


# Adding up what was read.

def reconcile(events) -> dict:
    """Tokens of a run. A tool that reports running totals: its last total. Else each request once; two
    different numbers for one request make that count unknown (None). None: not reported. 0: it said zero."""
    usage = [event for event in events if event["kind"] == "usage"]
    requests = {}
    for event in usage:
        if event.get("request"):
            requests.setdefault(event["request"], []).append(event["counts"])
    reported = sum(1 for seen in requests.values() if any(n is not None for counts in seen for n in counts.values()))
    totals = [event["counts"] for event in usage if event["cumulative"] and not event.get("child")]
    sums = {}
    for name in COUNTS:
        if totals:
            numbers = [counts[name] for counts in totals if counts[name] is not None]
            falls = any(later < earlier for earlier, later in itertools.pairwise(numbers))
            sums[name] = None if falls or not numbers else numbers[-1]
            continue
        said = [{counts[name] for counts in seen if counts[name] is not None} for seen in requests.values()]
        conflict = any(len(numbers) > 1 for numbers in said)
        known_ones = [next(iter(numbers)) for numbers in said if numbers]
        sums[name] = None if conflict or not known_ones else sum(known_ones)
    return {**sums, "requests": len(requests), "reported": reported, "of": len(requests),
            "cache_in_input": any(event["cache_in_input"] for event in usage)}


def collect(events, exit_code, seen=None) -> dict:
    """What a run left behind, with every reason to doubt it. `seen` is the decoder's `summary()`.
    An exit code of zero is not proof that a change works: nothing here ever says it was checked."""
    seen = seen or {}
    own = [event for event in events if not event.get("child")]
    results = [event for event in own if event["kind"] == "result" and event.get("text")]
    patches = [event["patch"] for event in own if event.get("patch")]
    usage = reconcile(events)
    uncertain = []
    if exit_code != 0:
        uncertain.append("The tool did not end normally." if exit_code is None else f"The tool ended with exit code {exit_code}.")
    if not results:
        uncertain.append("It gave no final answer.")
    if not any(event["kind"] == "end" for event in own):
        uncertain.append("Its output stopped before the end.")
    if any(event["kind"] == "error" for event in events):
        uncertain.append("It reported an error.")
    if seen.get("truncated"):
        uncertain.append("Its output was cut off at the size limit.")
    for key, words in (("invalid", "lines could not be read"), ("oversized", "lines were too long and were dropped"),
                       ("unknown", "events were of a kind Jarvis does not know")):
        if seen.get(key):
            uncertain.append(f"{seen[key]} {words}.")
    if any(event.get("child") for event in events):
        uncertain.append("It started nested sessions: what they used may be missing.")
    if usage["reported"] < usage["of"]:
        uncertain.append(f"Usage: {usage['reported']} of {usage['of']} requests reported.")
    if any(usage[name] is None for name in ("input", "output")):
        uncertain.append("Its token counts are unknown or disagree.")
    return {"explanation": results[-1]["text"] if results else "", "patch": patches[-1] if patches else None,
            "exit": exit_code, "usage": usage, "complete": not uncertain, "uncertain": uncertain, "note": NOT_PROOF}


# Stopping a run.

def cancel(process, grace=3.0) -> dict:
    """Ask a started process to stop, wait `grace` seconds, then end it and everything it started.
    Bounded: it never waits longer than the grace plus a few seconds. Says what happened: "how" is
    "asked" (it ended when asked), "killed" (it had to be ended) or "still_running"; "left" is how many
    of the processes it had started are still running afterwards (None when that can't be looked up).
    A process that has ended but whose parent hasn't collected it yet (a zombie) is not running.
    Asking is SIGTERM to its group; on Windows, where ending the parent first would leave what it started
    running and out of reach, asking is closing its stdin."""
    began = time.monotonic()
    if process.poll() is not None:
        return {"stopped": True, "how": "already_over", "exit": process.returncode, "left": 0, "secs": 0.0}
    group = own_group(process)
    started = family(process)
    how = "asked"
    try:
        if sys.platform == "win32":
            if process.stdin:
                process.stdin.close()
        elif group:
            os.killpg(group, signal.SIGTERM)
        else:
            process.terminate()
        process.wait(grace)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        how = "killed"
    kill_tree(process, group)
    try:
        process.wait(KILL_WAIT)
    except subprocess.TimeoutExpired:
        how = "still_running"
    left = still_running(started)
    return {"stopped": process.poll() is not None and not left, "how": how, "exit": process.poll(), "left": left,
            "secs": round(time.monotonic() - began, 2)}


def family(process) -> list | None:
    """What the process has started so far, looked up before it is ended (afterwards nobody can say whose
    they were). None when the PC can't be asked."""
    try:
        import psutil

        return psutil.Process(process.pid).children(recursive=True)
    except Exception:  # noqa: BLE001 - no psutil, or the process is gone already
        return None


def still_running(started: list | None) -> int | None:
    """How many of them go on after the end. One that has exited and only waits to be collected doesn't."""
    if started is None:
        return None
    import psutil

    left = 0
    _, alive = psutil.wait_procs(started, timeout=KILL_WAIT)
    for one in alive:
        try:
            left += one.is_running() and one.status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            continue
    return left


def own_group(process):
    """The process group it leads (see `quiet_kwargs`), or None. Only a group of its own is ever signalled:
    signalling a group it merely belongs to would reach Jarvis too."""
    if sys.platform == "win32":
        return None
    try:
        return process.pid if os.getpgid(process.pid) == process.pid else None
    except OSError:
        return None


def kill_tree(process, group=None):
    """End the process and what it started: taskkill walks the tree on Windows, elsewhere its group goes."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], check=False, capture_output=True,
                           timeout=KILL_WAIT, stdin=subprocess.DEVNULL, shell=False,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        elif group:
            os.killpg(group, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        pass
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass


# A tool's own word against what was seen.

def target_of(action) -> tuple:
    return (action.get("kind"), str(action.get("target", "")).replace("\\", "/").removeprefix("./"))


def disagrees(reported_events, observed_actions) -> list:
    """Where what the tool reported (its read, edit and tool events) and what a sandbox saw
    (`[{"kind", "target"}]`) are not the same. An empty list: they agree."""
    said = {target_of(event) for event in reported_events if event.get("kind") in ("read", "edit", "tool")}
    seen = {target_of(action) for action in observed_actions}
    return ([{"kind": kind, "target": target, "problem": "unreported", "label": INCOMPLETE}
             for kind, target in sorted(seen - said)]
            + [{"kind": kind, "target": target, "problem": "not_observed", "label": NOT_SEEN}
               for kind, target in sorted(said - seen)])


def judge(store, name, reported_events, observed_actions, now) -> dict:
    """Compare, and switch the tool off when its report left something out or claimed too much."""
    differences = disagrees(reported_events, observed_actions)
    if differences:
        disable(store, name, "What it reported and what it did were not the same.", now)
    return {"differences": differences, "incomplete": any(d["problem"] == "unreported" for d in differences),
            "disabled": bool(differences)}


def disable(store, name, why, now):
    """Switch a tool off until the owner switches it on again."""
    known(name)
    store.execute("INSERT OR REPLACE INTO adapters (name, disabled, why, at) VALUES (?, 1, ?, ?)",
                  (name, str(why)[:300], now))


def enable(store, name, now):
    """The owner switches a tool on again."""
    known(name)
    store.execute("INSERT OR REPLACE INTO adapters (name, disabled, why, at) VALUES (?, 0, '', ?)", (name, now))


def state(store, name) -> dict:
    row = store.execute("SELECT disabled, why, at FROM adapters WHERE name=?", (name,)).fetchone()
    disabled, why, at = row or (0, "", None)
    return {"name": name, "disabled": bool(disabled), "why": why, "at": at}


# For the window.

def connections(store, which=shutil.which, run=run_quiet, places=None) -> list:
    """One row per tool for Models & API keys. A tool on this PC can use a model far away, so no row ever
    says "offline" or "local model": where it runs, where it thinks and who bills are told apart."""
    rows = []
    for name, adapter in ADAPTERS.items():
        found = probe(name, which, run, places)
        off = state(store, name)
        rows.append({
            "name": name, "title": adapter["title"],
            "state": "policy_blocked" if off["disabled"] and found["state"] != "missing" else found["state"],
            "version": found["version"], "wording": SENDS if found["state"] != "missing" else "Not installed",
            "runner": "this PC" if found["state"] != "missing" else "unknown",
            "inference": "provider" if found["state"] != "missing" else "unknown", "billing": "unknown",
            "login": found["login"], "blockers": found["blockers"] + ([off["why"]] if off["disabled"] else []),
            "disabled": off["disabled"], "egress": list(adapter["egress"]), "unknown": list(adapter["unknown"]),
            "docs": adapter["docs"], "checked": adapter["checked"],
            "unattended": adapter["unattended"], "why_not": adapter["why_not"],
            "handoff_only": True, "why_handoff": WHY_HANDOFF,
        })
    return rows

"""Reading Jarvis's own source for things worth a look (round 4, brief 03).

Only reads: Python goes through `ast`, the page's scripts and markup through plain text. Nothing
of the checkout is imported or run, so a broken or hostile file can do nothing here. What a file
holds is kept per content (cache), and a rule runs again only when one of its files changed.

A rule that reads source can't know what happens at run time, so its findings say
"needs_verification". Two of them can be confirmed on disposable data (CONFIRM); that runs the
project's own functions and is for a build or a test, never for the running app: pass
scope["confirm"] = an empty folder.

review(scope) is the source the review queue calls (plugins/growth/reviews.py).
"""
import ast
import hashlib
import inspect
import json
import re
import sqlite3
import time
from html.parser import HTMLParser
from pathlib import Path

from plugins.growth import findings, source_policy

ANALYZER = 3  # raise it when a rule or what is kept per file changes: everything is read again
FOLDERS = source_policy.PURPOSES["rules"]["folders"]
KINDS = {".py": "python", ".js": "script", ".html": "page", ".json": "json", ".css": "style", ".kt": "android"}
MOST_FILES = 5000
VOID = {"input", "br", "img", "meta", "link", "hr", "use", "source", "path"}


# The index


def wanted(root: Path, path: Path) -> bool:
    """A source file of Jarvis inside the checkout: no build product, data, key or link out of it."""
    return source_policy.allowed(root, path, "rules")


def read_facts(name: str, text: str) -> dict:
    """What is kept of one file: names and places, never its text."""
    kind = KINDS[Path(name).suffix]
    facts = {"kind": kind, "lines": text.count("\n") + 1}
    if kind == "python":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return facts | {"broken": True}
        facts["symbols"] = [[node.name, node.lineno] for node in ast.walk(tree)
                            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)]
        facts["imports"] = sorted({alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
                                  | {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module})
        facts["routes"] = [[how, path] for how, path in re.findall(r'add_(get|post|put|delete)\("([^"]+)"', text)]
        facts["asks"] = sorted(set(re.findall(r'"(/api/[a-z/_{}]+)', text)))
    elif kind == "script":
        facts["functions"] = [[found[1], text.count("\n", 0, found.start()) + 1]
                              for found in re.finditer(r"(?m)^(?:async )?function (\w+)\(", text)]
        facts["handlers"] = sorted(set(re.findall(r'\$\("([\w-]+)"\)\.(?:on\w+ =|addEventListener)', text)))
        facts["asks"] = sorted(set(re.findall(r'"(/api/[a-z/_]+)', text)))
    elif kind == "page":
        facts["ids"] = sorted(set(re.findall(r'\bid="([\w-]+)"', text)))
    elif kind == "style":  # styling is indexed, so a change in it counts as a change; no rule reads it yet
        facts["names"] = sorted(set(re.findall(r"var\((--[\w-]+)", text)))[:400]
    elif kind == "android":
        facts["symbols"] = [[found[1], text.count("\n", 0, found.start()) + 1]
                            for found in re.finditer(r"(?m)^\s*(?:class|object|fun) (\w+)", text)]
    elif name.endswith("plugin.json"):
        try:
            manifest = json.loads(text)
            facts["plugin"] = {"name": manifest.get("name"), "permissions": manifest.get("permissions", []),
                               "settings": sorted(manifest.get("settings", {}))}
        except (ValueError, AttributeError):
            facts["broken"] = True
    return facts


def index(root: Path, cache, stop=lambda: False, deadline: float | None = None) -> dict:
    """Every wanted file's facts by its path from the root. Files whose content is known are not
    read again; one that moved keeps its facts; one that is gone leaves the cache.
    complete: False when it had to stop early (stop(), the deadline, too many files)."""
    before = cache.get("index") or {}
    known = before.get("files", {}) if before.get("analyzer") == ANALYZER else {}
    by_content = {facts["digest"]: facts for facts in known.values()}
    files, counts, complete = {}, {"read": 0, "reused": 0, "moved": 0}, True
    for folder in FOLDERS:
        if not (root / folder).is_dir():
            continue
        for path in sorted((root / folder).rglob("*")):
            if stop() or (deadline and time.monotonic() > deadline) or len(files) >= MOST_FILES:
                complete = False
                break
            if not path.is_file() or not wanted(root, path):
                continue
            name = path.relative_to(root).as_posix()
            try:
                content = path.read_bytes()
            except OSError:
                continue
            mark = hashlib.sha256(content).hexdigest()[:16]
            if known.get(name, {}).get("digest") == mark:
                files[name], counts["reused"] = known[name], counts["reused"] + 1
            elif mark in by_content:
                files[name], counts["moved"] = by_content[mark], counts["moved"] + 1
            else:
                files[name] = read_facts(name, content.decode("utf-8", "replace")) | {"digest": mark}
                counts["read"] += 1
    gone = sorted(set(known) - set(files)) if complete else []
    cache["index"] = {"analyzer": ANALYZER, "files": files if complete else known | files}
    return {"files": files, "gone": gone, "complete": complete, **counts}


# The rules. Each gets read(name) -> the file's text ("" when it isn't there) and the build.


def lines_until(text: str, start: str, end: str) -> str:
    begins = text.find(start)
    if begins < 0:
        return ""
    ends = text.find(end, begins + len(start))
    return text[begins:ends if ends > 0 else len(text)]


class SettingsActions(HTMLParser):
    """The buttons in the settings panel that open something ("Add a provider"), and whether
    each stands in a row the settings search lists (.setting, .row) or says so itself (data-find)."""

    def __init__(self):
        super().__init__()
        self.open: list[tuple[str, dict]] = []
        self.actions: list[dict] = []
        self.button: dict | None = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "button" and any(one.get("id") == "settings" for _, one in self.open):
            classes = " ".join(one.get("class") or "" for _, one in self.open).split()
            self.button = {"id": attrs.get("id", ""), "text": "", "line": self.getpos()[0],
                           "tab": any("data-tab" in one for _, one in self.open),
                           "listed": "data-find" in attrs or bool({"setting", "row", "plugin", "settings-tabs"} & set(classes))}
        if tag not in VOID:
            self.open.append((tag, attrs))

    def handle_data(self, data):
        if self.button is not None:
            self.button["text"] += data

    def handle_endtag(self, tag):
        if tag == "button" and self.button is not None:
            self.button["text"] = " ".join(self.button["text"].split())
            self.actions.append(self.button)
            self.button = None
        if any(name == tag for name, _ in self.open):  # an end without its start closes nothing
            while self.open.pop()[0] != tag:
                pass


def settings_search(read, build) -> list[dict]:
    """A button in Settings that opens a form, which the search over the settings can't find."""
    page, script = read("ui/web/index.html"), read("ui/web/prefs.js")
    search = lines_until(script, "function settingTargets()", "\nfunction findSettings")
    if not page or not search:
        return []
    reader = SettingsActions()
    reader.feed(page)
    lists_actions = re.search(r"data-find|setting-actions|querySelectorAll\([^)]*button", search)
    found = []
    for action in reader.actions:
        opens_something = action["text"].startswith("Add") or action["id"].endswith(("-new", "-add"))
        in_search = (action["id"] and action["id"] in search) or f'"{action["text"]}"' in search
        if not (action["tab"] and opens_something) or action["listed"] or lists_actions or in_search:
            continue
        found.append(findings.make(
            "settings.search.misses_action", "Settings search", build, "code",
            f"ui/web/index.html:{action['line']} (#{action['id']})",
            f"“{action['text']}” opens a form, but the search over the settings only lists rows with a title and plugin fields.",
            "Typing what the form is for (its service names, “API key”) finds nothing, so it is reached only by knowing its tab.",
            "needs_verification",
            "List actions in settingTargets() too, with the words of what they open, and let Enter open the form and focus its first empty field.",
            f"In the settings search type the action's words and press Enter: “{action['text']}” is open and has the focus.",
            scenario=action["id"] or action["text"],
            evidence=[f"ui/web/prefs.js settingTargets {findings.digest(search)}", f"ui/web/index.html {findings.digest(page)}"]))
    return found


CALL_STATE = re.compile(r"\bcall\.\w+\s*=(?!=)|new WebSocket\(|callListen\(\)|callState\(")
CALL_OWNER = re.compile(r"call\.id\b|\bmine\b|current\(\)|\battempt\b|socketTry|signal\.aborted")


def call_callbacks(read, build) -> list[dict]:
    """In the phone's call: after an await, the call's state is changed without asking whether
    the call that started the wait is still the one that is on."""
    text = read("plugins/companion/web/call.js")
    found = []
    for function in re.finditer(r"(?ms)^async function (\w+)\([^)]*\) \{\n(.*?)^\}", text):
        name, body = function[1], function[2]
        waited = body.find("await ")
        after = body[waited:] if waited >= 0 else ""
        if not CALL_STATE.search(after) or CALL_OWNER.search(after):
            continue
        line = text.count("\n", 0, function.start()) + 1
        found.append(findings.make(
            "calls.callback.without_owner", "Phone call", build, "code",
            f"plugins/companion/web/call.js:{line} ({name})",
            f"{name}() changes the call after an await and never asks whose call it is (call.id, an attempt, an abort signal).",
            "If the call ends and another starts during that wait, what comes back may land in the new call. "
            "Reading the source can't show whether that can happen here.",
            "needs_verification",
            f"Keep the call's id before the await in {name}() and return when it is no longer the same; no rewrite of the file.",
            f"A page test that holds {name}()'s wait back, ends the call, starts another and lets it go: the new call is unchanged.",
            scenario=name, evidence=[f"plugins/companion/web/call.js {findings.digest(text)}"]))
    return found


def names_used(text: str) -> set[str]:
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return set()
    return ({node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
            | {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
            | {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
            | {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant)
               and isinstance(node.value, str) and node.value.isidentifier()})


def timing_definition(read, build) -> list[dict]:
    """Growth's week or the "Slow" mark goes by the first sound while Speed goes by the useful answer."""
    report, turns, speed = (names_used(read(name)) for name in
                            ("plugins/growth/report.py", "core/turns.py", "core/latency.py"))
    if "useful_write" not in speed and "useful_result" not in speed:
        return []
    behind = [where for where, names in (("plugins/growth/report.py (week)", report), ("core/turns.py (find_problems)", turns))
              if names and not names & {"useful_result", "useful_write", "is_slow", "useful"}
              and names & {"first_sound", "audio_ms"}]
    if not behind:
        return []
    return [findings.make(
        "timing.first_sound_as_answer", "Growth week", build, "code", " and ".join(behind),
        "Speed counts the wait for the useful answer (core/latency.py); here the first sound counts, "
        "which an acknowledgement before a tool makes early.",
        "An answer after 6,460 ms behind a “One moment” at 810 ms is shown as 810 ms and is never marked Slow.",
        "needs_verification",
        "Use the one definition from core/latency.py in both places and keep the first sound as a second line.",
        "Three invented turns (end of speech 260 ms before, acknowledgement written at 550 ms, answer at 6,200 ms): "
        "useful 6,460 ms, three Slow marks, first sound 810 ms.",
        evidence=[f"{name} {findings.digest(read(name))}" for name in ("plugins/growth/report.py", "core/turns.py", "core/latency.py")])]


def provider_removal(read, build) -> list[dict]:
    """Removing the AI service that answers hands its work to Claude without a question."""
    text = read("core/providers.py")
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    remove = next((node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "remove"), None)
    if remove is None:
        return []
    roles = {node.value for node in ast.walk(remove) if isinstance(node, ast.Constant) and node.value in ("brain", "jobs_brain")}
    to_claude = any(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "set"
                    and any(isinstance(arg, ast.Name) and arg.id == "CLAUDE" for arg in call.args) for call in ast.walk(remove))
    asked = len(remove.args.args) + len(remove.args.kwonlyargs) > 2  # the caller says what takes over
    if not (to_claude and roles) or asked:
        return []
    return [findings.make(
        "providers.remove.changes_destination", "AI services", build, "code",
        f"core/providers.py:{remove.lineno} (remove)",
        "remove() sets every role the service had (" + ", ".join(sorted(roles)) + ") to Claude and says nothing about it.",
        "From the next question on, what you say and what tools find goes to another company than the one you chose. "
        "No request was observed: this is what the settings say afterwards.",
        "needs_verification",
        "Before removing, show the roles the service has and let the owner pick what takes over or pause them; "
        "never pick for them.",
        "With a disposable settings database and a pretend keyring: a service that answers and does the background "
        "jobs is removed; neither role changed without a choice.",
        evidence=[f"core/providers.py {findings.digest(text)}"])]


def asks_before_a_picture(source: str) -> bool:
    """Whether the reviewer compares what is known about a model's "images" with a list of answers before it sends one."""
    try:
        compared = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Compare)]
    except SyntaxError:
        return False
    return any(isinstance(node.left, ast.Subscript) and isinstance(node.left.slice, ast.Constant)
               and node.left.slice.value == "images" and isinstance(node.ops[0], ast.In) for node in compared)


def model_capabilities(read, build) -> list[dict]:
    """A Growth job that needs pictures, while a saved service says nothing about what its model can take and
    nothing asks for it before a picture is sent."""
    try:
        tree = ast.parse(read("plugins/growth/models.py"))
        jobs = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "JOBS" for target in node.targets))
    except (SyntaxError, ValueError, StopIteration):
        return []
    services = read("core/providers.py")
    says_what_it_takes = re.search(r'"(images|vision|takes|capabilities)"', services)
    asked = asks_before_a_picture(read("plugins/growth/reviewer.py"))
    found = []
    for name, job in jobs.items() if isinstance(jobs, dict) else ():
        needs = " ".join(str(job.get(key, "")) for key in ("needs", "sends")) if isinstance(job, dict) else ""
        if re.search(r"(?i)\b(image|picture|screenshot|screen image)s?\b", needs) and not says_what_it_takes and not asked:
            found.append(findings.make(
                "models.capability.not_declared", "Growth models", build, "code", f"plugins/growth/models.py (JOBS[{name!r}])",
                f"The job “{job.get('title', name)}” sends pictures, and a saved AI service has no field for whether its model takes them.",
                "A text-only model could be chosen for it and would fail, or answer without having seen the picture. "
                "Whether a given model takes pictures can't be read from the source.",
                "needs_verification",
                "Keep what a model takes (text, pictures) with the service, as observed, advertised or unknown, and offer the job only models that fit.",
                "Choosing a service without picture support for this job is refused with the reason; a text test alone doesn't mark pictures as working.",
                scenario=name, evidence=[f"core/providers.py {findings.digest(services)}"]))
    return found


RULES = [
    {"id": "settings.search.misses_action", "area": "setup", "what": "every action in Settings can be found by the settings search",
     "files": ("ui/web/index.html", "ui/web/prefs.js"), "run": settings_search},
    {"id": "providers.remove.changes_destination", "area": "setup", "what": "removing an AI service never moves its work to another one by itself",
     "files": ("core/providers.py",), "run": provider_removal},
    {"id": "calls.callback.without_owner", "area": "phone calls", "what": "what comes back late in a phone call asks whose call it is",
     "files": ("plugins/companion/web/call.js",), "run": call_callbacks},
    {"id": "timing.first_sound_as_answer", "area": "voice", "what": "Speed, the Slow mark and Growth count the same wait",
     "files": ("plugins/growth/report.py", "core/turns.py", "core/latency.py"), "run": timing_definition},
    {"id": "models.capability.not_declared", "area": "growth", "what": "a Growth job gets a model that can take what it sends",
     "files": ("plugins/growth/models.py", "plugins/growth/reviewer.py", "core/providers.py"), "run": model_capabilities},
]


# Confirming on disposable data: the project's own functions, a throwaway database, a pretend keyring.


class PretendKeyring:
    kept: dict = {}  # noqa: RUF012 - one pretend keyring for the short time it stands in

    def __init__(self, owner):
        self.owner = owner

    def get(self, key):
        return self.kept.get((self.owner, key))

    def set(self, key, value):
        self.kept[self.owner, key] = value

    def delete(self, key):
        self.kept.pop((self.owner, key), None)


def removal_resets_roles(folder: Path) -> bool | None:
    """True: removing the service that answers and does the jobs left both with Claude, unasked.
    False: it didn't. None: remove() now wants to be told more, so the old advice is over."""
    from core import providers
    from core.db import connect
    from core.settings import Settings

    if len(inspect.signature(providers.remove).parameters) != 2:
        return None
    real, providers.Secrets = providers.Secrets, PretendKeyring
    db = connect(folder / "review-settings.db")
    try:
        settings = Settings(db)
        service = providers.add(settings, {"name": "Invented", "base_url": "https://invented.example/v1",
                                           "model": "invented-1", "key": "not-a-key"})
        settings.set("brain", service["id"])
        settings.set("jobs_brain", service["id"])
        try:
            providers.remove(settings, service["id"])
        except Exception:  # noqa: BLE001 - it refuses to remove a service that is in use
            return False
        return settings.get("brain") == settings.get("jobs_brain") == providers.CLAUDE
    finally:
        providers.Secrets = real
        PretendKeyring.kept.clear()
        db.close()


ACKNOWLEDGED = {"endpoint_ms": 260, "stt_ms": 100, "request_ms": 150, "llm_ms": 300, "tool_ms": 400,
                "filler_ms": 500, "audio_ms": 500, "output_ms": 550, "tool_done_ms": 4750,
                "answer_text_ms": 4800, "answer_synthesis_ms": 4900, "answer_ms": 6100, "answer_output_ms": 6200}
USEFUL_MS, FIRST_SOUND_MS = 6460, 810


def week_shows_first_sound(folder: Path) -> bool | None:
    """True: for one invented answer (6,460 ms behind an acknowledgement at 810 ms) Growth's week has
    no figure of 6,460 ms. False: it has. None: it couldn't be tried."""
    from core.db import connect
    from plugins.growth import report

    db = connect(folder / "review-turns.db")
    try:
        have = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
        row = {"ts": time.time() - 600, "how": "voice", "text": "invented", "reply": "Invented.",
               "answered_by": "Claude", "route": "model+tools"} | ACKNOWLEDGED
        row = {name: value for name, value in row.items() if name in have}
        db.execute(f"INSERT INTO turns ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
        week = report.week(db, time.time())
        week = week[0] if isinstance(week, tuple) else week
        return USEFUL_MS not in numbers_in(week)
    except (sqlite3.Error, TypeError, KeyError):
        return None
    finally:
        db.close()


def numbers_in(value) -> set:
    if isinstance(value, dict):
        return set().union(*(numbers_in(one) for one in value.values())) if value else set()
    if isinstance(value, list | tuple):
        return set().union(*(numbers_in(one) for one in value)) if value else set()
    return {value} if isinstance(value, int | float) and not isinstance(value, bool) else set()


CONFIRM = {"providers.remove.changes_destination": (removal_resets_roles, "a disposable settings database and a pretend keyring: both roles were Claude after remove()"),
           "timing.first_sound_as_answer": (week_shows_first_sound, "one invented turn in a disposable database: the week shows no 6,460 ms")}


def confirmed(found: list[dict], folder: Path) -> list[dict]:
    """The findings after trying them: one that showed is "verified" and says what was run, one
    that didn't show is dropped (the source looked like it, the behaviour isn't there)."""
    kept = []
    for finding in found:
        if finding["rule"] not in CONFIRM:
            kept.append(finding)
            continue
        check, what = CONFIRM[finding["rule"]]
        showed = check(folder)
        if showed:
            kept.append(finding | {"confidence": "verified", "evidence": [*finding["evidence"], what]})
        elif showed is None:
            kept.append(finding)
    return kept


# The source for the review queue


def review(scope: dict) -> dict:
    """Every rule of the scope's area over the checkout at scope["root"]. Without a checkout
    nothing can be read: that is said, and no finding is made up."""
    root, build, cache = scope.get("root"), scope.get("build") or "unknown", scope["cache"]
    stop, deadline, area = scope.get("stop") or (lambda: False), scope.get("deadline"), scope.get("area") or "all"
    rules = [rule for rule in RULES if area in ("all", rule["area"])]
    if root is None or not Path(root).is_dir():
        return {"findings": [], "evidence": "runtime",
                "checked": [{"check": rule["id"], "what": f"not read: no source checkout ({rule['what']})", "reused": False,
                             "state": "skipped"} for rule in rules]}
    root = Path(root)
    files = index(root, cache, stop, deadline)

    def read(name: str) -> str:
        path = root / name
        if name not in files["files"] or not wanted(root, path):
            return ""
        return path.read_text(encoding="utf-8", errors="replace")

    found, checked = [], []
    for rule in rules:
        if stop() or (deadline and time.monotonic() > deadline):
            checked.append({"check": rule["id"], "what": f"not finished: the review had to stop ({rule['what']})", "reused": False,
                            "state": "incomplete"})
            continue
        inputs = findings.digest(f"{ANALYZER}|{build}|" + "|".join(files["files"].get(name, {}).get("digest", "-") for name in rule["files"]))
        before = cache.get(f"rule:{rule['id']}")
        reused = bool(before) and before["inputs"] == inputs
        if not reused:
            before = {"inputs": inputs, "findings": rule["run"](read, build)}
            if files["complete"]:
                cache[f"rule:{rule['id']}"] = before
        found += before["findings"]
        checked.append({"check": rule["id"], "what": rule["what"], "reused": reused})
    if scope.get("confirm"):
        found = confirmed(found, Path(scope["confirm"]))
    return {"findings": found, "checked": checked, "evidence": "build" if scope.get("confirm") else "runtime",
            "files": files["read"] + files["reused"] + files["moved"]}

"""Growth's night shift: while the owner sleeps, Jarvis reads its own source code part by part with the AI the
owner connected, and looks for mistakes and improvements.

One step is one part of one file. The model gets that part and nothing else: never a conversation, a file of
the owner's or a key. What it answers is only text, and our code decides what to keep: the lines it wants to
change must really be there, once, and the changed file must still be readable code. Then a second request
tries to prove the suggestion wrong, and only what survives is shown, as before and after.

In a source checkout each fix also becomes a commit on a branch of its own (BRANCH). The owner's files, their
branch and the running Jarvis stay as they are: nothing is run, merged or pushed here.

It works between two hours, or from "Good night" on, when nobody uses the PC, and stops at the limits of the
night. night_text.py has what is said to the model and how its answer is read.
"""
import asyncio
import hashlib
import os
import re
import subprocess
import threading
import time
import zipfile
from collections import deque
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from core import llm, providers, usage
from core.paths import PROJECT_DIR
from core.secrets import Secrets
from core.settings import Settings, env_var
from plugins.growth import night_text, source_policy

BRANCH = "growth/night"
PACKED = "SOURCE.zip"  # the source an installed Jarvis carries (jarvis.spec)
AREAS = {"core": "Core", "brain": "Brain", "voice": "Voice", "ui": "Window", "plugins": "Plugins", "android": "Phone app"}
CLAUDE_MODELS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
IDLE_SECS = 10 * 60  # nobody touched the PC for so long: it is free
AGAIN_SECS = 30 * 86400  # a part that didn't change is read again after this
REST_SECS = {"limit": 10 * 60, "offline": 5 * 60}  # after "too many requests", and without a connection
MOST_RESTS = 8  # so often in a row nothing came back: enough for this night
ANSWER_TOKENS = 6000
CHARS_PER_TOKEN = 3
SHOWN_FINDS, SHOWN_NIGHTS = 60, 14
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CHOICES = {"on_": (0, 1), "start": (0, 23), "until": (0, 23), "parts": (1, 500), "cents": (0, 10_000), "fix": (0, 1)}


class Folder:
    """The source as files in a checkout."""

    def __init__(self, root: Path):
        self.root = root

    def files(self) -> dict[str, float]:
        """Path from the root → when it was changed."""
        return {path.relative_to(self.root).as_posix(): path.stat().st_mtime for area in AREAS
                for path in sorted((self.root / area).rglob("*"))
                if path.is_file() and source_policy.allowed(self.root, path, "rules")}

    def text(self, name: str) -> str:
        return (self.root / name).read_text(encoding="utf-8", errors="replace")


class Packed:
    """The source as it was packed with an installed Jarvis."""
    root = None

    def __init__(self, archive: Path):
        self.archive = archive

    def files(self) -> dict[str, float]:
        with zipfile.ZipFile(self.archive) as packed:
            return dict.fromkeys(packed.namelist(), 0.0)

    def text(self, name: str) -> str:
        with zipfile.ZipFile(self.archive) as packed:
            return packed.read(name).decode("utf-8", errors="replace")


def pack(folder: Path, root: Path) -> Path:
    """SOURCE.zip for a built app (jarvis.spec), so the night shift has something to read there."""
    folder.mkdir(parents=True, exist_ok=True)
    source, path = Folder(root), folder / PACKED
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as packed:
        for name in source.files():
            packed.writestr(name, source.text(name))
    return path


def create(store):
    store.executescript("""
        CREATE TABLE IF NOT EXISTS night (id INTEGER PRIMARY KEY CHECK(id=1), on_ INTEGER DEFAULT 0,
            service TEXT DEFAULT '', model TEXT DEFAULT '', start INTEGER DEFAULT 1, until INTEGER DEFAULT 6,
            parts INTEGER DEFAULT 60, cents INTEGER DEFAULT 100, fix INTEGER DEFAULT 1);
        INSERT OR IGNORE INTO night (id) VALUES (1);
        CREATE TABLE IF NOT EXISTS night_runs (id INTEGER PRIMARY KEY, night TEXT, by_ TEXT, started REAL, ends REAL,
            ended REAL, state TEXT DEFAULT 'working', why TEXT DEFAULT '', model TEXT, parts INTEGER DEFAULT 0,
            found INTEGER DEFAULT 0, thrown INTEGER DEFAULT 0, fixed INTEGER DEFAULT 0, requests INTEGER DEFAULT 0,
            tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, dollars REAL);
        CREATE TABLE IF NOT EXISTS night_read (digest TEXT PRIMARY KEY, path TEXT, read REAL);
        CREATE TABLE IF NOT EXISTS night_finds (id INTEGER PRIMARY KEY, key TEXT UNIQUE, run INTEGER, at REAL, path TEXT,
            line INTEGER, kind TEXT, title TEXT, why TEXT, before TEXT, after TEXT, state TEXT DEFAULT 'open',
            commit_ TEXT DEFAULT '', decided REAL);
    """)
    store.execute("UPDATE night_runs SET state='stopped', ended=started, why='Jarvis was closed.' WHERE state='working'")


def short(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def rows(store, sql, *values) -> list[dict]:
    cursor = store.execute(sql, values)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor]


def in_hours(hour: int, start: int, until: int) -> bool:
    return start <= hour < until if start < until else hour >= start or hour < until


def next_end(now: datetime, until: int) -> float:
    """The next time it is `until` o'clock."""
    end = now.replace(hour=until, minute=0, second=0, microsecond=0)
    return (end if end > now else end + timedelta(days=1)).timestamp()


def git(root: Path, *args: str, text: str | None = None, index: Path | None = None) -> str:
    env = os.environ | ({"GIT_INDEX_FILE": str(index)} if index else {})
    done = subprocess.run(["git", "-c", "user.name=Jarvis Growth", "-c", "user.email=growth@jarvis.local", *args],
                          cwd=root, capture_output=True, input=None if text is None else text.encode(), timeout=60, check=True,
                          env=env, creationflags=CREATE_NO_WINDOW)
    return done.stdout.decode("utf-8", errors="replace")


def commit_fix(root: Path, find: dict) -> str:
    """The fix as one commit on BRANCH, or "" when it doesn't fit there. Works on git's own store with an index
    of its own: the owner's files, index and branch are never touched."""
    ref = f"refs/heads/{BRANCH}"
    index = Path(git(root, "rev-parse", "--absolute-git-dir").strip()) / "jarvis-growth-index"
    try:
        tip = git(root, "rev-parse", "--verify", "--quiet", ref).strip()
    except subprocess.CalledProcessError:
        tip = git(root, "rev-parse", "HEAD").strip()
    try:
        there = git(root, "show", f"{tip}:{find['path']}").replace("\r\n", "\n")
        changed, problem = night_text.changed(find["path"], there, find["before"], find["after"])
        if problem:
            return ""
        blob = git(root, "hash-object", "-w", "--stdin", text=changed).strip()
        mode = git(root, "ls-tree", tip, "--", find["path"]).split()[0]
        git(root, "read-tree", tip, index=index)
        git(root, "update-index", "--cacheinfo", f"{mode},{blob},{find['path']}", index=index)
        tree = git(root, "write-tree", index=index).strip()
        commit = git(root, "commit-tree", tree, "-p", tip, text=f"{find['title']}\n\n{find['why']}\n\nFound by Growth's night shift.\n").strip()
        git(root, "update-ref", ref, commit)
        return commit[:9]
    except (subprocess.SubprocessError, OSError, IndexError):
        return ""
    finally:
        index.unlink(missing_ok=True)


class NightShift:
    def __init__(self, ctx, watcher):
        self.ctx, self.watcher, self.store = ctx, watcher, ctx.store
        self.lock = threading.RLock()
        self.ask = llm.complete  # tests put a stand-in here
        self.clock = time.time
        self.idle_secs = lambda: 0  # the plugin says how long nobody touched the PC
        self.pc = lambda: ""  # the plugin says why the PC should be left alone (a low battery, heavy work)
        self.packed = PROJECT_DIR / PACKED
        self.reading, self.waits, self.rests, self.rest_until = "", "", 0, 0.0
        self.trail = deque(maxlen=5)  # what was read just now, newest first, for the page
        create(self.store)

    # What the owner chose

    def choice(self) -> dict:
        return rows(self.store, "SELECT * FROM night")[0]

    def settings(self) -> dict:
        return Settings(self.ctx.main_db).all()

    def ai(self) -> dict | None:
        """Who reads: {"name", "model", "provider"} (provider None for Claude), or None when nobody can."""
        chosen = self.choice()
        if chosen["service"] == providers.CLAUDE:
            return {"name": "Claude", "model": chosen["model"] or CLAUDE_MODELS[0], "provider": None} if env_var("ANTHROPIC_API_KEY") else None
        found = next((one for one in self.settings()["providers"] if one["id"] == chosen["service"]), None)
        return found and {"name": found["name"], "model": found["model"], "provider": found}

    def source(self):
        found = self.watcher.source_root()
        if found and found["root"]:
            return Folder(found["root"])
        return Packed(self.packed) if self.packed.is_file() else None

    # What there is to read

    def parts(self) -> list[dict]:
        """Every part of the source: {path, first, lines, digest, changed}."""
        source = self.source()
        if not source:
            return []
        found = []
        for path, changed in source.files().items():
            for first, lines in night_text.split(source.text(path)):
                found.append({"path": path, "first": first, "lines": lines, "changed": changed,
                              "digest": short(path + "\n" + "\n".join(lines))})
        return found

    def trouble(self) -> dict[str, list[str]]:
        """Path → what went wrong there on this PC: kinds of errors and code lines, never what was said."""
        found: dict[str, list[str]] = {}
        for place, times, what, trace in self.ctx.main_db.execute(
                "SELECT place, times, what, trace FROM problems WHERE reviewed IS NULL AND kind != 'action' ORDER BY times DESC LIMIT 60"):
            module, _, function = place.partition(":")
            kind = re.search(r"\((\w+)\)\s*$", what or "")
            at = [line.strip() for line in (trace or "").splitlines() if line.startswith("  File ")]
            code = [re.sub(r'File ".*[\\/](\w+\.py)"', r"\1", line) for line in at[-3:]]
            found.setdefault(module.replace(".", "/") + ".py", []).append(
                f"{function}: {kind[1] if kind else 'a warning'}, {times} times. {' <- '.join(code)}")
        return found

    def next_part(self, parts: list[dict], trouble: dict) -> dict | None:
        """The part that is worth most: where something went wrong, then what changed last, then the oldest look."""
        read = dict(self.store.execute("SELECT digest, read FROM night_read"))
        now = self.clock()
        waiting = [part for part in parts if now - read.get(part["digest"], 0) > AGAIN_SECS]
        return min(waiting, key=lambda part: (part["digest"] in read, part["path"] not in trouble, -int(part["changed"] // 86400),
                                              part["digest"]), default=None)

    # The night

    def run(self) -> dict | None:
        """The night that is going on."""
        found = rows(self.store, "SELECT * FROM night_runs WHERE state='working' ORDER BY id DESC LIMIT 1")
        return found[0] if found else None

    def begin(self, by: str, ends: float) -> dict:
        ai = self.ai()
        now = self.clock()
        self.rests, self.rest_until, self.waits = 0, 0.0, ""
        self.store.execute("INSERT INTO night_runs (night, by_, started, ends, model) VALUES (?, ?, ?, ?, ?)",
                           (night_of(now), by, now, ends, f"{ai['name']} · {ai['model']}" if ai else ""))
        return self.run()

    def end(self, state: str, why: str):
        run = self.run()
        self.reading = self.waits = ""
        if run:
            self.store.execute("UPDATE night_runs SET state=?, why=?, ended=? WHERE id=?", (state, why, self.clock(), run["id"]))

    def cannot(self) -> str:
        """Why no night can begin at all, for the owner; "" when everything is ready."""
        if not self.choice()["service"]:
            return "Connect an AI first."
        if not self.ai():
            return "The AI you chose isn't connected any more. Choose one."
        return "" if self.source() else "This Jarvis came without its source code. Update Jarvis, or choose the source folder."

    def not_now(self, by: str) -> str:
        """Why the next part has to wait, or ""."""
        if self.watcher.halted():
            return "Growth is paused"
        if busy := self.watcher.busy(True):
            return busy
        if by == "you":
            return ""
        if self.idle_secs() < IDLE_SECS and by == "clock":
            return "you are at the PC"
        return self.pc()

    def due(self) -> bool:
        """Is it time to begin by the clock? Once a night."""
        chosen, now = self.choice(), self.clock()
        if not chosen["on_"] or self.cannot() or not in_hours(datetime.fromtimestamp(now).hour, chosen["start"], chosen["until"]):
            return False
        return not self.store.execute("SELECT 1 FROM night_runs WHERE night=? AND by_ != 'you'", (night_of(now),)).fetchone() \
            and not self.not_now("clock")

    def good_night(self) -> bool:
        """The owner goes to sleep: begin now. False when there is nothing to do."""
        chosen = self.choice()
        if not chosen["on_"] or self.cannot() or self.watcher.halted() or self.pc():
            return False
        if not self.run():
            self.begin("good night", next_end(datetime.fromtimestamp(self.clock()), chosen["until"]))
        return True

    async def step(self) -> bool:
        """One part, when it is time. True while a night goes on. The network waits without any lock."""
        with self.lock:
            run = self.run()
            if not run and self.due():
                run = self.begin("clock", next_end(datetime.fromtimestamp(self.clock()), self.choice()["until"]))
        if not run:
            return False
        if self.clock() > run["ends"]:
            self.end("done", "The night was over.")
            return False
        self.waits = self.not_now(run["by_"]) or ("the service, after too many requests" if self.clock() < self.rest_until else "")
        if self.waits:
            return True
        problem = self.cannot()
        chosen = self.choice()
        if problem or run["parts"] >= chosen["parts"]:
            self.end("failed" if problem else "done", problem or f"The {chosen['parts']} parts for one night are read.")
            return False
        trouble = await asyncio.to_thread(self.trouble)
        part = self.next_part(await asyncio.to_thread(self.parts), trouble)
        if not part:
            self.end("done", "All of Jarvis is read. New and changed code comes next.")
            return False
        await self.look_at(part, trouble.get(part["path"], []))
        return self.run() is not None

    async def look_at(self, part: dict, trouble: list[str]):
        self.reading = part["path"]
        shown = night_text.numbered(part, trouble)
        answer = await self.request(night_text.FIND, shown)
        if answer is None:
            return
        found, good = night_text.findings(answer), 0
        whole = await asyncio.to_thread(self.source().text, part["path"])
        for find in found:
            _, problem = night_text.changed(part["path"], whole, find["before"], find["after"])
            verdict = None if problem else await self.request(night_text.DOUBT, f"{shown}\n\n{night_text.as_claim(find)}")
            if not problem and verdict is None:
                return  # stopped in the middle: the part is read again another time
            if not problem and night_text.is_real(verdict):
                good += await asyncio.to_thread(self.keep, find | {"path": part["path"], "line": night_text.line_of(whole, find["before"])})
            else:
                self.count(thrown=1)
        self.store.execute("INSERT OR REPLACE INTO night_read VALUES (?, ?, ?)", (part["digest"], part["path"], self.clock()))
        self.count(parts=1, found=good)
        self.trail.appendleft({"path": part["path"], "line": part["first"], "lines": len(part["lines"]), "found": good})
        self.reading = ""

    async def request(self, system: str, words: str) -> str | None:
        """One question to the AI, inside the limits of the night. None when none may be asked, or none came back."""
        run, ai, chosen = self.run(), self.ai(), self.choice()
        if not run or not ai or self.watcher.halted():
            return None
        price = self.price(ai)
        if price is not None and (run["dollars"] or 0) + (
                len(system + words) / CHARS_PER_TOKEN * price[0] + ANSWER_TOKENS * price[1]) / 1e6 > chosen["cents"] / 100:
            self.end("done", f"The most for one night (${chosen['cents'] / 100:.2f}) is reached.")
            return None
        try:
            reply = await self.ask([{"role": "user", "content": words}], system=system, model=ai["model"], provider=ai["provider"],
                                   max_tokens=ANSWER_TOKENS, timeout=180, retries=0, api_key=env_var("ANTHROPIC_API_KEY"),
                                   log_usage=partial(usage.log_usage, self.ctx.main_db, "growth_night"))
        except llm.LLMUnavailable as error:
            self.rests += 1
            self.rest_until = self.clock() + REST_SECS.get(error.kind, REST_SECS["offline"])
            if self.rests >= MOST_RESTS:
                self.end("stopped", "The service gave no answer again and again. Free services have a limit a day."
                         if error.kind == "limit" else "No connection to the service.")
            return None
        except llm.LLMError as error:
            self.end("failed", refused(str(error), ai))
            self.ctx.log.warning("Growth's night shift ended: %s", providers.redact(str(error), "")[:200])
            return None
        self.rests = 0
        counts = reply.usage
        self.count(requests=1, tokens_in=counts.input_tokens + counts.cache_read_input_tokens + counts.cache_creation_input_tokens,
                   tokens_out=counts.output_tokens, dollars=reply.dollars)
        return reply.text

    def count(self, **more):
        """Adds to what this night did so far. dollars stays empty while no price is known."""
        with self.lock:
            run = self.run()
            for name, amount in more.items():
                if run and amount is not None:
                    self.store.execute(f"UPDATE night_runs SET {name}=COALESCE({name}, 0) + ? WHERE id=?", (amount, run["id"]))

    def price(self, ai: dict) -> tuple[float, float] | None:
        """Dollars per million tokens in and out, or None when nobody said."""
        if ai["provider"] is None:
            prices = next((price for family, price in usage.PRICES.items() if ai["model"].startswith(family)), usage.UNKNOWN_MODEL_PRICE)
            return prices[0], prices[1]
        return None if ai["provider"]["price_in"] is None else (ai["provider"]["price_in"], ai["provider"]["price_out"])

    def keep(self, find: dict) -> int:
        """Saves a finding once (also one the owner said no to is never shown again) and commits its fix."""
        run = self.run()
        key = short(find["path"] + "\n" + find["before"])
        with self.lock:
            if not run or self.store.execute("SELECT 1 FROM night_finds WHERE key=?", (key,)).fetchone():
                return 0
            self.store.execute("INSERT INTO night_finds (key, run, at, path, line, kind, title, why, before, after) VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (key, run["id"], self.clock(), *(find[name] for name in ("path", "line", "kind", "title", "why", "before", "after"))))
        source = self.source()
        if self.choice()["fix"] and source and source.root and (commit := commit_fix(source.root, find)):
            self.store.execute("UPDATE night_finds SET commit_=? WHERE key=?", (commit, key))
            self.count(fixed=1)
        return 1

    def settle(self):
        """A finding whose old lines are gone from the source is done, whoever did it."""
        source = self.source()
        files = source.files() if source else {}
        for find in rows(self.store, "SELECT id, path, before FROM night_finds WHERE state='open'"):
            if files and (find["path"] not in files or night_text.line_of(source.text(find["path"]), find["before"]) is None):
                self.store.execute("UPDATE night_finds SET state='done', decided=? WHERE id=?", (self.clock(), find["id"]))

    # The page

    def page(self, action: str, value=None) -> dict:
        """One action of the room. Raises ValueError with words for the owner."""
        value = value if isinstance(value, dict) else {}
        extra = {}
        if action == "night_connect":
            extra["connected"] = self.connect(value)
        if action == "night_models":
            extra["models"] = self.models()
        if action == "night_model":
            self.use_model(str(value.get("model") or ""))
        if action == "night_set":
            self.set(value)
        if action == "night_start":
            if problem := self.cannot():
                raise ValueError(problem)
            if not self.run():
                self.begin("you", self.clock() + 6 * 3600)
        if action == "night_stop":
            self.end("stopped", "You stopped it.")
        if action == "night_decide":
            if value.get("state") not in ("open", "done", "no"):
                raise ValueError("Choose what to do with it.")
            self.store.execute("UPDATE night_finds SET state=?, decided=? WHERE id=?", (value["state"], self.clock(), value.get("id")))
        if action == "night_copy":
            wanted = rows(self.store, "SELECT * FROM night_finds WHERE state='open' ORDER BY id DESC")
            extra["text"] = night_text.for_claude([one for one in wanted if value.get("id") in (None, one["id"])])
        return self.view() | extra

    def connect(self, value: dict) -> dict:
        """The key goes to the service for its list of models and into the keyring. Never back to the page."""
        service, key = str(value.get("service") or ""), str(value.get("key") or "").strip()
        if service == "Claude":
            if key:
                if problem := llm.key_problem(key):
                    raise ValueError(problem)
                Secrets("app").set("ANTHROPIC_API_KEY", key)
            if not env_var("ANTHROPIC_API_KEY"):
                raise ValueError("Paste the key first.")
            chosen = (providers.CLAUDE, CLAUDE_MODELS[0])
        else:
            saved = providers.connect(Settings(self.ctx.main_db), service, key)
            chosen = (saved["id"], saved["model"])
        self.store.execute("UPDATE night SET service=?, model=?", chosen)
        return {"service": service, "model": chosen[1]}

    def models(self) -> list[str]:
        """Every model of the chosen service, by its own list."""
        ai = self.ai()
        if not ai:
            raise ValueError("Connect an AI first.")
        if not ai["provider"]:
            return list(CLAUDE_MODELS)
        return providers.list_models(ai["provider"]["base_url"], providers.api_key(ai["provider"]))

    def use_model(self, model: str):
        ai = self.ai()
        if not ai or not model:
            raise ValueError("Choose a model.")
        if not ai["provider"]:
            if model not in CLAUDE_MODELS:
                raise ValueError("Choose a model from the list.")
            self.store.execute("UPDATE night SET model=?", (model,))
            return
        saved = providers.use_model(Settings(self.ctx.main_db), providers.account_of(ai["provider"]), model)
        self.store.execute("UPDATE night SET service=?, model=?", (saved["id"], model))

    def set(self, value: dict):
        for name, number in value.items():
            low, high = CHOICES.get(name, (1, 0))
            if type(number) not in (int, bool) or not low <= number <= high:
                raise ValueError("That can't be set.")
        if value.get("on_") and (problem := self.cannot()):
            raise ValueError(problem)
        for name, number in value.items():
            self.store.execute(f"UPDATE night SET {name}=?", (int(number),))
        if value.get("on_") is not None and not value["on_"]:
            self.end("stopped", "You switched it off.")

    def services(self) -> list[dict]:
        """The tiles: every service, whether it is connected, and where a key is made. Never a key."""
        saved = {account["base_url"]: account for account in providers.accounts(self.settings())}
        return [{"name": "Claude", "page": "https://platform.claude.com/settings/keys", "connected": bool(env_var("ANTHROPIC_API_KEY")), "local": False}] + [
            {"name": name, "page": providers.KEY_PAGES.get(name, ""), "connected": address in saved,
             "local": address.startswith("http://")} for name, address in providers.PRESETS.items()]

    def view(self) -> dict:
        self.settle()
        chosen, run, ai = self.choice(), self.run(), self.ai()
        nights = rows(self.store, "SELECT * FROM night_runs WHERE state != 'working' ORDER BY id DESC LIMIT ?", SHOWN_NIGHTS)
        parts = self.parts()
        read = {row[0] for row in self.store.execute("SELECT digest FROM night_read")}
        counted = {(path.split("/")[0], state): number for path, state, number in self.store.execute(
            "SELECT path, state, COUNT(*) FROM night_finds GROUP BY substr(path, 1, instr(path, '/')), state")}
        areas = [{"name": title, "read": sum(part["digest"] in read for part in parts if part["path"].startswith(area + "/")),
                  "all": sum(part["path"].startswith(area + "/") for part in parts),
                  "open": counted.get((area, "open"), 0), "done": counted.get((area, "done"), 0)} for area, title in AREAS.items()]
        source = self.source()
        return {"night": {
            "on": bool(chosen["on_"]), "start": chosen["start"], "until": chosen["until"], "parts": chosen["parts"],
            "dollars": chosen["cents"] / 100, "fix": bool(chosen["fix"]), "checkout": bool(source and source.root), "branch": BRANCH,
            "ai": ai and {"name": ai["name"], "model": ai["model"], "local": bool(ai["provider"] and ai["provider"]["base_url"].startswith("http://")),
                          "priced": self.price(ai) is not None},
            "cannot": self.cannot(), "services": self.services(),
            "now": run and {"reading": self.reading, "waits": self.waits, "trail": list(self.trail), "parts": run["parts"], "found": run["found"],
                            "requests": run["requests"], "dollars": run["dollars"], "started": run["started"], "by": run["by_"]},
            "read": sum(area["read"] for area in areas), "all": len(parts), "areas": [area for area in areas if area["all"]],
            "nights": nights, "words": self.words(nights),
            "finds": rows(self.store, "SELECT * FROM night_finds WHERE state='open' ORDER BY kind != 'bug', id DESC LIMIT ?", SHOWN_FINDS),
            "changed": rows(self.store, "SELECT * FROM night_finds WHERE state='done' ORDER BY decided DESC LIMIT 20"),
            "counts": {state: number for state, number in self.store.execute("SELECT state, COUNT(*) FROM night_finds GROUP BY state")}}}

    def view_last(self, since: float) -> str:
        """The words for the last night, when it ended after `since`; else ""."""
        nights = rows(self.store, "SELECT * FROM night_runs WHERE state != 'working' AND ended > ? ORDER BY id DESC LIMIT 1", since)
        return self.words(nights) if nights else ""

    def words(self, nights: list[dict] | None = None) -> str:
        """The last night in one or two sentences, for the page, the voice and the phone."""
        nights = nights if nights is not None else rows(self.store, "SELECT * FROM night_runs WHERE state != 'working' ORDER BY id DESC LIMIT 1")
        if not nights:
            return ""
        last = nights[0]
        looked = f"I read {last['parts']} part{'s' * (last['parts'] != 1)} of my own code"
        found = f"found {last['found']} thing{'s' * (last['found'] != 1)} to fix" if last["found"] else "found nothing wrong"
        fixed = f" {last['fixed']} fix{'es are' if last['fixed'] != 1 else ' is'} ready on the branch {BRANCH}." if last["fixed"] else ""
        return f"{looked} and {found}.{fixed}" if last["parts"] else f"I didn't get to read anything. {last['why']}"


def night_of(now: float) -> str:
    """The evening a moment belongs to: 3 in the morning is still last night."""
    return (datetime.fromtimestamp(now) - timedelta(hours=12)).date().isoformat()


def refused(words: str, ai: dict) -> str:
    """A refusal of the service in plain words, with what to do."""
    low = words.lower()
    if "401" in low or "403" in low or "api key" in low or "authentication" in low:
        return f"{ai['name']} rejected the key. Paste it again."
    if "404" in low or "not found" in low or "does not exist" in low:
        return f"{ai['name']} doesn't have the model {ai['model']} any more. Choose another one."
    if "credit" in low or "billing" in low or "quota" in low or "402" in low:
        return f"{ai['name']} has no credit left."
    return f"{ai['name']} refused the request. Choose another model."

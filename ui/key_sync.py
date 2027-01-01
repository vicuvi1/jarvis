"""The same API keys on all of the user's PCs, through the folder they share (ui/sync.py).

Each PC keeps one file there, "Jarvis keys of <name>.json". A cloud drive is no place for keys in plain text,
so the file is locked with a password the user types once on each PC; the password is in the PC's own keyring
and never in the folder. Once a minute Jarvis looks: the newest change of a key counts on every PC, also that
it was removed. The phone needs none of this, because it only talks to the PC.

Two PCs with one key also share its free amount, so the files carry how much each one's voice has spoken.
"""
import base64
import contextlib
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from loguru import logger

from core import providers
from core.secrets import Secrets
from core.settings import CLAUDE_KEY, SAVED_KEYS, VOICE_KEYS, env_var
from ui.sync import this_pc
from voice import cartesia, letters, room
from voice.speech_plan import order_of

KIND = "jarvis-keys"
NAME = re.compile(r"Jarvis keys of (.+)\.json")
PASSWORD = "sync_password"  # in the keyring; there is one exactly while this is switched on
KNOWN = "key_sync_known"  # setting: what this PC last saw of each key: {name: {"mark", "changed", "gone"}}
EVERY_SECS = 60
COUNTS_EVERY_SECS = 300  # a file that changed only in the amounts spoken isn't uploaded every minute
SHORTEST = 8
VOICE_CHOICE = ("region", "voice", "voice_ro")  # of the voice room's knobs: what a key needs to speak at all
LARGEST_FILE_BYTES = 1_000_000
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # without the letters that look alike
# The plugins' keys that belong to the user's accounts
PLUGIN_KEYS = (("calls", "telnyx_api_key"), ("google", "client_id"), ("google", "client_secret"), ("lights", "token"),
               ("money", "link"), ("notion", "token"), ("phone", "topic"), ("protocols", "n8n_key"), ("todo", "token"),
               ("updates", "github_token"), ("web", "tavily_key"))
# These stay on their PC: a Telegram bot answers only one PC at a time, and a PIN is no key
STAYS = {("telegram", "bot_token"), ("telegram", "approval_pin"), ("calls", "inbound_pin")}


def new_password() -> str:
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(4))


class KeySync:
    def __init__(self, app, folder):
        """folder(): the shared folder, or None."""
        self.app, self.folder = app, folder
        self.lock = threading.Lock()
        self.locks: dict[bytes, Fernet] = {}  # by salt: making one takes a tenth of a second on purpose
        self.written: dict = {}
        self.written_at = 0.0
        self.looked_at = 0.0
        self.error = ""

    # For Settings

    def state(self) -> dict:
        """{on, others: [{pc, when, opens}], count, last, error, suggested (a password)}; never a key."""
        on = bool(self.password())
        others = [{"pc": pc, "when": when, "opens": data is not None} for pc, when, data in self.files()] if self.folder() else []
        return {"on": on, "others": others, "last": self.looked_at, "error": self.error, "suggested": "" if on else new_password(),
                "count": sum(not one["gone"] for one in self.app.settings.get(KNOWN, {}).values()) if on else 0}

    def switch_on(self, password: str) -> str:
        """Why it stays off, or ""."""
        password = str(password or "").strip()
        if not self.folder():
            return "Choose the shared folder first."
        if len(password) < SHORTEST:
            return f"Use at least {SHORTEST} characters."
        with self.lock:
            self.locks.clear()
            files = self.files(password)
            if files and not any(data for *_, data in files):
                return f"This isn't the password from {files[0][0]}. Type the one you chose there."
            Secrets("app").set(PASSWORD, password)
            self.app.settings.set(KNOWN, {})
        return self.look(now_please=True)

    def switch_off(self) -> str:
        """The keys stay on this PC; its file goes, and the other PCs keep theirs."""
        with self.lock:
            Secrets("app").delete(PASSWORD)
            self.app.settings.set(KNOWN, {})
            self.locks.clear()
            self.written, self.error = {}, ""
            try:
                if self.folder():
                    self.own_file().unlink(missing_ok=True)
            except OSError:
                return f"Windows couldn't delete {self.own_file().name}."
        return ""

    # The folder

    def password(self) -> str:
        return Secrets("app").get(PASSWORD) or ""

    def own_file(self) -> Path:
        return self.folder() / f"Jarvis keys of {this_pc()}.json"

    def fernet(self, salt: bytes, password: str) -> Fernet:
        if salt not in self.locks:
            key = hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26, dklen=32)
            self.locks[salt] = Fernet(base64.urlsafe_b64encode(key))
        return self.locks[salt]

    def read(self, path: Path, password: str) -> dict | None:
        """What a PC wrote; None when this password doesn't open it or it isn't such a file."""
        try:
            if path.stat().st_size > LARGEST_FILE_BYTES:
                return None
            outside = json.loads(path.read_text(encoding="utf-8"))
            if outside["kind"] != KIND:
                return None
            return json.loads(self.fernet(base64.b64decode(outside["salt"]), password).decrypt(outside["locked"].encode()))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, InvalidToken):
            return None

    def files(self, password: str = "") -> list[tuple[str, float, dict | None]]:
        """The other PCs' files: (name, when it was written, what is in it)."""
        password = password or self.password()
        found = []
        try:
            for path in self.folder().glob("Jarvis keys of *.json"):
                name = NAME.fullmatch(path.name)
                if name and name[1] != this_pc():
                    found.append((name[1], path.stat().st_mtime, self.read(path, password) if password else None))
        except OSError:
            return []
        return sorted(found, key=lambda one: -one[1])

    def write(self, data: dict, password: str):
        only_counts = self.written.get("keys") == data["keys"]
        path = self.own_file()
        if path.exists() and (data == self.written or only_counts and time.time() - self.written_at < COUNTS_EVERY_SECS):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        salt = secrets.token_bytes(16) if not self.written else self.salt
        locked = self.fernet(salt, password).encrypt(json.dumps(data).encode()).decode()
        partial = path.with_suffix(".part")
        partial.write_text(json.dumps({"kind": KIND, "salt": base64.b64encode(salt).decode(), "locked": locked}), encoding="utf-8")
        partial.replace(path)
        self.salt, self.written, self.written_at = salt, data, time.time()

    # The keys

    def here(self) -> dict[str, object]:
        """Every key this PC has, by name. An account of a service comes with its models."""
        found: dict = {f"app.{name}": env_var(name) for name in SAVED_KEYS}
        found |= {f"plugin.{plugin}.{key}": Secrets(plugin).get(key) for plugin, key in PLUGIN_KEYS}
        for account in providers.accounts(self.app.settings.all()):
            if account["has_key"] and not providers.on_this_pc(account["base_url"]):
                found[f"account.{account['id']}"] = {
                    "key": providers.api_key(account), "models": sorted(account["models"], key=lambda model: model["id"])}
        return {name: value for name, value in found.items() if value}

    def removed(self, name: str) -> bool:
        """A key that isn't here any more: the user took it away. A list of services that came from an older settings
        file has lost the service only, and its key is still in the keyring."""
        kind, _, rest = name.partition(".")
        if kind != "account":
            return True
        listed = any(account["id"] == rest for account in providers.accounts(self.app.settings.all()))
        return not listed and not Secrets("app").get(providers.secret_name(rest))

    def voices(self) -> dict:
        """Which voice speaks with each key: another PC that gets the key starts with the same one."""
        settings = self.app.settings.all()
        return {place: {knob: room.knobs(settings, place)[knob] for knob in VOICE_CHOICE if knob in room.KNOBS[place]}
                for place in VOICE_KEYS if place in room.KNOBS}

    def mark(self, value, password: str) -> str:
        """Tells whether a key changed, without keeping the key."""
        return hmac.new(password.encode(), json.dumps(value, sort_keys=True).encode(), "sha256").hexdigest() if value else ""

    def look(self, now_please: bool = False) -> str:
        """Take what is newer on another PC, then write this PC's file. Without now_please, a key that starts
        the voice again waits until nobody talks. Returns what went wrong, or ""."""
        with self.lock:
            password = self.password()
            if not password or not self.folder():
                return ""
            try:
                taken = self.exchange(password, now_please)
                self.error = ""
            except OSError:
                self.error = f"Windows couldn't use the folder {self.folder()}."
                return self.error
            self.looked_at = time.time()
        if taken:
            self.use(taken)
        return ""

    def exchange(self, password: str, now_please: bool) -> set[str]:
        others = [(pc, data) for pc, _, data in self.files(password) if data]
        newest = {}
        for _, data in others:
            for name, one in data["keys"].items():
                if one["changed"] > newest.get(name, {"changed": -1})["changed"] and self.fits(name, one):
                    newest[name] = one | {"voices": data.get("voices")}
        here, known = self.here(), self.app.settings.get(KNOWN, {})
        latest = max([time.time(), *(one["changed"] + 1 for one in newest.values())])  # a PC's clock can be behind
        mine = {}
        for name in {*here, *known}:
            before = known.get(name)
            same = before and before["mark"] == self.mark(here.get(name), password)
            if same or before and name not in here and not self.removed(name):
                mine[name] = {"changed": before["changed"], "gone": before["gone"]}
            elif before:
                mine[name] = {"changed": latest, "gone": name not in here}
            else:  # seen for the first time: what the other PCs already share goes first
                shared = name in newest and not newest[name]["gone"]
                mine[name] = {"changed": 0 if shared else latest, "gone": False}
        newer = {name for name, one in newest.items() if one["changed"] > mine.get(name, {"changed": -1})["changed"]}
        taken = set()
        if now_please or not self.app.engine or self.app.engine.status == "idle":
            for name in newer:
                one = newest[name]
                if one["gone"] and name not in here:  # removed on both
                    mine[name] = {"changed": one["changed"], "gone": True}
                elif self.take(name, one):
                    mine[name] = {"changed": one["changed"], "gone": one["gone"]}
                    taken.add(name)
        here = self.here()
        self.app.settings.set(KNOWN, {name: one | {"mark": self.mark(here.get(name), password)} for name, one in mine.items()})
        letters.set_elsewhere([data["spoken"]["letters"] for _, data in others])
        cartesia.set_elsewhere([data["spoken"]["cartesia"] for _, data in others])
        keys = {name: one if one["gone"] else one | {"value": here[name]}
                for name, one in sorted(mine.items()) if one["gone"] or name in here}
        self.write({"keys": keys, "voices": self.voices(), "spoken": {"letters": letters.spoken(), "cartesia": cartesia.spoken()}}, password)
        return taken

    def fits(self, name: str, one: dict) -> bool:
        """Whether this version of Jarvis knows such a key, and what came looks like one."""
        kind, _, rest = name.partition(".")
        if kind == "account":
            value = one.get("value")
            return one["gone"] or (isinstance(value, dict) and bool(value.get("models")) and all(
                isinstance(model.get(part), str) for model in value["models"] for part in ("id", "name", "model"))
                and isinstance(value.get("key"), str) and value["key"] not in ("", "no-key")
                and all(providers.good_address(model.get("base_url") or "") for model in value["models"]))
        known = rest in SAVED_KEYS if kind == "app" else tuple(rest.split(".")) in PLUGIN_KEYS and rest.split(".")[0] in self.app.manager.plugins
        return known and (one["gone"] or isinstance(one.get("value"), str))

    def take(self, name: str, one: dict) -> bool:
        """Save a key that came, or remove one. False: try again with the next look."""
        kind, _, rest = name.partition(".")
        value = None if one["gone"] else one["value"]
        if kind == "app" and value:
            Secrets("app").set(rest, value)
            self.take_voice(rest, one.get("voices"))
        elif kind == "app":
            Secrets("app").delete(rest)
        elif kind == "plugin":
            problem = self.app.set_plugin_setting(*rest.split("."), value or "")["error"]
            if problem:
                logger.warning(f"The key {name} from another PC wasn't saved: {problem}")
                return False
        elif value:
            providers.take_over(self.app.settings, rest, value["key"], value["models"])
        else:
            try:
                providers.disconnect(self.app.settings, rest)
            except providers.InUse:
                logger.info(f"{name} was removed on another PC; it stays here because this PC uses it")
        return True

    def take_voice(self, key_name: str, voices):
        """The region belongs to the key. The voice only comes along when none is picked here."""
        place = next((place for place, name in VOICE_KEYS.items() if name == key_name), "")
        sent = room.clean({place: voices.get(place)} if isinstance(voices, dict) else {}).get(place, {})
        now = self.app.settings.all()
        here = room.knobs(now, place) if sent else {}
        change = {knob: value for knob, value in sent.items() if knob in VOICE_CHOICE and (knob == "region" or not here["voice"])}
        if change:
            self.app.settings.set("voice_room", room.merged(now["voice_room"], {place: change}))

    def leave_folder(self):
        """Another shared folder is chosen: this PC's file doesn't stay behind in the old one."""
        with self.lock:
            self.written = {}
            if self.password() and self.folder():
                with contextlib.suppress(OSError):
                    self.own_file().unlink(missing_ok=True)

    def use(self, taken: set[str]):
        """What needs a new start of the voice gets it; everything else reads its key when it needs it."""
        app, settings = self.app, self.app.settings.all()
        brain = providers.chosen(settings)
        voices = {f"app.{VOICE_KEYS[place]}" for place in order_of(settings) if place in VOICE_KEYS}
        if f"app.{CLAUDE_KEY}" in taken:
            app.api_key = env_var(CLAUDE_KEY)
        if taken & ({f"app.{CLAUDE_KEY}"} | voices) or brain and f"account.{providers.account_of(brain)}" in taken:
            app.restart_engine()
        logger.info(f"{len(taken)} API keys came from another PC")
        app.send({"type": "keys_synced", "count": len(taken)})

    def start(self):
        threading.Thread(target=self.keep_looking, daemon=True, name="key-sync").start()

    def keep_looking(self):
        while True:
            time.sleep(EVERY_SECS)
            try:
                self.look()
            except Exception:  # noqa: BLE001 - the next look comes in a minute
                logger.exception("Comparing the API keys with the other PCs failed")

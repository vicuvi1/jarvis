"""Windows speaker volume (pycaw), opening Start menu apps, screenshots and locking the PC."""
import asyncio
import ctypes
import difflib
import json
import os
import re
import subprocess
import time
import webbrowser
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from PIL import ImageGrab
from pycaw.pycaw import AudioUtilities

from core.failures import explain, failure
from core.numbers import NUMBER_WORDS, spoken_number
from core.plugin import (
    LET_CLAUDE,
    UNDO_WITHIN_SECS,
    BasePlugin,
    Intent,
    IntentMatch,
    Tool,
    ToolResult,
)
from core.resources import hold

LIST_APPS = ["powershell.exe", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"]
SKIP_WORDS = ("uninstall", "readme", "documentation", "website")
SITES = {
    "YouTube": "https://www.youtube.com", "Gmail": "https://mail.google.com",
    "Google": "https://www.google.com", "Google Maps": "https://maps.google.com",
    "Maps": "https://maps.google.com", "Google Calendar": "https://calendar.google.com",
    "Google Drive": "https://drive.google.com", "GitHub": "https://github.com",
    "Netflix": "https://www.netflix.com", "Wikipedia": "https://www.wikipedia.org",
    "Reddit": "https://www.reddit.com", "Facebook": "https://www.facebook.com",
    "Instagram": "https://www.instagram.com", "LinkedIn": "https://www.linkedin.com",
    "Twitter": "https://x.com", "X": "https://x.com", "Amazon": "https://www.amazon.com",
    "WhatsApp": "https://web.whatsapp.com", "Claude": "https://claude.ai",
}
WM_CLOSE = 0x0010
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x80
CLOSE_WAIT_SECS = 2.0
# "Oh my god. Okay, close yourself.": an earlier sentence and small words may come first.
BEFORE_QUIT = r"(?:.*[.,!?] +)?(?:(?:okay|ok|just|now|please|can you|could you|uh|um) )*"
# "Open the browser and put some music on" is two things: Claude does both.
AND_MORE = r".* and (?:play|put|start|set|turn|close|search|look|find|tell|show|make|write|send|go)\b"
EVERYTHING = re.compile(r"everything|all(?: of)?(?: the| my| them| these| those)?(?: open)?"
                        r"(?: apps| windows| programs)?")
LIST_INTRO = re.compile(r"^(?:the |these |those )?(?:following )?(?:apps|programs|windows)\b[:,]?\s*")
PROGRAM_NAMES = {"vscode": "code", "vs code": "code", "visual studio code": "code",
                 "word": "winword", "powerpoint": "powerpnt", "edge": "msedge",
                 "terminal": "windowsterminal", "calculator": "calculatorapp"}
BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc")
# "report.pdf": a document, not an app.
KIND_LAST = re.compile(r"(?<=\w) (?:file|document|window)$")  # "the PDF file"
DOCUMENT = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|csv|txt|md|html?|png|jpe?g|svg)$", re.IGNORECASE)
# The same said out loud: "report pdf", "report dot pdf file", also heard as one word.
SAID_ENDING = re.compile(r"(?: dot)?[ .]?(?:pdf|docx?|xlsx?|pptx?|csv|txt)(?: file| document)?$", re.IGNORECASE)
CTRL, KEY_W, KEY_UP = 0x11, 0x57, 2
HELD_KEYS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt and both Windows keys
NEVER_CLOSED = ("explorer", "textinputhost", "shellexperiencehost", "searchhost",
                "startmenuexperiencehost")
BLOCKED_APPS = {"powershell", "windows powershell", "command prompt", "cmd",
                "windows terminal", "terminal", "git bash", "wsl",
                "registry editor", "regedit", "task scheduler"}
MAX_URL_QUERY_CHARS = 180
# What people call an app -> the words in its Start menu name.
SHORT_NAMES = {"vs code": "visual studio code", "vscode": "visual studio code",
               "explorer": "file explorer", "ppt": "powerpoint"}
WINDOW_WITHIN_SECS = 6.0
IN_FRONT, BEHIND, NOT_SEEN = "front", "behind", "not seen"
WEB_ADDRESS = re.compile(r"(?:https://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?")
SCREENSHOT_DIR = Path.home() / "Pictures" / "Screenshots"


def speakers():
    return AudioUtilities.GetSpeakers().EndpointVolume


def device_id(device) -> str:
    return str(getattr(device, "id", "") or getattr(device, "FriendlyName", "") or "speakers")


def speaker_id() -> str:
    """The Windows output device the volume belongs to, so a yes given for one device never
    changes another (headphones plugged in while Jarvis waited)."""
    return device_id(AudioUtilities.GetSpeakers())


def speaker_name() -> str:
    return str(getattr(AudioUtilities.GetSpeakers(), "FriendlyName", "") or "the speakers")


def get_volume() -> int:
    return round(speakers().GetMasterVolumeLevelScalar() * 100)


def is_muted() -> bool:
    return bool(speakers().GetMute())


def unmute_words() -> str:
    """ " and turn the sound on" when setting the volume would also unmute the speakers."""
    try:
        return " and turn the sound on" if is_muted() else ""
    except Exception:  # noqa: BLE001 - the question is still asked, only without this part
        return ""


def set_volume(level: int) -> int:
    """For the window's slider and the morning alarm only (no undo): a spoken or Claude's
    change goes through SystemPlugin.change_speakers."""
    level = max(0, min(100, level))
    volume = speakers()
    volume.SetMute(0, None)
    volume.SetMasterVolumeLevelScalar(level / 100, None)
    return level


SAME_LEVEL = 0.005  # half a percent: Windows hands back 0.6000000238 for 60 %
EXACT = 0.0001  # closer than this, a level is not written again


@dataclass(frozen=True)
class AudioState:
    """One read of the speakers: which device, its exact level (0.0-1.0) and whether it's muted."""

    device: str
    scalar: float
    muted: bool

    @property
    def level(self) -> int:
        return round(self.scalar * 100)

    def same(self, other: "AudioState") -> bool:
        return (self.device == other.device and self.muted == other.muted
                and abs(self.scalar - other.scalar) < SAME_LEVEL)

    def words(self) -> str:
        return f"{self.level} percent" + (", muted" if self.muted else ", sound on")


def open_speakers() -> tuple[str, object]:
    """The output device and its volume control, looked up once, so the snapshot before a
    change, the change and the read-back all use the same endpoint."""
    device = AudioUtilities.GetSpeakers()
    return device_id(device), device.EndpointVolume


def read_state(device: str, endpoint) -> AudioState:
    return AudioState(device, float(endpoint.GetMasterVolumeLevelScalar()),
                      bool(endpoint.GetMute()))


def write_mute(endpoint, muted: bool):
    endpoint.SetMute(1 if muted else 0, None)


def write_level(endpoint, scalar: float):
    endpoint.SetMasterVolumeLevelScalar(scalar, None)


def writes_towards(now: AudioState, level: float | None, muted: bool) -> list:
    """The writes that take the speakers from now to (level, muted), skipping what is already
    so. Sound off goes first and sound on last, so the speakers never play at a level nobody
    asked for (muting before the level changes, the level before unmuting)."""
    level_write = ([] if level is None or abs(level - now.scalar) < EXACT
                   else [(write_level, level)])
    if muted == now.muted:
        return level_write
    return [(write_mute, True)] + level_write if muted else level_write + [(write_mute, False)]


SPEAKERS_GONE = "I can't reach the speakers right now."
SPEAKERS_CHANGED = ("The speakers changed since I asked, so I didn't change anything. "
                    "Ask me again.")
VOLUME_QUESTION = "Set the volume to {level} percent{unmute}?"
# "Turn it up a little": one step, like "turn it up".
A_BIT = r"(?: a (?:little )?bit| a little| slightly)?"
A_BIT_FIRST = r"(?:a (?:little )?bit |a little |slightly )?"
RESTORE_TOOL = "system__restore_speakers"
NOTHING_TO_RESTORE = ("There is no speaker change to put back (it was already put back, "
                      "replaced by a newer action or is older than five minutes).")


def take_screenshot() -> Path:
    """Save all screens as a PNG named after the current time; returns its path."""
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_DIR / f"Jarvis {datetime.now():%Y-%m-%d %H-%M-%S}.png"
    ImageGrab.grab(all_screens=True).save(path)
    return path


def lock_pc():
    if not ctypes.windll.user32.LockWorkStation():
        raise OSError("Windows refused to lock the PC")


def open_windows() -> list[tuple[int, str, str]]:
    """Every visible window with a title, as (handle, title, program name like "notepad").
    Jarvis's own windows are left out."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    found = []

    def look(handle, _):
        length = user32.GetWindowTextLengthW(handle)
        hidden = wintypes.DWORD()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(
            handle, DWMWA_CLOAKED, ctypes.byref(hidden), ctypes.sizeof(hidden))
        tool_window = user32.GetWindowLongW(handle, GWL_EXSTYLE) & WS_EX_TOOLWINDOW
        if not user32.IsWindowVisible(handle) or not length or hidden.value or tool_window:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, title, length + 1)
        process_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
        if process_id.value != os.getpid():
            found.append((handle, title.value, program_name(kernel32, process_id.value)))
        return True

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(look)
    user32.EnumWindows(callback, 0)
    return found


def program_name(kernel32, process_id: int) -> str:
    """ "notepad" for C:\\Windows\\notepad.exe; "" when Windows won't say."""
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not process:
        return ""
    path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    found = kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
    kernel32.CloseHandle(process)
    return Path(path.value).stem.lower() if found else ""


def ask_to_close(handle: int):
    """The same as clicking the window's X: the app may still ask to save first."""
    ctypes.windll.user32.PostMessageW(handle, WM_CLOSE, 0, 0)


def plain_app_name(app: str) -> str:
    return app.strip().lower().rstrip(".").removesuffix(" app").removeprefix("the ")


def program_called(wanted: str, windows: list[tuple[int, str, str]]) -> str | None:
    """The program behind a name: "code" for "vs code", also for a slightly misheard one."""
    known = {**{program: program for _, _, program in windows}, **PROGRAM_NAMES}
    near = difflib.get_close_matches(wanted.replace(" ", ""), known, n=1, cutoff=0.8)
    return known.get(wanted) or (known[near[0]] if near else None)


def windows_of(app: str, windows: list[tuple[int, str, str]]) -> list[int]:
    """Handles of the windows that belong to the app the user named: the program is called
    that ("notepad", or "code" for "VS Code"), or the name is a whole word in the window's
    title. A slightly misheard name ("VSCod") still finds its program. "everything" means
    every app window, but never the desktop and taskbar (explorer). A document ("report.pdf")
    is also found when the window shows its name without the ending."""
    wanted = plain_app_name(app)
    if not wanted:
        return []
    if EVERYTHING.fullmatch(wanted):
        return [handle for handle, _, program in windows if program not in NEVER_CLOSED]
    program_wanted = None if DOCUMENT.search(wanted) else program_called(wanted, windows)
    word = re.compile(rf"(?<!\w){re.escape(wanted)}(?!\w)")
    found = [handle for handle, title, program in windows
             if program == program_wanted or word.search(title.lower())]
    if found:
        return found
    if DOCUMENT.search(wanted) and (found := document_window(wanted, windows)):
        return found
    if found := spoken_document(wanted, windows):
        return found
    shorter = KIND_LAST.sub("", wanted)
    return windows_of(shorter, windows) if shorter != wanted else []


def document_window(name: str, windows: list[tuple[int, str, str]]) -> list[int]:
    """The topmost window that shows this document. Browsers and PDF readers show a document's
    title, not its file name: "report (2).pdf" is "Report - Microsoft Edge", or with more tabs
    "Report and 3 more pages - Microsoft Edge". The whole title has to fit, so "notes.txt"
    never finds "Notes about the exam - Word"."""
    title = re.sub(r" \(\d+\)$", "", DOCUMENT.sub("", name))
    shown = re.compile(rf"{re.escape(title)}(?: and \d+ more pages?)?(?: [-\u2013\u2014] .*)?")
    return [handle for handle, window, _ in windows if shown.fullmatch(window.lower())][:1]


def letters_only(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def spoken_document(name: str, windows: list[tuple[int, str, str]]) -> list[int]:
    """The topmost window whose document has the same letters, for a name that was said:
    "victor pdf" or "victorpdf" is "Victor.pdf - Adobe Acrobat". The whole name has to fit."""
    wanted = letters_only(SAID_ENDING.sub("", name))
    return [handle for handle, title, _ in windows
            if len(wanted) >= 3 and SAID_ENDING.search(name)
            and wanted == letters_only(DOCUMENT.sub("", re.split(r" [-\u2013\u2014] ", title)[0]))][:1]


def is_browser_tab(app: str, window: tuple[int, str, str], windows: list[tuple[int, str, str]]) -> bool:
    """True when the name is the page a browser shows ("YouTube", a PDF), not the browser itself."""
    _, title, program = window
    wanted = plain_app_name(app)
    if program not in BROWSERS or EVERYTHING.fullmatch(wanted):
        return False
    if not DOCUMENT.search(wanted) and program_called(wanted, windows) == program:
        return False
    browser = re.split(r" [-\u2013\u2014] ", title)[-1].replace("\u200b", "").lower()
    return wanted not in browser


def close_tab(handle: int, title: str) -> bool:
    """Ctrl+W in that browser window. Nothing is pressed unless the window is really in front,
    still shows that page, and the user holds no other key."""
    from plugins.windows.plugin import bring_to_front

    api = ctypes.windll.user32
    if not bring_to_front(handle) or (handle, title) not in [window[:2] for window in open_windows()]:
        return False
    if any(api.GetAsyncKeyState(key) & 0x8000 for key in HELD_KEYS):
        return False
    api.keybd_event(CTRL, 0, 0, 0)
    api.keybd_event(KEY_W, 0, 0, 0)
    api.keybd_event(KEY_W, 0, KEY_UP, 0)
    api.keybd_event(CTRL, 0, KEY_UP, 0)
    return True


def start_menu_apps() -> dict[str, tuple[str, str]]:
    """Every Start menu app (Store apps too): lowercase name -> (name, AppID)."""
    output = subprocess.run(
        LIST_APPS, capture_output=True, text=True, encoding="utf-8",
        creationflags=subprocess.CREATE_NO_WINDOW, check=True,
    ).stdout
    found = json.loads(output) if output.strip() else []
    if isinstance(found, dict):
        found = [found]
    return {app["Name"].lower(): (app["Name"], app["AppID"]) for app in found
            if not any(word in app["Name"].lower() for word in SKIP_WORDS)}


def spoken_name(name: str) -> str:
    """ "The Financial Helper." and "my financial helper" are the same name."""
    name = re.sub(r"^(?:the|my) ", "", name.strip().rstrip(".!?").lower())
    return name.removesuffix(" app")


def is_site(name: str) -> bool:
    return any(site.lower() == name.strip().lower() for site in SITES)


class LaunchFailed(Exception):
    """Windows refused to start the app (os.startfile raised)."""

    def __init__(self, app: str):
        super().__init__(app)
        self.app = app


def find_app(name: str, apps: dict) -> tuple[str, str] | None:
    """Exact name first, then names containing it as a whole word, then (from 4 letters on)
    anywhere in the name. The shortest name wins, so "chrome" finds "Google Chrome" before
    "Chrome Remote Desktop"."""
    wanted = name.strip().lower().removesuffix(" app")
    wanted = SHORT_NAMES.get(wanted, wanted)
    whole_word = re.compile(rf"\b{re.escape(wanted)}\b")
    for test in (lambda app: app == wanted, whole_word.search, lambda app: len(wanted) >= 4 and wanted in app):
        matches = sorted((app for app in apps if test(app)), key=len)
        if matches:
            return apps[matches[0]]
    return None


# "Open/close the report" (the tasks plugin's board) and "open/close the big screen" (the stage
# plugin) are not apps.
REPORT = (r"(?:(?:the |my |that |your )?(?:research |new )?(?:report|board)"
          r"|(?:the )?(?:big screen|full ?screen|hologram|hud))\b")


class SystemPlugin(BasePlugin):
    """Volume up/down/mute/set, "open <app>", screenshots and locking the PC (asks first)."""

    async def setup(self):
        self.showing: set[asyncio.Task] = set()
        self.ctx.store.execute(
            "CREATE TABLE IF NOT EXISTS names (name TEXT PRIMARY KEY, target TEXT)")
        self.stop_alarm_volume = self.ctx.bus.subscribe("alarm_volume", self.alarm_volume)
        self.snapshot: dict | None = None
        self.undo_number = 0
        self.stop_forgetting = self.ctx.bus.subscribe("undoable", self.forget_snapshot)
        self.apps = await asyncio.to_thread(start_menu_apps)

    async def teardown(self):
        self.stop_alarm_volume()
        self.stop_forgetting()
        for task in self.showing:
            task.cancel()

    async def alarm_volume(self, asked: dict):
        """The one volume change without a spoken yes: the morning alarm the user set rings
        louder while they sleep, and nobody is awake to answer. Only plugins/morning publishes
        bus topic "alarm_volume" ({"level": n or None}; "now" is filled in); a test checks that."""
        try:
            if asked.get("level") is not None:
                set_volume(int(asked["level"]))
            asked["now"] = get_volume()
        except Exception as error:  # noqa: BLE001 - the alarm still rings at the volume it has
            self.ctx.log.warning(f"Alarm volume: {error!r}")

    def intents(self) -> list[Intent]:
        return [
            Intent(
                patterns=[rf"(?:(?:turn (?:the )?(?:volume|music|sound)|volume) up|turn (?:it|that) up){A_BIT}",
                          rf"(?:make it )?{A_BIT_FIRST}louder",
                          rf"(?:turn up|raise|increase) (?:the )?(?:volume|music|sound){A_BIT}"],
                handler=self.apply_volume,
                risk="confirm",
                prepare=lambda match: self.plan_volume(match, +1),
                confirm_prompt=VOLUME_QUESTION,
                preview=self.volume_preview,
                quick=True,
                examples=["Volume up"],
            ),
            Intent(
                patterns=[rf"(?:(?:turn (?:the )?(?:volume|music|sound)|volume) down|turn (?:it|that) down){A_BIT}",
                          rf"(?:make it )?{A_BIT_FIRST}quieter",
                          rf"(?:turn down|lower|reduce|decrease) (?:the )?(?:volume|music|sound){A_BIT}"],
                handler=self.apply_volume,
                risk="confirm",
                prepare=lambda match: self.plan_volume(match, -1),
                confirm_prompt=VOLUME_QUESTION,
                preview=self.volume_preview,
                quick=True,
                examples=["Volume down"],
            ),
            Intent(
                patterns=[rf"(?:(?:set|turn|change|put) (?:the )?)?volume (?:(?:up |down )?to )?"
                          rf"(?P<level>\d{{1,3}}|{NUMBER_WORDS})(?: ?%| percent)?"],
                handler=self.apply_volume,
                risk="confirm",
                prepare=lambda match: self.plan_volume(match, 0),
                confirm_prompt=VOLUME_QUESTION,
                preview=self.volume_preview,
                quick=True,
                examples=["Set the volume to 40"],
            ),
            Intent(
                patterns=[r"mute(?: the)?(?: sound| volume| audio| speakers)?"],
                handler=self.apply_mute,
                risk="confirm",
                prepare=lambda match: self.plan_mute(match, True),
                confirm_prompt="Mute the speakers?",
                quick=True,
                examples=["Mute the sound"],
            ),
            Intent(
                patterns=[r"unmute(?: the)?(?: sound| volume| audio| speakers)?"],
                handler=self.apply_mute,
                risk="confirm",
                prepare=lambda match: self.plan_mute(match, False),
                confirm_prompt="Turn the sound back on?",
                quick=True,
                examples=["Unmute"],
            ),
            Intent(
                patterns=[r"(?:what(?:'s| is)|tell me) (?:the|my) (?:current )?volume(?: level)?(?: set to)?",
                          r"how loud is it"],
                handler=self.say_volume,
                examples=["What's the volume?"],
            ),
            Intent(
                patterns=[r"(?:take|make|grab) a screenshot", r"screenshot(?: please)?"],
                handler=self.screenshot,
                examples=["Take a screenshot"],
            ),
            Intent(
                patterns=[r"lock (?:the |my )?(?:computer|pc|screen|laptop)"],
                handler=self.lock,
                risk="confirm",
                confirm_prompt="Lock the computer?",
                examples=["Lock the computer", "Lock my PC"],
            ),
            Intent(
                patterns=[BEFORE_QUIT + r"(?:(?:close|quit|exit|kill) (?:yourself|jarvis)"
                          r"|(?:shut|turn) (?:yourself|jarvis) (?:down|off)"
                          r"|(?:shut down|turn off) (?:yourself|jarvis))(?: please| now)?"],
                handler=self.quit_jarvis,
                risk="confirm",
                confirm_prompt="Quit Jarvis? I won't hear you until you open me again.",
                examples=["Close yourself", "Quit Jarvis"],
            ),
            Intent(
                patterns=[r"(?:close|quit|exit) (?P<app>(?!this|that|it\b|the window)(?!" + REPORT + r").+)"],
                handler=self.close_intent, prepare=self.what_to_close,
                risk="confirm",
                confirm_prompt="Close {app}?",
                examples=["Close Notepad"],
            ),
            Intent(
                patterns=[r"(?:open|launch) (?P<app>(?!(?:it|this|that)\b)(?!" + REPORT + r")(?!" + AND_MORE + r").+)"],
                handler=self.open_intent,
                examples=["Open Spotify", "Launch Notepad"],
            ),
            Intent(
                patterns=[r"when i say (?P<name>.+?),? (?:i mean|open) (?P<target>.+)"],
                handler=self.teach_intent,
                examples=["When I say my money app, I mean Excel"],
            ),
        ]

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="get_volume",
                description="Read the speaker volume (0-100).",
                input_schema={"type": "object", "properties": {}},
                handler=self.get_volume_tool,
            ),
            Tool(
                name="set_volume",
                description="Set the speaker volume (0-100). Also unmutes.",
                input_schema={
                    "type": "object",
                    "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}},
                    "required": ["level"],
                },
                handler=self.set_volume_tool,
                risk="confirm",
                confirm_prompt=lambda args: VOLUME_QUESTION.format(
                    level=max(0, min(100, int(args.get("level", 0)))), unmute=unmute_words()),
                preview=self.volume_tool_preview,
                target=self.speaker_target,
            ),
            Tool(
                name="set_mute",
                description="Mute or unmute the speakers.",
                input_schema={
                    "type": "object",
                    "properties": {"muted": {"type": "boolean"}},
                    "required": ["muted"],
                },
                handler=self.set_mute_tool,
                risk="confirm",
                confirm_prompt=lambda args: ("Mute the speakers?" if args.get("muted")
                                             else "Turn the sound back on?"),
                target=self.speaker_target,
            ),
            Tool(
                name="restore_speakers",
                description="Put the speakers back (level and mute) to how they were before "
                            "Jarvis's last volume or mute change. Call it only when undo__last "
                            "says so, with the number it gives. The app asks the user for a "
                            "yes first.",
                input_schema={
                    "type": "object",
                    "properties": {"undo": {"type": "integer"}},
                    "required": ["undo"],
                },
                handler=self.restore_speakers_tool,
                risk="confirm",
                confirm_prompt=self.restore_question,
                preview=self.restore_preview,
                target=self.restore_target,
            ),
            Tool(
                name="open_app",
                description="Open an installed app by name, using its Start menu shortcut. "
                            "Well-known websites (YouTube, Gmail...) and names the user "
                            "taught Jarvis work too. The result says whether its window is "
                            "really in front; tell the user exactly that, no more.",
                input_schema={
                    "type": "object",
                    "properties": {"name": {"type": "string"}},
                    "required": ["name"],
                },
                handler=self.open_app_tool,
            ),
            Tool(
                name="remember_name",
                description="Remember the user's own name for an app or website (\"the "
                            "financial helper\" is Excel, or https://example.com), so it opens "
                            "by that name from now on. Use it when the user explains what they "
                            "meant by a name system__open_app didn't know. target: an installed "
                            "app's name or an https address the user gave.",
                input_schema={
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "target": {"type": "string"}},
                    "required": ["name", "target"],
                },
                handler=self.remember_name_tool,
                risk="confirm", check_first=lambda args: None if self.target_named(args["target"]) else
                    f"{args['target']!r} is no installed app or web address.",
                confirm_prompt="Remember that {name} means {target}?",
            ),
            Tool(
                name="close_app",
                description="Close open apps (all their windows), like clicking X. name: one "
                            "app, several separated by commas (\"Obsidian, Notion\") so the "
                            "user is asked only once, or \"everything\" for all open apps. "
                            "The result says which really closed; an app with unsaved work "
                            "stays open. Tell the user exactly that result. Use this, "
                            "never a keyboard shortcut or another tool, to close apps. Also for a "
                            "document or web page you opened: give its name; in a browser only "
                            "that tab closes. If it isn't found, look at windows__list and use "
                            "the name shown there.",
                input_schema={
                    "type": "object",
                    "properties": {"name": {"type": "string"}},
                    "required": ["name"],
                },
                handler=self.close_app_tool,
                risk="confirm", check_first=self.not_open,
                confirm_prompt="Close {name}?",
            ),
            Tool(
                name="open_website",
                description="Open a web page in the user's browser: any site that "
                            "system__open_app doesn't know, or a specific page such as a "
                            "search (https://www.youtube.com/results?search_query=lofi). "
                            "https only. Never put the user's private data in the address.",
                input_schema={
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
                handler=self.open_website_tool,
            ),
            Tool(
                name="screenshot",
                description="Save a screenshot of all screens to Pictures\\Screenshots. "
                            "Returns the file path. It does not let you see the image; "
                            "to see the screen use screen__look.",
                input_schema={"type": "object", "properties": {}},
                handler=self.screenshot_tool,
            ),
            Tool(
                name="lock_pc",
                description="Lock the Windows PC (shows the sign-in screen).",
                input_schema={"type": "object", "properties": {}},
                handler=self.lock_tool,
                risk="confirm",
                confirm_prompt="Lock the computer?",
            ),
        ]

    async def volume(self, level: int | None = None) -> int:
        """The speaker volume for the window's slider, after setting it if a level is given.
        Moving a slider is not an action to undo."""
        return get_volume() if level is None else set_volume(level)

    async def speakers_now(self) -> tuple[int | None, bool]:
        """(volume, muted) for the phone's Control page; (None, False) without speakers."""
        try:
            return get_volume(), is_muted()
        except Exception:  # noqa: BLE001 - no sound device
            return None, False

    async def change_speakers(self, level: int | None, muted: bool
                              ) -> tuple[AudioState, AudioState, str]:
        """Set the speakers (level None keeps it) and offer "undo that" for exactly what changed.
        Returns the state before, the state read back after and, when that isn't what was
        asked, why. The snapshot is taken right before the writes, from the same endpoint, at
        full precision. Nothing to change writes nothing and keeps the older undo."""
        device, endpoint = open_speakers()
        before = read_state(device, endpoint)
        scalar = before.scalar if level is None else max(0, min(100, level)) / 100
        wanted = AudioState(device, scalar, muted)
        failed = False
        try:
            for write, value in writes_towards(before, scalar, muted):
                write(endpoint, value)
        except Exception as error:  # noqa: BLE001 - read back below and say what is true
            self.ctx.log.warning(f"Speakers: a write failed: {error!r}")
            failed = True
        try:
            after = read_state(device, endpoint)
        except Exception:  # noqa: BLE001
            return before, before, ("I tried to change the speakers but can't read them now, "
                                    "so I'm not sure how they are.")
        if not after.same(before):
            await self.offer_undo(before, after)
        if failed or not after.same(wanted):
            return before, after, (f"I couldn't finish changing the speakers. They're now at "
                                   f"{after.words()}.")
        return before, after, ""

    async def offer_undo(self, before: AudioState, after: AudioState):
        """One snapshot, kept here and never in the arguments Claude sends: "undo that" names it
        by number only. A newer speaker change replaces it; any other undo step drops it."""
        self.undo_number += 1
        self.snapshot = {"number": self.undo_number, "before": before, "after": after,
                         "at": time.monotonic()}
        await self.ctx.bus.publish("undoable", {
            "what": f"the speakers are back at {before.words()}",
            "tool": RESTORE_TOOL, "args": {"undo": self.undo_number}})

    async def forget_snapshot(self, step: dict):
        if step.get("tool") != RESTORE_TOOL:
            self.snapshot = None

    def snapshot_for(self, args: dict) -> dict | None:
        snapshot = self.snapshot
        if (not snapshot or args.get("undo") != snapshot["number"]
                or time.monotonic() - snapshot["at"] > UNDO_WITHIN_SECS):
            return None
        return snapshot

    def why_not_restore(self, snapshot: dict | None, now: AudioState | None) -> str:
        """Why the speakers can't be put back now, or "" when they can."""
        if not snapshot:
            return NOTHING_TO_RESTORE
        if now is None:
            return SPEAKERS_GONE + " Nothing was put back."
        before, after = snapshot["before"], snapshot["after"]
        if now.device != before.device:
            return "Other speakers are in use now, so I didn't put anything back."
        if not now.same(after):
            return (f"The speakers were changed again since then (now {now.words()}), so I "
                    f"didn't put them back to {before.words()}.")
        return ""

    @staticmethod
    def read_now() -> tuple[AudioState | None, object]:
        try:
            device, endpoint = open_speakers()
            return read_state(device, endpoint), endpoint
        except Exception:  # noqa: BLE001 - the device vanished or Windows refused
            return None, None

    async def restore_target(self, args: dict) -> str:
        """Checked before asking and again after the yes: the change can still be put back on
        the same speakers. "" (nothing is asked or done) otherwise."""
        now, _ = self.read_now()
        return "" if self.why_not_restore(self.snapshot_for(args), now) else now.device

    def restore_question(self, args: dict) -> str:
        snapshot = self.snapshot_for(args)
        if not snapshot:
            return "Put the speakers back?"
        before = snapshot["before"]
        return (f"Put the speakers back to {before.level} percent"
                + (" and muted?" if before.muted else " with the sound on?"))

    def restore_preview(self, args: dict) -> str:
        snapshot = self.snapshot_for(args)
        if not snapshot:
            return ""
        return (f"{speaker_name()}: from {snapshot['after'].words()} back to "
                f"{snapshot['before'].words()}.")

    async def restore_speakers_tool(self, args: dict) -> ToolResult:
        """Runs after the yes. The snapshot is used up first, so it runs once and its own
        change is never offered as a new undo."""
        snapshot = self.snapshot_for(args)
        if snapshot:
            self.snapshot = None
        now, endpoint = self.read_now()
        refused = self.why_not_restore(snapshot, now)
        if refused:
            return ToolResult(refused, is_error=True)
        before = snapshot["before"]
        try:
            for write, value in writes_towards(now, before.scalar, before.muted):
                write(endpoint, value)
        except Exception as error:  # noqa: BLE001 - read back below and say what is true
            self.ctx.log.warning(f"Speakers: putting back failed: {error!r}")
        try:
            final = read_state(now.device, endpoint)
        except Exception:  # noqa: BLE001
            return ToolResult("I tried to put the speakers back but can't read them now, so I "
                              "don't know whether it worked.", is_error=True)
        if final.same(before):
            return ToolResult(f"The speakers are back at {before.words()}.")
        return ToolResult(f"I couldn't fully put the speakers back: they're at {final.words()}, "
                          f"not {before.words()}. You can ask me to set the volume or to mute.",
                          is_error=True)

    def plan_volume(self, match: IntentMatch, direction: int) -> str | None:
        """Before Jarvis asks: the exact level, the device and (for up/down) the level it starts
        from go into the match, so the yes runs what was asked and nothing else. A reply instead
        of a question when nothing would change or the speakers can't be read."""
        try:
            device, before, muted = speaker_id(), get_volume(), is_muted()
        except Exception:  # noqa: BLE001 - no speakers or Windows refused
            return SPEAKERS_GONE
        if direction:
            level = before + direction * self.ctx.settings.get("volume_step")
            match.groups["before"] = str(before)
        else:
            level = spoken_number(match.groups["level"])
        level = max(0, min(100, level))
        if level == before and not muted:
            return f"The volume is already {level} percent."
        match.groups.update(level=str(level), device=device,
                            unmute=" and turn the sound on" if muted else "",
                            change=f"{before} to {level} percent" + (", sound on" if muted else ""))
        return None

    def plan_mute(self, match: IntentMatch, muted: bool) -> str | None:
        try:
            device, now = speaker_id(), is_muted()
        except Exception:  # noqa: BLE001
            return SPEAKERS_GONE
        if now == muted:
            return "The sound is already off." if muted else "The sound is already on."
        match.groups.update(device=device, muted="1" if muted else "")
        return None

    @staticmethod
    def volume_preview(match: IntentMatch) -> str:
        return f"Speakers: volume from {match.groups.get('change', '')}."

    def still_as_asked(self, groups: dict) -> bool:
        """The device is the one the question was about, and for "up"/"down" the volume is
        still where it was then (otherwise the asked-for change is not the change made)."""
        if "device" not in groups or speaker_id() != groups["device"]:
            return False
        return "before" not in groups or get_volume() == int(groups["before"])

    async def apply_volume(self, match: IntentMatch) -> str:
        """Runs only after the yes, with the level from plan_volume."""
        if not self.still_as_asked(match.groups):
            return SPEAKERS_CHANGED
        _, after, problem = await self.change_speakers(int(match.groups["level"]), False)
        return problem or f"Volume {after.level}."

    async def apply_mute(self, match: IntentMatch) -> str:
        if not self.still_as_asked(match.groups):
            return SPEAKERS_CHANGED
        muted = bool(match.groups["muted"])
        _, _, problem = await self.change_speakers(None, muted)
        return problem or ("Muted." if muted else "Sound is back on.")

    async def say_volume(self, match: IntentMatch) -> str:
        return f"The volume is {get_volume()} percent."

    async def screenshot(self, match: IntentMatch) -> str:
        await asyncio.to_thread(take_screenshot)
        return "Screenshot saved in Pictures, Screenshots."

    async def lock(self, match: IntentMatch) -> str:
        lock_pc()
        return "Locked."

    def names_to_close(self, names: str) -> list[str]:
        """The apps in "Obsidian, Notion and Word". A document's own name can have commas and
        "and" in it, so the whole text is tried first."""
        whole = LIST_INTRO.sub("", names.strip(" .\n"))
        parts = [part.strip(" .") for part in re.split(r",| and ", whole) if part.strip(" .")]
        windows = open_windows()
        if windows_of(whole, windows) or (
                DOCUMENT.search(whole) and not any(windows_of(part, windows) for part in parts)):
            parts = [whole]
        parts = [self.taught(part) for part in parts]
        return ["everything" if EVERYTHING.fullmatch(part.lower())
                else part if DOCUMENT.search(part) else part.lower().title() for part in parts]

    def any_open(self, names: list[str]) -> bool:
        windows = open_windows()
        return any(windows_of(name, windows) for name in names)

    def what_to_close(self, match: IntentMatch) -> str | None:
        """Before anything is asked or closed: is it open? An app of this PC that isn't is said at
        once; other words ("the thing from yesterday") are for Claude, who sees the windows' names."""
        names = self.names_to_close(match.groups["app"])
        if self.any_open(names):
            return None
        if names and all(find_app(name, self.apps) for name in names):
            return f"{' and '.join(names)} {'isn' if len(names) == 1 else 'aren'}'t open."
        return LET_CLAUDE

    def not_open(self, args: dict) -> str | None:
        names = self.names_to_close(args["name"])
        if self.any_open(names):
            return None
        return "No app is open." if names == ["everything"] else f"I don't see {' or '.join(names)} open."

    async def close_apps(self, names: str) -> tuple[bool, str]:
        """Ask the windows of each named app ("Obsidian, Notion", or "everything") to close,
        then look again: an app is only called closed when its windows are really gone (one
        with unsaved work stays open and asks to save). A page in a browser closes only its
        own tab, never the whole browser."""
        apps = self.names_to_close(names)
        tabs: dict[int, str] = {}
        asked: dict[str, list[int]] = {}
        for app in apps:
            windows = open_windows()
            handles = windows_of(app, windows)
            if not handles:
                continue
            asked[app] = handles
            for window in [window for window in windows if window[0] in handles]:
                if is_browser_tab(app, window, windows):
                    tabs[window[0]] = window[1]
                    async with hold("hands", "Closing a tab"):
                        await asyncio.to_thread(close_tab, window[0], window[1])
                else:
                    ask_to_close(window[0])

        def still_open(app: str) -> bool:
            return any(handle in asked[app] and tabs.get(handle, title) == title
                       for handle, title, _ in open_windows())

        waited = 0.0
        while waited < CLOSE_WAIT_SECS and any(still_open(app) for app in asked):
            await asyncio.sleep(0.2)
            waited += 0.2
        stuck = [app for app in asked if still_open(app)]
        closed = [app for app in asked if app not in stuck]
        parts = []
        if closed:
            parts.append(f"Closed {' and '.join(closed)}.")
        if stuck:
            parts.append(f"{' and '.join(stuck)} didn't close; it may be asking to save "
                         "your work.")
        missing = [app for app in apps if app not in asked]
        if missing:
            parts.append(f"I don't see {' or '.join(missing)} open.")
        return bool(closed) and not stuck, " ".join(parts)

    async def quit_jarvis(self, match: IntentMatch) -> str:
        await self.ctx.bus.publish("quit")
        return "Goodbye."

    async def close_intent(self, match: IntentMatch) -> str:
        return (await self.close_apps(match.groups["app"]))[1]

    async def close_app_tool(self, args: dict) -> ToolResult:
        closed, said = await self.close_apps(args["name"])
        reason = "" if closed else "not_open" if "I don't see" in said else "not_verified"
        return ToolResult(said, is_error=not closed, reason=reason)

    def taught(self, name: str) -> str:
        """The app or address the user taught for this name, or the name itself."""
        row = self.ctx.store.execute("SELECT target FROM names WHERE name = ?",
                                     (spoken_name(name),)).fetchone()
        return row[0] if row else name

    def target_named(self, target: str) -> str | None:
        """The app or address these words mean. None when they mean neither."""
        target = target.strip().rstrip(".!")
        app = find_app(target, self.apps)
        if app:
            return app[0]
        if WEB_ADDRESS.fullmatch(target):
            return target if target.startswith("https://") else f"https://{target}"
        return target if is_site(target) else None

    def teach(self, name: str, target: str) -> str | None:
        """Save the user's name for an app or website. None when the target is neither."""
        target = self.target_named(target)
        if not target:
            return None
        self.ctx.store.execute("INSERT OR REPLACE INTO names VALUES (?, ?)",
                               (spoken_name(name), target))
        return target

    async def teach_intent(self, match: IntentMatch) -> str | None:
        target = self.teach(match.groups["name"], match.groups["target"])
        return f"Got it, {match.groups['name']} is {target}." if target else None

    async def remember_name_tool(self, args: dict) -> ToolResult:
        target = self.teach(args["name"], args["target"])
        if not target:
            return ToolResult(f"{args['target']!r} is no installed app or web address.",
                              is_error=True)
        return ToolResult(f"Saved: {args['name']} opens {target}.")

    async def show(self, name: str, before: set[int]) -> str:
        """Wait for the app's window (a new one first) and bring it to the front."""
        from plugins.windows.plugin import bring_to_front

        waited, seen = 0.0, False
        while waited < WINDOW_WITHIN_SECS:
            handles = windows_of(name, open_windows())
            new = [handle for handle in handles if handle not in before]
            if new or (handles and waited >= 1):
                seen = True
                if bring_to_front((new or handles)[0]):
                    return IN_FRONT
            await asyncio.sleep(0.25)
            waited += 0.25
        return BEHIND if seen else NOT_SEEN

    def show_soon(self, name: str, before: set[int]):
        """The same in the background: an instant reply doesn't wait for the window."""
        task = asyncio.create_task(self.show(name, before))
        self.showing.add(task)
        task.add_done_callback(self.showing.discard)

    async def open_app(self, name: str) -> str | None:
        """Open the app; reread the Start menu once if it's not found (maybe newly installed)."""
        name = self.taught(name)
        if name.startswith("https://"):
            webbrowser.open(name)
            return urlsplit(name).hostname
        app = find_app(name, self.apps)
        if not app:
            self.apps = await asyncio.to_thread(start_menu_apps)
            app = find_app(name, self.apps)
        if not app:
            return self.open_site(name)
        app_name, app_id = app
        try:
            os.startfile(f"shell:AppsFolder\\{app_id}")
        except OSError as error:
            self.ctx.log.warning(f"Opening {app_name} failed: {type(error).__name__}")
            raise LaunchFailed(app_name) from None
        return app_name

    def open_site(self, name: str) -> str | None:
        """A well-known website by its name ("YouTube"), opened in the default browser."""
        wanted = name.strip().lower().removesuffix(".com").removesuffix(" website")
        for site, url in SITES.items():
            if site.lower() == wanted:
                webbrowser.open(url)
                return site
        return None

    async def open_intent(self, match: IntentMatch) -> str | None:
        """One app, or several ("Notepad, Obsidian and Edge") when all are known. No such app
        ("open my calendar"): None lets Claude answer instead."""
        names = [match.groups["app"]]
        if not self.known(names[0]):
            names = [name for name in re.split(r",? and |, ", names[0]) if name.strip()]
            if len(names) > 1 and not all(self.known(name) for name in names):
                return None
        before = {handle for handle, _, _ in open_windows()}
        try:
            opened = [await self.open_app(name) for name in names]
        except LaunchFailed as failed:
            return explain("launch_failed", name=failed.app)
        if not all(opened):
            return None
        for name in opened:
            if name.lower() in self.apps:
                self.show_soon(name, before)
        return f"Opening {' and '.join(opened)}."

    def known(self, name: str) -> bool:
        name = self.taught(name)
        return bool(name.startswith("https://") or find_app(name, self.apps) or is_site(name))

    async def get_volume_tool(self, args: dict) -> ToolResult:
        return ToolResult(f"{get_volume()}")

    @staticmethod
    async def speaker_target(args: dict) -> str:
        """Checked before asking and again after the yes: the same output device."""
        return speaker_id()

    @staticmethod
    def volume_tool_preview(args: dict) -> str:
        level = max(0, min(100, int(args.get("level", 0))))
        return (f"{speaker_name()}: volume from {get_volume()} to {level} percent"
                + (", sound on." if is_muted() else "."))

    async def set_volume_tool(self, args: dict) -> ToolResult:
        before, after, problem = await self.change_speakers(int(args["level"]), False)
        if problem:
            return ToolResult(problem, is_error=True)
        if after.same(before):
            return ToolResult(f"The volume was already {after.level} percent with the sound on. "
                              "Nothing changed.")
        return ToolResult(f"Volume is now {after.level}.")

    async def set_mute_tool(self, args: dict) -> ToolResult:
        muted = bool(args["muted"])
        before, after, problem = await self.change_speakers(None, muted)
        if problem:
            return ToolResult(problem, is_error=True)
        if after.same(before):
            return ToolResult(("The sound was already off." if muted
                               else "The sound was already on.") + " Nothing changed.")
        return ToolResult("Muted." if muted else "Unmuted.")

    async def open_app_tool(self, args: dict) -> ToolResult:
        wanted = args["name"].strip().lower().removesuffix(" app")
        if wanted in BLOCKED_APPS or any(b in wanted for b in ("powershell", "regedit", "command prompt")):
            return ToolResult("Jarvis doesn't open terminals or system administration tools automatically.",
                              is_error=True)
        before = {handle for handle, _, _ in open_windows()}
        try:
            opened = await self.open_app(args["name"])
        except LaunchFailed as failed:
            return failure("launch_failed", name=failed.app)
        if not opened:
            near = difflib.get_close_matches(args["name"].lower(), self.apps, n=3, cutoff=0.5)
            similar = f" Similar apps: {', '.join(near)}." if near else ""
            return ToolResult(f"No Start menu app or known website matches {args['name']!r}."
                              f"{similar} For a website, use system__open_website with its "
                              "address. If it is the user's own name for something, ask once "
                              "which app or website they mean, then save it with "
                              "system__remember_name and open it.", is_error=True,
                              reason="unknown_app")
        if opened.lower() not in self.apps:
            return ToolResult(f"Opened {opened} in the browser.")
        shown = await self.show(opened, before)
        if shown == NOT_SEEN:
            return ToolResult(f"{explain('not_verified', name=opened)} Say it is starting; don't "
                              "say it opened.", reason="not_verified")
        return ToolResult({
            IN_FRONT: f"{opened} is open and in front.",
            BEHIND: f"{opened} is open, but Windows kept it behind another window: its button "
                    "in the taskbar flashes.",
        }[shown])

    async def open_website_tool(self, args: dict) -> ToolResult:
        url = args["url"].strip()
        if "\n" in url or "\r" in url:
            return ToolResult("Only https addresses of websites can be opened.", is_error=True)
        if "://" not in url:
            url = f"https://{url}"
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            return ToolResult("Only https addresses of websites can be opened.", is_error=True)
        if len(parts.query) > MAX_URL_QUERY_CHARS:
            return ToolResult("That web address has too much data in its query string.", is_error=True)
        webbrowser.open(url)
        return ToolResult(f"Opened {parts.hostname} in the browser.")

    async def screenshot_tool(self, args: dict) -> ToolResult:
        return ToolResult(f"Saved {await asyncio.to_thread(take_screenshot)}")

    async def lock_tool(self, args: dict) -> ToolResult:
        lock_pc()
        return ToolResult("The PC is locked.")

"""Records what the user does once (clicks, typing, keys, going to another app) as protocol steps.

Windows tells us about every click and key (pynput listeners). Those threads must be quick, so they
only put events in a queue; run() takes them out and turns them into steps. Nothing is saved or
logged here: the user sees the steps in the editor first.

Typed text is kept only when Windows says the field is a normal text field. In a password field it is
dropped, and when the app doesn't say, the step stays empty for the user to fill in.
"""
import ctypes
import math
import queue
import time

from pynput import keyboard, mouse

from plugins.protocols import hands
from plugins.protocols.hands import PASSWORD, TEXT, UNKNOWN, CantDo
from plugins.system.plugin import open_windows
from plugins.windows.plugin import app_name, window_in_front

MAX_SECS = 15 * 60
MAX_STEPS = 40
MAX_TYPED = 2000
LOOK_EVERY_SECS = 0.1
LEAVE_SECS = 3
# The button or field is looked at right after the click or key. Later it may be another one.
TOO_LATE_SECS = 0.4
# A window that comes up this soon after a click or key came from it.
CAUSED_SECS = 3
DRAG_PIXELS = 12
SAME_PLACE_PIXELS = 6
CAPS_LOCK = 0x14
# The start menu and search: going there is only the way to the next app.
WINDOWS_OWN = {"searchhost", "startmenuexperiencehost", "shellexperiencehost", "searchapp"}
DESKTOP = "Program Manager"
STORE_APPS = "applicationframehost"  # one program that shows the windows of many apps
NOT_RECORDED = {"alt+tab", "alt+shift+tab", "win+tab", "alt+esc"}
WORST_FIRST = (PASSWORD, UNKNOWN, TEXT)

NAMES = {key: name for name, key in hands.KEYS.items()}
HOLDS = {keyboard.Key.ctrl: "ctrl", keyboard.Key.ctrl_l: "ctrl", keyboard.Key.ctrl_r: "ctrl",
         keyboard.Key.shift: "shift", keyboard.Key.shift_l: "shift", keyboard.Key.shift_r: "shift",
         keyboard.Key.alt: "alt", keyboard.Key.alt_l: "alt", keyboard.Key.alt_r: "altgr",
         keyboard.Key.alt_gr: "altgr", keyboard.Key.cmd: "win", keyboard.Key.cmd_l: "win",
         keyboard.Key.cmd_r: "win"}
NUMBER_PAD = {96 + digit: str(digit) for digit in range(10)} | {
    106: "*", 107: "+", 109: "-", 110: ".", 111: "/"}

PASSWORD_NOTE = "You typed in a password field. I left that out; type it yourself when it runs."
UNKNOWN_NOTE = "One app didn't say what kind of field you typed in, so I left that text out. Fill it in."
DRAG_NOTE = "Dragging with the mouse can't be recorded."
UNNAMED_NOTE = ("Some clicks have no name, because the app doesn't say it. Give them one, and tick "
                "“Ask me first” if they send, delete or pay.")
FULL_NOTE = f"That was the limit of {MAX_STEPS} steps."
UNNAMED = "unnamed spot"


class Recorder:
    """One recording. ignored_keys: Jarvis's own shortcuts, like "ctrl+1"."""

    def __init__(self, ignored_keys: set[str] = frozenset()):
        self.ignored_keys = NOT_RECORDED | set(ignored_keys)
        self.events = queue.Queue()
        self.steps: list[dict] = []
        self.notes: list[str] = []
        self.held: set[str] = set()
        self.programs = {program_of(title, program) for _, title, program in open_windows()}
        self.window = 0
        self.arrival: dict | None = None  # the step that brings the window back before typing
        self.newest: dict | None = None  # the step for the window in front, while nothing followed
        self.text, self.field = "", TEXT
        self.acted = self.click_time = 0.0
        self.pressed_at = self.clicked_at = (0, 0)
        self.recorded_press = False

    def run(self) -> dict:
        """Record until Jarvis's window is in front again, or for 15 minutes at most."""
        until = time.monotonic() + LEAVE_SECS
        while hands.jarvis_in_front() and time.monotonic() < until:
            time.sleep(LOOK_EVERY_SECS)
        until = time.monotonic() + MAX_SECS
        with (mouse.Listener(on_click=self.on_click),
              keyboard.Listener(on_press=self.on_press, on_release=self.on_release)):
            while not self.is_over() and time.monotonic() < until:
                try:
                    kind, *what = self.events.get(timeout=LOOK_EVERY_SECS)
                except queue.Empty:
                    self.look_in_front()
                else:
                    getattr(self, kind)(*what)
        self.end_text()
        return {"steps": self.steps[:MAX_STEPS], "notes": self.notes}

    def is_over(self) -> bool:
        if len(self.steps) >= MAX_STEPS:
            self.note(FULL_NOTE)
            return True
        return self.events.empty() and hands.jarvis_in_front()

    def note(self, text: str):
        if text not in self.notes:
            self.notes.append(text)

    # What Windows tells us. These only put events in the queue.

    def on_click(self, _x, _y, button, pressed):
        if button in (mouse.Button.left, mouse.Button.right):
            self.events.put(("press" if pressed else "release", *hands.mouse_position(),
                             button.name, time.monotonic()))

    def on_release(self, key):
        self.held.discard(HOLDS.get(key))
        if HOLDS.get(key) == "altgr":
            self.held.discard("ctrl")  # Windows presses Ctrl along with AltGr

    def on_press(self, key):
        if key in HOLDS:
            self.held.add(HOLDS[key])
            return
        event = self.key_event(key)
        if event:
            self.events.put((*event, time.monotonic()))

    def key_event(self, key) -> tuple[str, str] | None:
        """("typed", "a") or ("shortcut", "ctrl+s")"""
        vk = getattr(key, "vk", None)
        char = NUMBER_PAD.get(vk) or getattr(key, "char", None) or ""
        if key == keyboard.Key.space:
            char = " "
        shortcut = self.held & {"ctrl", "alt", "win"} and "altgr" not in self.held
        if not shortcut:
            if key == keyboard.Key.enter and "shift" in self.held:
                return "typed", "\n"
            if char.isprintable() and char:
                caps = ctypes.windll.user32.GetKeyState(CAPS_LOCK) & 1
                return "typed", char.swapcase() if caps and char.isalpha() else char
        name = NAMES.get(key) or ("space" if char == " " else None)
        if not name and vk and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
            name = chr(vk).lower()
        if not name:
            return None
        held = [one for one in ("ctrl", "shift", "alt", "win") if one in self.held]
        return "shortcut", "+".join([*held, name])

    # Turning the events into steps

    def press(self, x: int, y: int, button: str, when: float):
        self.look_in_front()
        self.end_text()
        self.pressed_at, self.recorded_press = (x, y), False
        last = self.steps[-1] if self.steps else {}
        if (button == "left" and last.get("button") == "left"
                and when - self.click_time < ctypes.windll.user32.GetDoubleClickTime() / 1000
                and math.dist((x, y), self.clicked_at) <= SAME_PLACE_PIXELS):
            last["button"] = "double"
            return
        try:
            spot = hands.spot_at(x, y)
        except CantDo:
            self.acted = 0.0
            return
        if spot["program"] in WINDOWS_OWN or spot["title"] == DESKTOP:
            self.acted = 0.0
            return
        label = spot.pop("label")
        if time.monotonic() - when > TOO_LATE_SECS:
            label = ""
            for field in ("name", "kind", "inside"):
                spot.pop(field, None)
        if not label:
            self.note(UNNAMED_NOTE)
        self.steps.append({"do": "click", "spot": spot, "label": label or UNNAMED, "button": button})
        self.arrival, self.recorded_press = None, True
        self.clicked_at, self.click_time, self.acted = (x, y), when, time.monotonic()

    def release(self, x: int, y: int, _button: str, _when: float):
        if self.recorded_press and math.dist((x, y), self.pressed_at) > DRAG_PIXELS:
            self.steps.pop()
            self.note(DRAG_NOTE)
        self.recorded_press = False

    def typed(self, char: str, when: float):
        program = self.look_in_front()
        if not program:
            return
        field = hands.field_in_focus(program)
        if time.monotonic() - when > TOO_LATE_SECS and field == TEXT:
            field = UNKNOWN
        self.field = min(self.field, field, key=WORST_FIRST.index)
        self.text += char

    def shortcut(self, keys: str, when: float):
        if keys in self.ignored_keys:
            self.acted = 0.0
            return
        if not self.look_in_front():
            return
        if keys == "backspace" and self.text:
            self.text = self.text[:-1]
            return
        self.end_text()
        self.arrive()
        self.steps.append({"do": "keys", "keys": keys})
        self.acted = time.monotonic()

    def end_text(self):
        """What was typed so far becomes one step."""
        text, field, self.text, self.field = self.text, self.field, "", TEXT
        if field == PASSWORD:
            self.note(PASSWORD_NOTE)
            return
        if not text:
            return
        self.arrive()
        if field == UNKNOWN:
            self.note(UNKNOWN_NOTE)
            text = ""
        self.steps.append({"do": "type", "text": text[:MAX_TYPED]})
        self.acted = time.monotonic()

    def arrive(self):
        """Typing goes to the window in front, so get that one there first."""
        if self.arrival:
            self.steps.append(self.arrival)
            self.arrival = None

    def look_in_front(self) -> str:
        """Notice another window in front. Returns its program, or "" for Windows' own parts."""
        front = window_in_front()
        program = next((program for handle, _, program in open_windows()
                        if front and handle == front[0]), "")
        if not program or program in WINDOWS_OWN:
            return ""
        if front[0] == self.window:
            self.follow_title(front[1])
            return program
        self.end_text()
        self.window = front[0]
        name = app_name(front[1])
        came_by_itself = time.monotonic() - self.acted < CAUSED_SECS
        is_new = program_of(front[1], program) not in self.programs
        step = {"do": "wait_window" if came_by_itself else "open_app" if is_new else "switch",
                "name": name}
        if not is_new:
            self.arrival = step
        else:
            self.programs.add(program_of(front[1], program))
            self.steps.append(step)
            self.arrival = None
        self.newest = step
        return program

    def follow_title(self, title: str):
        """A window that is still loading often has another title at first."""
        if self.newest and (self.newest is self.arrival or self.newest is self.steps[-1]):
            self.newest["name"] = app_name(title)


def program_of(title: str, program: str) -> str:
    return app_name(title) if program == STORE_APPS else program

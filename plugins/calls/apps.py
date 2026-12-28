"""Calls through WhatsApp and Viber, in the apps the user is signed in to on this PC.

Neither app lets a program place a call, so Jarvis does what the user would do: it opens the chat
of a number (both apps have a link for that) and presses the call button, through Windows' UI
Automation, never with the mouse. Two rules protect the user:

- the wrong person is never called: the number the app shows for the open chat must be the one in
  the plan, digit by digit, right before the button is pressed
- nothing that costs money is pressed: Viber's paid calls ("Viber Out") have their own button and
  menu line, and both are left alone

AppLine is one call: its sound goes through voice/app_audio.py. Everything here blocks, so the plugin
runs it in the line's own thread (`do`). The apps change now and then; the names Jarvis looks for
are the constants below.
"""
import asyncio
import ctypes
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes

import psutil

from plugins.protocols.hands import accessibility
from plugins.windows.plugin import bring_to_front
from voice.app_audio import NO_CABLE, AppMicrophone, AudioError, cable_microphone, listens_to_cable

APPS = {"whatsapp": "WhatsApp", "viber": "Viber"}
OPEN_SECS = 18
RING_SECS = 15
PANEL_SECS = 6
HANG_UP_SECS = 5
LOOK_EVERY_SECS = 0.4
ANSWER_WITHIN_MS = 8000
SMALLEST_WINDOW = 100
# Windows' numbers (UI Automation): kinds of controls, properties, ways to press, where to look
BUTTON, MENU_ITEM, TEXT, DOCUMENT = 50000, 50011, 50020, 50030
CONTROL_TYPE, AUTOMATION_ID, INSIDE_IT = 30003, 30011, 4
PRESS, OPEN_OR_CLOSE, SWITCH = (
    (10000, "IUIAutomationInvokePattern", "Invoke"),
    (10005, "IUIAutomationExpandCollapsePattern", "Expand"),
    (10015, "IUIAutomationTogglePattern", "Toggle"))
CALL_TIMER = re.compile(r"\d{1,2}(:\d{2}){1,2}")

# WhatsApp: the names of its buttons in English and Romanian, and the ids in its call window
VOICE_CALL = re.compile(r"(voice call|apel vocal|apel audio)", re.IGNORECASE)
END_CALL = re.compile(r"(end|leave|hang up)( the)? call|hang up|(încheie|închide|termină) apelul", re.IGNORECASE)
END_CALL_ID = "NewEndCallButton"
CALL_STATUS_IDS = ("CallStatusText", "AvLayoutCallStatusText")

# Viber: its buttons have no names, but the kind of button is in their class
CALL_BUTTON, IN_CALL_BUTTON = "ViberCallButton_", "VideoButton_"
PAID_CALL = "viber out"
FREE_VIBER_CALL = re.compile(r"(viber|free|voice|audio|apel|gratuit)", re.IGNORECASE)


class CallProblem(Exception):
    """Why there is no call, in words for the user. started: the call may be ringing anyway."""

    def __init__(self, words: str, started: bool = False):
        super().__init__(words)
        self.started = started


def digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def same_number(seen: str, target: str) -> bool:
    """True when `seen` and `target` represent the same phone number, allowing local trunk-0
    formats (e.g. Moldova 069650225 vs +37369650225 or Romania 0721123456 vs +40721123456)."""
    a, b = digits(seen), digits(target)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if short.startswith("0") and len(short) >= 8:
        national = short[1:]
        if len(long) - len(national) in range(1, 5) and long.endswith(national):
            return True
    return len(short) >= 8 and len(long) - len(short) in range(1, 5) and long.endswith(short)


def process_called(program: str) -> int | None:
    for process in psutil.process_iter(["name"]):
        if (process.info["name"] or "").lower() == program.lower():
            return process.pid
    return None


def window_in_front() -> int:
    return ctypes.windll.user32.GetForegroundWindow()


def not_possible(app: str) -> str:
    """Why no call can go through this app on this PC, in words for the user; "" when it can."""
    if not installed(app):
        return f"{APPS[app]} isn't installed on this PC."
    return "" if cable_microphone() else NO_CABLE


def installed(app: str) -> bool:
    """Whether Windows has an app that opens this kind of link ("whatsapp", "viber")."""
    if sys.platform != "win32":
        return False
    program = 4  # ASSOCSTR_FRIENDLYAPPNAME
    name, size = ctypes.create_unicode_buffer(260), ctypes.c_ulong(260)
    return ctypes.windll.shlwapi.AssocQueryStringW(0, program, app, None, name, ctypes.byref(size)) == 0


def windows_of(process_id: int) -> list[int]:
    """The program's windows, the visible ones first (a hidden one can still hold the call)."""
    api = ctypes.windll.user32
    found = []

    def look(window, _):
        owner, area = wintypes.DWORD(), wintypes.RECT()
        api.GetWindowThreadProcessId(window, ctypes.byref(owner))
        if owner.value == process_id:
            api.GetWindowRect(window, ctypes.byref(area))
            if area.right - area.left >= SMALLEST_WINDOW:
                found.append(window)
        return True

    api.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(look), 0)
    return sorted(found, key=lambda window: not api.IsWindowVisible(window))


class Control:
    """One button or text of an app, as it was when we looked."""

    def __init__(self, element, module):
        self.element = element
        self.module = module
        self.kind = element.CurrentControlType
        self.name = (element.CurrentName or "").strip()
        self.id = element.CurrentAutomationId or ""
        self.made_as = element.CurrentClassName or ""
        self.enabled = bool(element.CurrentIsEnabled)
        area = element.CurrentBoundingRectangle
        self.place = (area.left, area.top, area.right - area.left, area.bottom - area.top)

    def press(self) -> bool:
        for pattern_id, interface, action in (PRESS, OPEN_OR_CLOSE, SWITCH):
            try:
                pattern = self.element.GetCurrentPattern(pattern_id)
                getattr(pattern.QueryInterface(getattr(self.module, interface)), action)()
                return True
            except Exception:  # noqa: BLE001, S112  (this control can't be pressed that way)
                continue
        return False


class Desk:
    """What the app shows, read through UI Automation. Tests put a pretend one here."""

    def __init__(self):
        self.automation, self.module = accessibility()
        self.automation.TransactionTimeout = ANSWER_WITHIN_MS

    def controls(self, window: int, *kinds: int, page: bool = False) -> list[Control]:
        """Every control of these kinds. page: only inside the web page the window shows (reading
        the whole window of such an app takes seconds, its page takes none)."""
        found = []
        try:
            root = self.automation.ElementFromHandle(window)
            if page:
                root = root.FindFirst(INSIDE_IT, self.is_a(CONTROL_TYPE, DOCUMENT))
            if not root:
                return []
            for kind in kinds:
                elements = root.FindAll(INSIDE_IT, self.is_a(CONTROL_TYPE, kind))
                found += [Control(elements.GetElement(n), self.module) for n in range(elements.Length)]
        except Exception:  # noqa: BLE001  (the app changed while it was read: look again)
            return []
        return found

    def with_id(self, window: int, name: str) -> Control | None:
        try:
            element = self.automation.ElementFromHandle(window).FindFirst(
                INSIDE_IT, self.is_a(AUTOMATION_ID, name))
            return Control(element, self.module) if element else None
        except Exception:  # noqa: BLE001
            return None

    def is_a(self, what: int, value):
        return self.automation.CreatePropertyCondition(what, value)


class AppLine:
    """One call through an app: call(number), then state() until it is "ended", and hang_up()."""

    app = ""
    program = ""
    link = ""

    def __init__(self):
        self.thread = ThreadPoolExecutor(1, f"{self.app} call")
        self.desk: Desk | None = None
        self.process_id = 0
        self.microphone: AppMicrophone | None = None
        self.call_window = 0

    async def do(self, work, *args):
        """Run one of the steps below in the line's own thread."""
        return await asyncio.get_running_loop().run_in_executor(self.thread, work, *args)

    # Before the call

    def prepare(self):
        """The app is running, no call is on and the cable is there. Nothing is pressed yet."""
        if not cable_microphone():
            raise CallProblem(NO_CABLE)
        self.desk = self.desk or Desk()
        self.process_id = process_called(self.program) or self.start_app()
        if self.hang_up_button():
            raise CallProblem(f"You are already on a call in {self.app}.")
        self.microphone = AppMicrophone(self.process_id)
        self.give_voice()

    def start_app(self) -> int:
        self.open(self.link.partition(":")[0] + ":")
        return self.wait(lambda: process_called(self.program),
                         f"{self.app} didn't start. Is it installed and signed in?")

    def open(self, address: str):
        try:
            os.startfile(address)
        except OSError:
            raise CallProblem(f"I can't open {self.app}. Is it installed on this PC?") from None

    def wait(self, look, otherwise: str, secs: float = OPEN_SECS, started: bool = False):
        """The first thing look() finds, or CallProblem(otherwise)."""
        deadline = time.monotonic() + secs
        while True:
            found = look()
            if found:
                return found
            if time.monotonic() > deadline:
                raise CallProblem(otherwise, started)
            time.sleep(LOOK_EVERY_SECS)

    # The call

    def call(self, number: str):
        """Open the chat, make sure it is the right one, press the call button and see it ring.
        The window the user was in gets the keyboard back."""
        before = window_in_front()
        try:
            self.open(self.link.format(number=digits(number)))
            self.press_call(digits(number))
            self.wait(self.hang_up_button, f"I pressed the call button, but I can't see the call in {self.app}. "
                      "Please look there: it may be ringing.", RING_SECS, started=True)
        finally:
            if before and before != window_in_front():
                bring_to_front(before)

    def press_call(self, number: str):
        raise NotImplementedError

    def hang_up_button(self) -> Control | None:
        raise NotImplementedError

    def answered(self) -> bool:
        """The app shows that the other side picked up. (Words we hear count as well.)"""
        raise NotImplementedError

    def state(self) -> str:
        """ "ringing", "talking" or "ended"."""
        if not self.hang_up_button():
            return "ended"
        return "talking" if self.answered() else "ringing"

    def hang_up(self) -> bool:
        """True when the call is really over."""
        deadline = time.monotonic() + HANG_UP_SECS
        while True:
            button = self.hang_up_button()
            if not button:
                return True
            if time.monotonic() > deadline:
                return False
            button.press()
            time.sleep(LOOK_EVERY_SECS)

    # Jarvis's voice

    def give_voice(self) -> bool:
        """The app uses the cable as its microphone from now on. Windows may only know the app
        once it has made a sound, so this is tried again while it rings."""
        try:
            return self.microphone.use_cable()
        except AudioError as problem:
            raise CallProblem(str(problem)) from None

    def hears_jarvis(self) -> bool:
        return listens_to_cable(self.process_id)

    def close(self):
        """The app gets its own microphone back. The line is used for one call only."""
        self.thread.shutdown(wait=False)
        self.desk = None  # Windows wants it let go in the thread that made it
        if self.microphone:
            self.microphone.put_back()


class WhatsAppLine(AppLine):
    app = "WhatsApp"
    program = "WhatsApp.Root.exe"
    link = "whatsapp://send?phone={number}"

    def page(self, *kinds: int) -> list[Control]:
        for window in windows_of(self.process_id):
            found = self.desk.controls(window, *kinds, page=True)
            if found:
                return found
        return []

    def call_button(self) -> Control | None:
        return next((c for c in self.page(BUTTON) if VOICE_CALL.fullmatch(c.name)), None)

    def press_call(self, number: str):
        self.wait(self.call_button, "WhatsApp didn't open a chat I can call. Is that number on WhatsApp?")
        deadline = time.monotonic() + OPEN_SECS / 2
        while not self.shows(number):  # an older chat may still be open while the new one loads
            if time.monotonic() > deadline:
                raise CallProblem("I couldn't make sure that WhatsApp opened the right person's chat, so I "
                                  "didn't call. Is that number on WhatsApp?")
        button = self.call_button()
        if not button or not button.press():
            raise CallProblem("WhatsApp's call button couldn't be pressed.")

    def shows(self, number: str) -> bool:
        """The number belongs to the open chat. Its contact panel says so: the number must appear
        when the panel opens (one that was there before may stand in a message)."""
        call = self.call_button()
        header = self.header(call) if call else None
        if not header:
            time.sleep(LOOK_EVERY_SECS)
            return False
        before = self.places_of(number)
        if any(inside(place, header.place) for place in before):
            return True  # not in the user's contacts: the chat's title is the number
        header.press()
        deadline = time.monotonic() + PANEL_SECS
        while time.monotonic() < deadline:
            time.sleep(LOOK_EVERY_SECS)
            if self.places_of(number) - before:
                return True
        return False

    def header(self, call: Control) -> Control | None:
        """The chat's title: the widest button in the row of the call button, left of it."""
        middle = call.place[1] + call.place[3] / 2
        row = [c for c in self.page(BUTTON) if c.place[0] < call.place[0]
               and c.place[1] <= middle <= c.place[1] + c.place[3] and c.place[3] < 2 * call.place[3]]
        return max(row, key=lambda control: control.place[2], default=None)

    def places_of(self, number: str) -> set[tuple]:
        return {c.place for c in self.page(TEXT) if same_number(c.name, number)}

    def hang_up_button(self) -> Control | None:
        """In the call's own window. Once found, only that window is looked at."""
        windows = windows_of(self.process_id)
        if self.call_window in windows:
            windows = [self.call_window]
        for window in windows:
            button = self.desk.with_id(window, END_CALL_ID)
            if not button and not self.desk.controls(window, BUTTON, page=True):
                button = next((c for c in self.desk.controls(window, BUTTON) if END_CALL.fullmatch(c.name)), None)
            if button:
                self.call_window = window
                return button
        self.call_window = 0
        return None

    def answered(self) -> bool:
        texts = [self.desk.with_id(self.call_window, name) for name in CALL_STATUS_IDS]
        return any(text and CALL_TIMER.fullmatch(text.name) for text in texts)


def inside(place: tuple, area: tuple) -> bool:
    return (area[0] <= place[0] and area[1] <= place[1]
            and place[0] + place[2] <= area[0] + area[2] and place[1] + place[3] <= area[1] + area[3])


class ViberLine(AppLine):
    app = "Viber"
    program = "Viber.exe"
    link = "viber://chat?number=%2B{number}"

    def buttons(self, made_as: str, *kinds: int) -> list[Control]:
        return [control for window in windows_of(self.process_id)
                for control in self.desk.controls(window, *(kinds or (BUTTON,)))
                if control.made_as.startswith(made_as)]

    def call_button(self) -> Control | None:
        """The free call button. "ViberOutCallButton", the paid one, starts differently."""
        return next(iter(self.buttons(CALL_BUTTON)), None)

    def _window_shows_number(self, number: str) -> bool:
        return any(same_number(c.name, number) for c in self.buttons("", TEXT))

    def press_call(self, number: str):
        """The call button opens a menu: "Free Viber call" (or localized free/audio call) and
        "<number> (Viber Out)". The second line (or the chat header text) proves whose chat this
        is; only the free call line is ever pressed."""
        from loguru import logger

        deadline = time.monotonic() + OPEN_SECS
        last_seen: list[str] = []
        while time.monotonic() < deadline:
            time.sleep(LOOK_EVERY_SECS)
            button = self.call_button()
            if not button or not button.press():
                continue
            time.sleep(LOOK_EVERY_SECS)
            # Some newer Viber builds start a free call directly without a dropdown menu
            if self.hang_up_button():
                if self._window_shows_number(number):
                    return
                self.hang_up()
                raise CallProblem(
                    "Viber started calling before I could verify the chat, so I hung up. "
                    "Please check Viber.",
                    started=True,
                )
            lines = self.buttons("", MENU_ITEM)
            if not lines:
                bx, by, _bw, bh = button.place
                lines = [
                    c for c in self.buttons("", BUTTON)
                    if c.name and not c.made_as.startswith((CALL_BUTTON, "ViberOut", IN_CALL_BUTTON))
                    and abs(c.place[0] - bx) <= 260 and abs(c.place[1] - (by + bh)) <= 220
                ]
            last_seen = [c.name for c in lines if c.name]
            paid = next((c for c in lines if PAID_CALL in c.name.lower() and digits(c.name)), None)
            free = next(
                (c for c in lines
                 if c.name and PAID_CALL not in c.name.lower()
                 and "video" not in c.name.lower()
                 and not digits(c.name)
                 and FREE_VIBER_CALL.search(c.name)),
                None,
            )
            matched = (paid is not None and same_number(paid.name, number)) or (
                paid is None and self._window_shows_number(number)
            )
            if free and matched:
                if free.press():
                    return
                break
            if lines:
                button.press()  # another chat is still open: close its menu and look again
            time.sleep(LOOK_EVERY_SECS)
        logger.debug(f"Viber call verification failed for number ending ...{number[-4:]}; menu seen={last_seen!r}")
        raise CallProblem("I couldn't make sure that Viber opened the right person's chat, so I didn't call. "
                          "Is that number on Viber?")

    def in_call(self) -> list[Control]:
        """The round buttons under a call, from left to right."""
        return sorted(self.buttons(IN_CALL_BUTTON), key=lambda control: control.place[0])

    def hang_up_button(self) -> Control | None:
        """The last one in the row."""
        return next(iter(self.in_call()[-1:]), None)

    def answered(self) -> bool:
        """ "Transfer", the one before it, only works once the call is answered."""
        row = self.in_call()
        return len(row) > 2 and row[-2].enabled


LINES = {"whatsapp": WhatsAppLine, "viber": ViberLine}

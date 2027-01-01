"""Jarvis's hands for the background worker: it sees the main screen and uses the real mouse and
keyboard, through Claude's computer use toolset (computer_toolset_20260801).

Our code decides what is allowed, not Claude:
- nothing happens until the user said yes to this job using the computer (grant), and it ends
  with the job, after 30 minutes, or as soon as the user moves the mouse, uses the keyboard,
  presses Esc or talks to Jarvis (they're back); after that the job can't ask again. In live
  mode (steerable) talking only holds the hands still until the words have reached the job, and
  with the setting free_mouse the user goes on using their mouse and keyboard (beside.py),
- a click on a button whose words mean send, delete, pay... (RISKY), Enter outside a search or
  address field or the text of a plain editor like Notepad (EDITORS), opening things in File Explorer, Alt+F4 and Shift+Delete wait for the user's
  yes (away: no answer means no). Space and Shift+Enter on a focused button count as a click on it,
- never: password fields, card numbers, the Windows key, Jarvis's own shortcuts (Ctrl+digit),
  opening programs and scripts by double click, and apps where one wrong move is dangerous
  (terminals, password managers, Windows security, the registry, Jarvis itself, so it can't
  answer its own yes card),
- after a yes the button or the window must still be the one that was asked about,
- only the main screen is seen and used; screenshots go to Claude and are not kept.
All the Windows work is in WindowsDesktop, so the rules can be tested with a pretend screen.
"""
import asyncio
import base64
import ctypes
import io
import os
import re
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from ctypes import wintypes

from plugins.screen.private_windows import PASSWORD_MANAGERS, grab

TOOLSET = {"type": "computer_toolset_20260801",
           "configs": {"hold_key": {"enabled": False}, "left_mouse_down": {"enabled": False},
                       "left_mouse_up": {"enabled": False}}}
TOOLSET_NAME = "computer"
CHANGED_MEANWHILE = ("The screen changed while the user was asked, so it didn't happen. Look again.")
WAS_HERE = "Not done: the user did something in this window meanwhile. Look at the new screenshot."
LOOKING = {"screenshot", "zoom", "wait", "cursor_position"}
NOT_RUN = "Not executed: an earlier computer action in this turn failed."
LONG_EDGE = 1366
GRANT_SECS = 30 * 60
STILL_SECS, STILL_WAIT_SECS = 1.0, 6.0
LOOK_EVERY_SECS = 0.05
MOUSE_MOVED_PIXELS = 25
LONGEST_WAIT_SECS = 10
SETTLE_SECS = 0.15
CHARACTER_SECS, LINE_SECS = 0.012, 0.08  # typed at full speed, Notepad drops and mixes letters
HEARD_AFTER_ASKING_SECS = 4
LONGEST_TALK_SECS = 60  # then the hands go on, whatever the voice engine says
TALK_KEY_SECS = 0.3  # the talk key's own message and its key-up may come a moment later
MOST_SCROLL = 30
GLANCE_SHRINK = 8  # a glance is the screen at an eighth of its size, in grey
GLANCE_SHADES, GLANCE_PIXELS = 12, 5  # smaller differences (a blinking cursor) don't count
MOST_CONTROLS, CONTROLS_WAIT_SECS = 150, 1.0
# Windows' numbers for what can be clicked or typed in: button, check box, combo box, edit,
# link, list item, menu item, radio button, tab, tree item, data item, split button
CLICKABLE = (50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50019, 50024, 50029, 50031)
PARTS_OF_BUTTONS, MOST_PARTS = {50006, 50020}, 4  # a picture, words
PRESSABLE = {50000, 50002, 50005, 50011, 50013, 50019, 50031}  # CLICKABLE without fields and rows
ROWS = {50007, 50024, 50029}  # list, tree and data items: last, a chat list has hundreds
NAME, BOUNDS, KIND, OFFSCREEN = 30005, 30001, 30003, 30022
RISKY = re.compile(
    r"\b(send|delete|remove|erase|pay|buy|purchase|order|checkout|book|subscribe|unsubscribe|"
    r"submit|post|publish|share|transfer|confirm|accept|agree|install|uninstall|format|reset|"
    r"shut ?down|restart|sign out|log ?out|recycle bin|empty|discard|forward|reply|merge|"
    r"deploy|approve|allow|authori[sz]e|grant|sign in|log ?in|upload|yes)\b", re.IGNORECASE)
# Apps where Enter sends what was typed to a person.
CHAT_APPS = re.compile(r"viber|whatsapp|telegram|signal|messenger|discord|slack|teams", re.IGNORECASE)
PROGRAM_FILE = re.compile(r"\.(exe|msi|bat|cmd|ps1|vbs|js|scr|lnk|reg|hta|com)\b", re.IGNORECASE)
CARD_NUMBER = re.compile(r"\b(?:\d[ -]?){13,19}\b")
EDITORS = {"notepad", "wordpad", "winword", "notepad++", "obsidian", "onenote"}
SEARCH_FIELD = re.compile(r"search|address|find|url|filter|look up", re.IGNORECASE)
NEVER_PROGRAMS = {
    "jarvis", "cmd", "powershell", "pwsh", "windowsterminal", "wt", "conhost", "bash", "wsl",
    "regedit", "mmc", "taskmgr", "consent", "securityhealthui",
} | PASSWORD_MANAGERS
POINTED = {"left_click", "right_click", "middle_click", "double_click", "triple_click",
           "left_click_drag", "mouse_move", "scroll"}
MODIFIERS = {"ctrl", "shift", "alt"}
KEY_NAMES = {"return": "enter", "escape": "esc", "pagedown": "pagedown", "pageup": "pageup",
             "control": "ctrl", "del": "delete", "backspace": "backspace", "space": "space",
             "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right"}
KEYS = {"enter", "tab", "esc", "space", "backspace", "delete", "up", "down", "left", "right",
        "home", "end", "pageup", "pagedown", *(f"f{number}" for number in range(1, 13))}
WINDOWS_KEY = {"super", "win", "windows", "cmd", "meta"}
ASK_FIRST_KEYS = {("alt", "f4"): "close the window in front with Alt+F4",
                  ("shift", "delete"): "delete for good with Shift+Delete",
                  ("ctrl", "shift", "delete"): "press Ctrl+Shift+Delete"}


MOUSE_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
WHEEL, HORIZONTAL_WHEEL, WHEEL_STEP = 0x0800, 0x1000, 120


def same_glance(one, other) -> bool:
    """Whether two glances show the same screen."""
    from PIL import ImageChops

    shades = ImageChops.difference(one, other).histogram()
    return sum(shades[GLANCE_SHADES:]) < GLANCE_PIXELS


def risk_in_type(made_as: str) -> str:
    """ "Send" for "SendToolbarButton" or "AISendButton_QMLTYPE_1418". Viber's buttons have no names, but the type of
    the button says what it does."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?=[A-Z][a-z])", " ", made_as.partition("_")[0])
    risky = RISKY.search(words)
    return risky.group().capitalize() if risky else ""


class HandsOff(Exception):
    """An action that may not run, with the reason Claude gets."""


def typed_lines(text: str) -> list[str]:
    """The lines to type. Pressed as keys, a "\\r" would be a plain Enter (it sends in a chat app) and
    a tab would jump to the next button."""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").split("\n")


def parse_keys(text: str) -> tuple[list[str], str]:
    """ "ctrl+Return" -> (["ctrl"], "enter"). The Windows key is never pressed."""
    names = [KEY_NAMES.get(name, name) for name in
             (part.strip().lower().replace("_", "") for part in re.split(r"\+(?=.)", text))]
    *held, last = names
    if WINDOWS_KEY & set(names):
        raise HandsOff("I never press the Windows key.")
    if any(name not in MODIFIERS for name in held) or not (last in KEYS or len(last) == 1):
        raise HandsOff(f"I don't know the keys {text!r}.")
    if "ctrl" in held and last.isdigit():
        raise HandsOff("Ctrl with a digit is one of Jarvis's own shortcuts: I never press it.")
    return held, last


def modifiers(text: str | None) -> list[str]:
    if not text:
        return []
    names = [part.strip().lower() for part in text.split("+")]
    if WINDOWS_KEY & set(names):
        raise HandsOff("I never press the Windows key.")
    if any(name not in MODIFIERS for name in names):
        raise HandsOff(f"I don't know the modifier keys {text!r}.")
    return names


class Computer:
    """The worker's hands, on for one job after the user's yes. ask(question) gets the user's
    yes for one risky action (True) or not (False); on_stop(reason) is told when the user takes
    over."""

    def __init__(self, desktop, ask, on_stop):
        self.desktop = desktop
        self.ask = ask
        self.on_stop = on_stop
        self.last_pointer = None
        self.until = 0.0
        self.stopped = ""
        self.expected = (0, 0)
        self.last_input = 0
        self.acting = False
        self.quiet_until = 0.0
        self.watcher: asyncio.Task | None = None
        # Live mode: talking changes the job instead of ending it.
        self.steerable = False
        self.talking = False
        self.talk_began = float("-inf")
        self.new_words: Callable[[], bool] = lambda: False  # said while an action was waiting
        self.ctrl_since = self.ctrl_up = 0.0
        self.beside = None  # beside.Beside: the user keeps their mouse
        self.on_wait = None  # told why the hands wait for the user ("covered", "paused")

    @property
    def active(self) -> bool:
        return time.monotonic() < self.until and not self.stopped

    async def grant(self):
        """The user said yes: wait until their hand is off the mouse, then watch it. A stop
        meanwhile counts: then the hands never start."""
        self.stopped = ""
        if self.beside:
            await self.beside.begin()
        else:
            await self.wait_until_still()
        await self.remember_where_things_are()
        if self.stopped:
            if self.beside:
                self.beside.end()
            return
        self.until = time.monotonic() + GRANT_SECS
        self.watcher = asyncio.create_task(self.watch())

    async def wait_until_still(self):
        began = still_since = time.monotonic()
        last = await self.call(self.desktop.mouse_position)
        while time.monotonic() - began < STILL_WAIT_SECS:
            await asyncio.sleep(LOOK_EVERY_SECS)
            now = await self.call(self.desktop.mouse_position)
            if now != last:
                last, still_since = now, time.monotonic()
            elif time.monotonic() - still_since >= STILL_SECS:
                return

    async def remember_where_things_are(self):
        """After our own input, so that only the user's input counts as theirs."""
        await asyncio.sleep(SETTLE_SECS)
        self.expected = await self.call(self.desktop.mouse_position)
        self.last_input = await self.call(self.desktop.last_input)

    @asynccontextmanager
    async def our_own_input(self):
        """Mouse and keyboard input in here is Jarvis's, not the user taking over."""
        self.acting, windows = True, 0
        try:
            if self.beside:
                windows = await self.beside.before_our_own()
            yield
        finally:
            try:
                await self.remember_where_things_are()
                if self.beside:
                    await self.beside.after_our_own(windows)
            finally:
                self.acting = False

    def heard(self):
        """The user talked to Jarvis: they're back. Not their answer to our own question."""
        if self.active and time.monotonic() > self.quiet_until:
            self.stop("You talked to Jarvis.")

    def voice(self, status: str):
        """The voice engine's status. The hands rest from the first word until the words have
        reached the job (words_are_in), or it turns out that they weren't for it."""
        if status == "listening":
            self.talking, self.talk_began = True, time.monotonic()
        elif status != "thinking":
            self.talking = False

    def words_are_in(self):
        self.talking = False

    @property
    def resting(self) -> bool:
        """The user is talking, or holds Ctrl (our click would become a Ctrl+click), or needs the
        window Jarvis works in."""
        if self.active and self.beside and self.beside.busy:
            return True
        lately = time.monotonic() - self.talk_began < LONGEST_TALK_SECS
        return self.active and self.steerable and bool(self.ctrl_since or (self.talking and lately))

    def waiting_for(self, action: str = "") -> str:
        return self.beside.waiting_for(action) if self.active and self.beside else ""

    def must_wait(self, action: str) -> bool:
        return self.resting or bool(self.waiting_for(action))

    async def rest(self, action: str = ""):
        shown = ""
        while self.must_wait(action):
            why = self.waiting_for(action)
            if why and why != shown and self.on_wait:
                shown = why
                await self.on_wait(why)
            await asyncio.sleep(LOOK_EVERY_SECS)

    async def ctrl_is_for_talking(self) -> bool:
        """Whether the newest input may be the talk key (Ctrl+1), which isn't taking over. Known
        once Ctrl is up again: if nobody listened meanwhile, it was another shortcut."""
        down = await self.call(self.desktop.ctrl_down)
        now = time.monotonic()
        if self.acting or not (down or self.ctrl_since):
            return self.acting
        self.last_input = await self.call(self.desktop.last_input)
        if down:
            self.ctrl_since, self.ctrl_up = self.ctrl_since or now, 0.0
            return True
        self.ctrl_up = self.ctrl_up or now
        if now - self.ctrl_up >= TALK_KEY_SECS:
            talked = self.talk_began > self.ctrl_since - 1
            self.ctrl_since = self.ctrl_up = 0.0
            if not talked and not self.beside:
                self.stop("You used the keyboard or the mouse.")
        return True

    async def ask_user(self, question: str) -> bool:
        """The user's yes for one action. Their answer (voice or a click on the yes card) is
        input of theirs, so it doesn't count as taking over; their hand must rest again after."""
        self.quiet_until = float("inf")
        if self.beside:
            await self.beside.give_back()
        try:
            yes = await self.ask(question)
        finally:
            self.quiet_until = time.monotonic() + HEARD_AFTER_ASKING_SECS
        if self.beside:
            await self.beside.notice(asked=True)
        elif yes:
            await self.wait_until_still()
        return yes

    def stop(self, reason: str, tell: bool = True):
        """Hands off for the rest of the job."""
        was_active = self.active
        self.until = 0.0
        self.stopped = self.stopped or reason
        if self.watcher and self.watcher is not asyncio.current_task():
            self.watcher.cancel()
        if self.beside:
            self.beside.end()
        if was_active and tell:
            self.on_stop(reason)

    def end(self):
        """The job is over: hands off, nothing to tell."""
        self.stop("The job is over.", tell=False)
        self.stopped = ""

    async def watch(self):
        """The user takes over by moving the mouse or pressing Esc. When they keep their mouse,
        only Esc does."""
        while self.active:
            await asyncio.sleep(LOOK_EVERY_SECS)
            if self.acting:
                continue
            if await self.call(self.desktop.esc_down):
                self.stop("You pressed Esc.")
                continue
            if self.beside:
                try:
                    await self.beside.notice()
                    await self.ctrl_is_for_talking()
                except Exception:  # noqa: BLE001  (without this watch nobody would see Esc)
                    self.stop("Windows didn't say which window is yours.")
                continue
            x, y = await self.call(self.desktop.mouse_position)
            if self.acting:
                continue
            if abs(x - self.expected[0]) + abs(y - self.expected[1]) > MOUSE_MOVED_PIXELS:
                self.stop("You moved the mouse.")
            elif self.steerable and await self.ctrl_is_for_talking():
                continue
            else:
                newest = await self.call(self.desktop.last_input)
                if not self.acting and newest != self.last_input:
                    self.stop("You used the keyboard or the mouse.")
        if not self.stopped and self.until:
            self.stop("Half an hour is up.")

    @staticmethod
    async def call(function, *args):
        return await asyncio.to_thread(function, *args)

    async def run(self, name: str, args: dict) -> tuple[list | str, bool]:
        """One toolset action: (content for the tool_result, is_error)."""
        if self.active and self.beside:
            await self.beside.notice()
        if self.must_wait(name):
            await self.rest(name)
            if self.new_words():
                return "Not done: the user said something new meanwhile.", True
        if not self.active:
            reason = (f"You may not use the computer any more: {self.stopped} Don't try again; "
                      "finish what you can without it and say what is left."
                      if self.stopped else
                      "You may not use the computer yet: call use_computer first.")
            return reason, True
        if self.beside and self.beside.changed and name not in LOOKING:
            return WAS_HERE, True
        self.last_pointer = None
        handler = getattr(self, f"do_{name}", None)
        if not handler:
            return f"{name} is not available.", True
        try:
            async with self.our_own_input():
                content = await handler(args)
        except HandsOff as refused:
            return str(refused), True
        except Exception as error:  # noqa: BLE001  (Windows said no; Claude can try another way)
            return f"That didn't work: {error}", True
        if not self.active:
            return f"Stopped: {self.stopped}", True
        return content, False

    def scale(self) -> float:
        width, height = self.desktop.screen_size()
        return min(1.0, LONG_EDGE / max(width, height))

    def real(self, point) -> tuple[int, int]:
        """Screenshot pixels -> real screen pixels, checked to be on the main screen."""
        if not isinstance(point, list | tuple) or len(point) != 2:
            raise HandsOff("A coordinate is [x, y].")
        scale = self.scale()
        width, height = self.desktop.screen_size()
        x, y = round(point[0] / scale), round(point[1] / scale)
        if not (0 <= x < width and 0 <= y < height):
            raise HandsOff("That point is outside the screen.")
        return x, y

    async def check_place(self, x: int, y: int):
        program = await self.call(self.desktop.program_at, x, y)
        if program in NEVER_PROGRAMS:
            raise HandsOff(f"I never use {program or 'that window'} with your mouse and keyboard.")

    async def check_front(self):
        program = await self.call(self.desktop.foreground_program)
        if program in NEVER_PROGRAMS:
            raise HandsOff(f"I never type into {program}.")
        return program

    async def still_in_front(self, program: str):
        """After a yes to keys: they go to the app in front, which may be another one by now."""
        if self.beside:
            await self.beside.take_keyboard()
        if await self.check_front() != program:
            raise HandsOff(CHANGED_MEANWHILE)

    def aim(self, name: str, args: dict) -> tuple[int, int] | None:
        """Where on the real screen an action is about to happen, only to show it."""
        place = args.get("start_coordinate") or args.get("coordinate")
        try:
            return self.real(place) if name in POINTED and place is not None else None
        except (HandsOff, TypeError, ValueError):
            return None

    async def picture(self, region=None) -> list:
        if self.beside and not region:
            await self.beside.about_to_look()
        image = await self.call(self.desktop.screenshot)
        if self.beside and not region:
            self.beside.saw(image)
        if region:
            left, top = self.real(region[:2])
            right, bottom = self.real(region[2:])
            if right <= left or bottom <= top:
                raise HandsOff("region is [x0, y0, x1, y1] with x1 > x0 and y1 > y0.")
            image = image.crop((left, top, right, bottom))
            fit = min(1.0, LONG_EDGE / max(image.size))
        else:
            fit = self.scale()
        if fit < 1:
            image = image.resize((round(image.width * fit), round(image.height * fit)))
        data = io.BytesIO()
        image.convert("RGB").save(data, "PNG")
        return [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                             "data": base64.b64encode(data.getvalue()).decode()}}]

    async def glance(self):
        """The screen small and grey, only to see whether it changed."""
        image = await self.call(self.desktop.screenshot)
        return image.reduce(GLANCE_SHRINK).convert("L")

    async def look(self) -> list:
        """What live mode shows Claude after each turn: the screen, and the names and places of
        the controls in the window in front."""
        program = await self.working_program()
        if program in NEVER_PROGRAMS - {"jarvis"}:
            return [{"type": "text", "text": f"The window in front ({program}) is one I never "
                                             "look at. Stop and say so."}]
        picture, names = await asyncio.gather(self.picture(), self.control_names())
        if self.beside and self.beside.theirs:
            names += f"\n{self.beside.black_window}"
        return [*picture, {"type": "text", "text": names}]

    async def working_program(self) -> str:
        """The app in front, or Jarvis's own window's while the user works in another one."""
        if self.beside:
            await self.beside.notice()
            if self.beside.theirs and self.beside.window:
                return await self.call(self.desktop.program_of, self.beside.window)
        return await self.call(self.desktop.foreground_program)

    async def control_names(self) -> str:
        """ "Save [640, 410]" for each control, in the screenshot's pixels."""
        try:
            controls = await asyncio.wait_for(self.call(self.desktop.controls), CONTROLS_WAIT_SECS)
        except Exception:  # noqa: BLE001  (a slow app, or one that takes no part: the picture is enough)
            controls = []
        scale, lines = self.scale(), []
        width, height = self.desktop.screen_size()
        for name, x, y in controls:
            # A page can't pass its own words off as the user's (<user_update>).
            name = " ".join(name.replace("<", "(").split())[:60]
            line = f"{name} [{round(x * scale)}, {round(y * scale)}]"
            if name and 0 <= x < width and 0 <= y < height and line not in lines:
                lines.append(line)
        if not lines:
            return "Controls: this window doesn't name them."
        return "Controls:\n" + "\n".join(lines[:MOST_CONTROLS])

    async def do_screenshot(self, args: dict):
        if await self.working_program() in NEVER_PROGRAMS - {"jarvis"}:
            raise HandsOff("The window in front is one I never look at (a terminal, password "
                           "manager or security window).")
        return await self.picture()

    async def do_zoom(self, args: dict):
        region = args.get("region")
        if not isinstance(region, list | tuple) or len(region) != 4:
            raise HandsOff("region is [x0, y0, x1, y1].")
        return await self.picture(region)

    async def do_cursor_position(self, args: dict):
        x, y = await self.pointer_place()
        scale = self.scale()
        return f"[{round(x * scale)}, {round(y * scale)}]"

    async def pointer_place(self) -> tuple[int, int]:
        """Where Claude left the pointer: not the user's real one while they keep it."""
        if self.beside and self.beside.place:
            return self.beside.place
        return await self.call(self.desktop.mouse_position)

    async def check_shared(self, x: int, y: int):
        """While the user works too: the place is still what Claude saw."""
        if self.beside:
            await self.beside.check(x, y)
            self.beside.place = (x, y)

    async def do_mouse_move(self, args: dict):
        point = self.real(args.get("coordinate"))
        await self.check_shared(*point)
        await self.call(self.desktop.move, *point)
        self.last_pointer = ("move", point)
        return "OK"

    async def click(self, args: dict, button: str, count: int):
        if args.get("coordinate") is not None:
            x, y = self.real(args["coordinate"])
        else:
            x, y = await self.pointer_place()
        held = modifiers(args.get("text"))
        await self.check_place(x, y)
        await self.check_shared(x, y)
        names = await self.names_there(x, y, button)
        name = names[0]
        if count >= 2 and PROGRAM_FILE.search(" ".join(names)):
            raise HandsOff(f"“{name}” looks like a program or script: I never open those.")
        question = ""
        if button == "left" and (risky := next(filter(RISKY.search, names), "")):
            question = f"click “{risky}”"
        elif count >= 2 and await self.call(self.desktop.program_at, x, y) == "explorer":
            question = f"open “{name or 'this item'}” in File Explorer"
        if question:
            if not await self.ask_user(question):
                raise HandsOff(f"The user didn't say yes to: {question}. It didn't happen. Don't "
                               "try it again.")
            await self.check_place(x, y)
            await self.check_shared(x, y)
            if await self.names_there(x, y, button) != names:
                raise HandsOff(CHANGED_MEANWHILE)
        without_mouse = self.beside and (button, count, held) == ("left", 1, [])
        if not (without_mouse and await self.beside.press(x, y, name)):
            await self.call(self.desktop.click, x, y, button, count, held)
        self.last_pointer = ("click", (x, y))
        return "OK"

    async def names_there(self, x: int, y: int, button: str) -> list[str]:
        """The control's name; for a left click on the picture or the words in a button, the
        button's own name first."""
        names = [await self.call(self.desktop.control_name, x, y)]
        if button == "left" and (name := await self.call(self.desktop.button_name, x, y)):
            names.insert(0, name)
        return names

    async def do_left_click(self, args: dict):
        return await self.click(args, "left", 1)

    async def do_right_click(self, args: dict):
        return await self.click(args, "right", 1)

    async def do_middle_click(self, args: dict):
        return await self.click(args, "middle", 1)

    async def do_double_click(self, args: dict):
        return await self.click(args, "left", 2)

    async def do_triple_click(self, args: dict):
        return await self.click(args, "left", 3)

    async def do_left_click_drag(self, args: dict):
        start, end = self.real(args.get("start_coordinate")), self.real(args.get("coordinate"))
        held = modifiers(args.get("text"))
        for point in (start, end):
            await self.check_place(*point)
            await self.check_shared(*point)
        target = await self.call(self.desktop.control_name, *end)
        if RISKY.search(target) and not await self.ask_user(f"drag something onto “{target}”"):
            raise HandsOff(f"The user didn't say yes to dragging onto “{target}”.")
        await self.call(self.desktop.drag, start, end, held)
        return "OK"

    async def do_scroll(self, args: dict):
        direction = args.get("scroll_direction")
        if direction not in ("up", "down", "left", "right"):
            raise HandsOff("scroll_direction is up, down, left or right.")
        amount = max(1, min(int(args.get("scroll_amount") or 3), MOST_SCROLL))
        if args.get("coordinate") is not None:
            x, y = self.real(args["coordinate"])
        else:
            x, y = await self.pointer_place()
        await self.check_place(x, y)
        await self.check_shared(x, y)
        await self.call(self.desktop.scroll, x, y, direction, amount, modifiers(args.get("text")))
        return "OK"

    async def check_focused_button(self, kind: str, name: str):
        """Space and Shift+Enter press the button that has the focus, like a click on it."""
        name = name.strip()
        if kind == "other" and RISKY.search(name) and not await self.ask_user(f"press “{name}”"):
            raise HandsOff(f"The user didn't say yes to pressing “{name}”. Don't try it again.")

    async def do_type(self, args: dict):
        text = str(args.get("text", ""))
        if self.beside:
            await self.beside.take_keyboard()
        await self.check_front()
        kind, field = await self.call(self.desktop.focused_field)
        if kind == "password":
            raise HandsOff("I never type into password fields. The user has to do that part.")
        if CARD_NUMBER.search(text):
            raise HandsOff("That looks like a card number: I never type those.")
        if " " in text or "\n" in text:
            await self.check_focused_button(kind, field)
        await self.call(self.desktop.type_text, text)
        return "OK"

    async def do_key(self, args: dict):
        held, last = parse_keys(str(args.get("text", "")))
        repeat = max(1, min(int(args.get("repeat") or 1), 100))
        if self.beside:
            await self.beside.take_keyboard()
        program = await self.check_front()
        combo = (*sorted(held), last)
        if combo in ASK_FIRST_KEYS:
            if not await self.ask_user(ASK_FIRST_KEYS[combo]):
                raise HandsOff("The user didn't say yes, so the keys weren't pressed.")
            await self.still_in_front(program)
        if last in ("enter", "space", " "):
            kind, field = await self.call(self.desktop.focused_field)
        if last in ("space", " ") or (last == "enter" and held == ["shift"]):
            await self.check_focused_button(kind, field)
        elif last == "enter":
            if kind == "password":
                raise HandsOff("I never press Enter in a password field.")
            new_line = kind == "text" and program in EDITORS
            searching = kind == "text" and program != "explorer" and SEARCH_FIELD.search(field)
            question = (f"press Enter in {program or 'the app in front'} (it may send, open or "
                        "confirm something)")
            if CHAT_APPS.search(program):
                question = "press Enter, which sends the message to the chat that is open now"
            if not (new_line or searching):
                if not await self.ask_user(question):
                    raise HandsOff("The user didn't say yes to Enter. Click a clearly named button "
                                   "instead, or say what is left.")
                await self.still_in_front(program)
        await self.call(self.desktop.press, held, last, repeat)
        return "OK"

    async def do_wait(self, args: dict):
        until = time.monotonic() + max(0.0, min(float(args.get("duration") or 1), LONGEST_WAIT_SECS))
        while time.monotonic() < until:
            self.acting = False
            if self.beside:
                self.beside.acting = False
            await asyncio.sleep(LOOK_EVERY_SECS)
            if not self.active:
                break
        self.acting = True
        return "OK"


class WindowsDesktop:
    """The real main screen, mouse and keyboard. Every method blocks; Computer runs them in a
    thread."""

    def __init__(self):
        from plugins.protocols import hands

        self.hands = hands

    def screen_size(self) -> tuple[int, int]:
        with self.hands.real_pixels():
            return (ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1))

    def screenshot(self):
        width, height = self.screen_size()
        with self.hands.real_pixels():
            return grab(bbox=(0, 0, width, height))

    def mouse_position(self) -> tuple[int, int]:
        return self.hands.mouse_position()

    def esc_down(self) -> bool:
        return self.hands.is_down(self.hands.VK_ESCAPE)

    def ctrl_down(self) -> bool:
        return self.hands.is_down(self.hands.VK_CONTROL)

    def pressed(self) -> str:
        """Guide mode: "esc", "enter" or "click" when the user pressed it since the last call."""
        keys = {"esc": 0x1B, "enter": 0x0D, "click": 0x01}
        state = ctypes.windll.user32.GetAsyncKeyState
        done = [name for name, key in keys.items() if state(key) & 0x8001]
        return done[0] if done else ""

    def last_input(self) -> int:
        """When Windows last got a key press or mouse move, in its own clock."""
        class LastInput(ctypes.Structure):
            _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]

        info = LastInput(ctypes.sizeof(LastInput), 0)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
        return info.time

    def program_of(self, window: int) -> str:
        from plugins.system.plugin import program_name

        process = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(window, ctypes.byref(process))
        if process.value == os.getpid():
            return "jarvis"
        return program_name(ctypes.windll.kernel32, process.value)

    def program_at(self, x: int, y: int) -> str:
        with self.hands.real_pixels():
            return self.program_of(self.hands.window_at(x, y))

    def foreground_program(self) -> str:
        return self.program_of(ctypes.windll.user32.GetForegroundWindow())

    def control_name(self, x: int, y: int) -> str:
        return self.hands.name_at(x, y)

    def button_element(self, x: int, y: int):
        """(the button there, UI Automation's module). The element Windows finds first may be the
        words or the icon in it."""
        automation, module = self.hands.accessibility()
        element = automation.ElementFromPoint(module.tagPOINT(x, y))
        for _ in range(MOST_PARTS):
            if not element or element.CurrentControlType not in PARTS_OF_BUTTONS:
                break
            element = automation.ControlViewWalker.GetParentElement(element)
        if element and element.CurrentControlType in PRESSABLE:
            return element, module
        return None, module

    def button_name(self, x: int, y: int) -> str:
        try:
            with self.hands.real_pixels():
                element, _ = self.button_element(x, y)
                if not element:
                    return ""
                return self.hands.short(element.CurrentName or risk_in_type(element.CurrentClassName or ""))
        except Exception:  # noqa: BLE001  (many apps don't take part)
            return ""

    def working_window(self) -> int:
        return ctypes.windll.user32.GetForegroundWindow()

    def controls(self) -> list[tuple[str, int, int]]:
        """Name and middle of everything clickable in the window in front, in one question to
        Windows (asking for each control by itself takes seconds). Rows of lists come last."""
        with self.hands.real_pixels():
            automation, _ = self.hands.accessibility()
            kinds = automation.CreatePropertyCondition(KIND, CLICKABLE[0])
            for kind in CLICKABLE[1:]:
                kinds = automation.CreateOrCondition(
                    kinds, automation.CreatePropertyCondition(KIND, kind))
            wanted = automation.CreateAndCondition(
                kinds, automation.CreatePropertyCondition(OFFSCREEN, False))
            answer = automation.CreateCacheRequest()
            for part in (NAME, BOUNDS, KIND):
                answer.AddProperty(part)
            window = automation.ElementFromHandle(self.working_window())
            found = window.FindAllBuildCache(self.hands.INSIDE_IT, wanted, answer)
            controls, rows = [], []
            for number in range(found.Length):
                element = found.GetElement(number)
                area = element.CachedBoundingRectangle
                if area.right > area.left and area.bottom > area.top:
                    kind = rows if element.CachedControlType in ROWS else controls
                    kind.append((element.CachedName or "", (area.left + area.right) // 2,
                                 (area.top + area.bottom) // 2))
            return controls + rows

    def focused_field(self) -> tuple[str, str]:
        """("password" | "text" | "other" | "unknown", the field's name). "text" is a place to
        write in (an edit box or a document), not a button that has the focus."""
        hands = self.hands
        try:
            element = hands.accessibility()[0].GetFocusedElement()
            name = f"{element.CurrentName or ''} {element.CurrentAutomationId or ''}"
            if element.CurrentIsPassword:
                return "password", name
            writing = element.CurrentControlType in {hands.EDIT, hands.DOCUMENT, hands.COMBO_BOX}
            return ("text" if writing else "other"), name
        except Exception:  # noqa: BLE001
            return "unknown", ""

    def keys(self):
        from pynput import keyboard

        return keyboard

    def held(self, names: list[str]):
        keyboard = self.keys()
        keys = {"ctrl": keyboard.Key.ctrl, "shift": keyboard.Key.shift, "alt": keyboard.Key.alt}
        return keyboard.Controller().pressed(*[keys[name] for name in names])

    def move(self, x: int, y: int):
        with self.hands.real_pixels():
            ctypes.windll.user32.SetCursorPos(x, y)

    def click(self, x: int, y: int, button: str, count: int, held: list[str]):
        down, up = MOUSE_BUTTONS[button]
        self.hands.wait_for_free_keys()
        with self.held(held):
            self.move(x, y)
            time.sleep(0.06)
            for _ in range(count):
                ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
                ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)
                time.sleep(0.03)

    def drag(self, start: tuple[int, int], end: tuple[int, int], held: list[str]):
        down, up = MOUSE_BUTTONS["left"]
        with self.held(held):
            self.move(*start)
            time.sleep(0.06)
            ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
            for step in range(1, 11):
                self.move(start[0] + (end[0] - start[0]) * step // 10,
                          start[1] + (end[1] - start[1]) * step // 10)
                time.sleep(0.02)
            ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)

    def scroll(self, x: int, y: int, direction: str, amount: int, held: list[str]):
        flag = WHEEL if direction in ("up", "down") else HORIZONTAL_WHEEL
        sign = 1 if direction in ("up", "right") else -1
        with self.held(held):
            self.move(x, y)
            ctypes.windll.user32.mouse_event(flag, 0, 0, sign * WHEEL_STEP * amount, 0)

    def check_typing(self):
        """Nothing here: the user's hands are off (see SharedDesktop)."""

    def type_text(self, text: str):
        """A little slower than pynput's own typing, which some apps can't keep up with. A line
        break is Shift+Enter: plain Enter would send the message in a chat app. It stops when
        the user holds Ctrl (to talk): with Ctrl, a letter or Enter means something else."""
        self.hands.wait_for_free_keys()
        keyboard = self.keys()
        keys = keyboard.Controller()
        for number, line in enumerate(typed_lines(text)):
            if number:
                with keys.pressed(keyboard.Key.shift):
                    keys.tap(keyboard.Key.enter)
                time.sleep(LINE_SECS)
            for character in line:
                self.check_typing()
                if self.ctrl_down():
                    raise HandsOff("The user held Ctrl, so only a part was typed. Look at what "
                                   "is there before you type the rest.")
                keys.type(character)
                time.sleep(CHARACTER_SECS)

    def press(self, held: list[str], last: str, repeat: int):
        self.hands.wait_for_free_keys()
        keyboard = self.keys()
        key = self.hands.KEYS.get(last, last)
        with self.held(held):
            for _ in range(repeat):
                keyboard.Controller().tap(key)

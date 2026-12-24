"""Live mode beside the user: Jarvis works in one window while they go on using their mouse.

Windows has one mouse pointer and one keyboard, so both are only borrowed (the idea is Opensky's,
github.com/saadkamal/opensky, MIT; the code is ours):
- a button is pressed through Windows' accessibility, without the mouse, when the app allows it.
  Any other click borrows the pointer for less than a tenth of a second and puts it back,
- typing waits until the user's own keys are quiet, goes only into Jarvis's window, and stops at
  their first key or click. Then their window gets the keyboard back.

Beside keeps apart which window is Jarvis's and which is the user's. The user's one is black in the
pictures Claude gets, and nothing is ever clicked or typed there. When it covers Jarvis's window, or
the user does something in Jarvis's window, the hands wait and look again. SharedDesktop does the
Windows work. It is told when a key was pressed, never which one."""
import asyncio
import ctypes
import time
from contextlib import contextmanager

from plugins.screen.private_windows import SEE_THROUGH, grab, visible_windows
from plugins.tasks.computer import (
    GLANCE_SHRINK,
    MOUSE_BUTTONS,
    NEVER_PROGRAMS,
    POINTED,
    HandsOff,
    WindowsDesktop,
    same_glance,
)

QUIET_SECS = 1.5  # without a key of the user before Jarvis types
WINDOWS_EVERY_SECS = 0.3
MOST_COVERED = 0.1  # of Jarvis's window
AROUND = 4  # glance pixels round a place that must look the same as when Claude saw it
POINTER_REST_SECS, WHEEL_REST_SECS, AFTER_SECS = 0.03, 0.1, 0.03
FARTHEST_HAND = 200  # pixels a hand moves in that time; more is an old position
WHOLE_APP = 3  # GA_ROOTOWNER: a dialog belongs to the window that opened it
BUTTON = 50000
INVOKE, TOGGLE = 10000, 10015
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}  # desktop and taskbar

LOOKS_DIFFERENT = "Not done: that place looks different by now. Look at the new screenshot."
IS_THEIRS = "The user is working in that window: I leave it alone. Use another one, or say what is left."
IN_USE = "Not done: the user is using the mouse or the keyboard right now. Try again."
NOT_IN_FRONT = "My window didn't get the keyboard, so nothing was typed. Look at the new screenshot."
CUT_OFF = ("The user pressed something, so only a part was typed. Look at what is there before you "
           "type the rest.")
BLACK_WINDOW = ("The user is working in another window meanwhile. It is black in the screenshot and "
                "not yours to use.")


def window_in(windows: list, x: int, y: int):
    """(handle, box) of the window at a place; windows are the one in front first."""
    return next(((handle, box) for handle, box in windows
                 if box[0] <= x < box[2] and box[1] <= y < box[3]), None)


def size(box) -> int:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def share_covered(windows: list, mine: int, theirs: int) -> float:
    """How much of Jarvis's window is under the user's one, 0 to 1."""
    place = max((number for number, (handle, _) in enumerate(windows) if handle == mine),
                key=lambda number: size(windows[number][1]), default=None)
    if place is None or not size(windows[place][1]):
        return 0.0
    left, top, right, bottom = windows[place][1]
    return max((size((max(left, box[0]), max(top, box[1]), min(right, box[2]), min(bottom, box[3])))
                for handle, box in windows[:place] if handle == theirs), default=0
               ) / size(windows[place][1])


def back_home(home, target, now) -> tuple[int, int]:
    """Where the borrowed pointer goes: where it was, plus what the user's hand moved meanwhile."""
    hand = now[0] - target[0], now[1] - target[1]
    if tuple(now) == tuple(home) or abs(hand[0]) + abs(hand[1]) > FARTHEST_HAND:
        hand = 0, 0
    return home[0] + hand[0], home[1] + hand[1]


class Beside:
    """Whose window is whose. notice() is called about 20 times a second."""
    black_window = BLACK_WINDOW

    def __init__(self, desktop):
        self.desktop = desktop
        self.window = self.theirs = 0  # Jarvis's window and the user's, when that is another one
        self.covered = False
        self.changed = False  # the user did something in Jarvis's window since the last look
        self.moved = False  # the user did anything at all since then
        self.holding = False  # a mouse button is down
        self.acting = False  # Jarvis is doing something: windows that come to the front are its own
        self.pressed_at = self.acted_at = self.windows_at = float("-inf")
        self.last_input = 0
        self.place = None  # where Jarvis's own pointer is
        self.pressed_button = None  # pressed without the mouse; if it did nothing, the mouse comes
        self.seen, self.seen_windows = None, []  # the screen as Claude saw it
        self.noticing = asyncio.Lock()

    @staticmethod
    async def call(function, *args):
        return await asyncio.to_thread(function, *args)

    async def begin(self):
        await self.call(self.desktop.listen)
        self.last_input = await self.call(self.desktop.last_input)
        await self.call(self.desktop.buttons)
        self.acted_at = time.monotonic()
        await self.adopt()

    async def adopt(self):
        """The window in front is the one Jarvis works in now (an app it just opened)."""
        front = await self.call(self.desktop.front_window)
        if front and await self.call(self.desktop.program_of, front) not in NEVER_PROGRAMS:
            self.belongs(front, 0)

    def belongs(self, window: int, theirs: int):
        self.window, self.theirs = window, theirs
        self.desktop.window, self.desktop.theirs = window, theirs
        self.windows_at = float("-inf")

    async def notice(self, asked=False):
        """What the user did since the last time. asked: they just answered a question, so a new
        window in front is theirs, but the answer itself changed nothing."""
        async with self.noticing:
            if self.acting and not asked:
                return
            # First the window, then the buttons: a click in between can't be missed.
            front = await self.call(self.desktop.front_window)
            now = time.monotonic()
            clicked, self.holding = await self.call(self.desktop.buttons)
            newest = await self.call(self.desktop.last_input)
            if newest != self.last_input:
                self.last_input, self.moved = newest, True
            keys = self.desktop.last_key
            pressed = clicked or keys > self.pressed_at
            if clicked or asked:
                self.pressed_at = now
            self.pressed_at = max(self.pressed_at, keys)
            await self.whose_window(front, pressed and not asked)
            if self.theirs and now - self.windows_at >= WINDOWS_EVERY_SECS:
                self.windows_at = now
                windows = await self.call(self.desktop.windows)
                if not await self.call(self.desktop.is_open, self.theirs):
                    self.belongs(self.window, 0)
                self.covered = share_covered(windows, self.window, self.theirs) > MOST_COVERED
            elif not self.theirs:
                self.covered = False

    async def whose_window(self, front: int, pressed: bool):
        """A window that came to the front came from whoever did something last."""
        if front and front == self.window:
            self.changed = self.changed or pressed
            if self.theirs and self.pressed_at >= self.acted_at:
                self.belongs(self.window, 0)
        elif front and front != self.theirs:
            never = await self.call(self.desktop.program_of, front) in NEVER_PROGRAMS
            if never or self.pressed_at >= self.acted_at:
                self.belongs(self.window, front)
            else:
                self.belongs(front, 0)
                self.changed = self.changed or self.moved

    @property
    def busy(self) -> bool:
        """The hands wait: the user's window is over Jarvis's, or they are doing something in it."""
        return self.covered or (self.changed and self.typed_lately)

    @property
    def typed_lately(self) -> bool:
        return time.monotonic() - self.pressed_at < QUIET_SECS

    def waiting_for(self, action: str) -> str:
        """Why the hands wait, for the bar on the screen, or ""."""
        if self.covered:
            return "covered"
        return "paused" if self.busy or self.in_use(action) else ""

    def in_use(self, action: str) -> bool:
        """Whether the user needs the mouse or the keyboard that this action would borrow."""
        return (action in POINTED and self.holding) or (action in ("type", "key") and self.typed_lately)

    async def about_to_look(self):
        await self.notice()
        self.changed = self.moved = False
        self.seen_windows = await self.call(self.desktop.windows)

    def saw(self, image):
        self.seen = image.reduce(GLANCE_SHRINK).convert("L")

    async def check(self, x: int, y: int):
        """The place must still be what Claude saw, and not in the user's window."""
        if self.theirs and await self.call(self.desktop.window_at, x, y) == self.theirs:
            raise HandsOff(IS_THEIRS)
        if self.seen is None:
            return
        here = window_in(await self.call(self.desktop.windows), x, y)
        if here != window_in(self.seen_windows, x, y):
            raise HandsOff(LOOKS_DIFFERENT)
        if self.moved:
            column, row = x // GLANCE_SHRINK, y // GLANCE_SHRINK
            around = (column - AROUND, row - AROUND, column + AROUND + 1, row + AROUND + 1)
            image = await self.call(self.desktop.screenshot)
            now = image.reduce(GLANCE_SHRINK).convert("L")
            if not same_glance(self.seen.crop(around), now.crop(around)):
                raise HandsOff(LOOKS_DIFFERENT)

    async def press(self, x: int, y: int, name: str) -> bool:
        """Press the button there without the mouse. False when it has to be a click: the app
        doesn't allow it, or Claude wants the same button again because nothing happened."""
        again = self.pressed_button == (x, y)
        self.pressed_button = None
        if again or not await self.call(self.desktop.press_button, x, y, name):
            return False
        self.pressed_button = (x, y)
        return True

    async def take_keyboard(self):
        """Give Jarvis's window the keyboard, right before typing."""
        if time.monotonic() - self.desktop.last_key < QUIET_SECS:
            raise HandsOff(IN_USE)
        if not self.window or not await self.call(self.desktop.bring, self.window):
            raise HandsOff(NOT_IN_FRONT)

    async def give_back(self):
        """The user's window gets the keyboard back."""
        if self.theirs and await self.call(self.desktop.front_window) != self.theirs:
            await self.call(self.desktop.bring, self.theirs)

    async def before_our_own(self) -> int:
        """Before an action: waits for a notice() that is still busy. How many windows there are."""
        async with self.noticing:
            self.acting = True
        return len(await self.call(self.desktop.windows))

    async def after_our_own(self, windows_before: int):
        """After an action: a new window in front came from it, unless the user pressed something
        meanwhile. An open menu closes when its window loses the keyboard, so then the user's
        window has to wait for the next action."""
        async with self.noticing:
            self.acting = False
            front = await self.call(self.desktop.front_window)
            self.acted_at = now = time.monotonic()
            clicked, _ = await self.call(self.desktop.buttons)
            pressed = (self.desktop.disturbed or self.desktop.last_key > self.pressed_at
                       or (clicked and not self.desktop.own_click))
            self.desktop.disturbed = self.desktop.own_click = False
            if pressed:
                self.pressed_at, self.moved = now, True
                await self.whose_window(front, True)
                return
            if front and front not in (self.window, self.theirs) and (
                    await self.call(self.desktop.program_of, front) not in NEVER_PROGRAMS):
                self.belongs(front, self.theirs)
                self.changed = self.changed or self.moved
            if self.theirs and len(await self.call(self.desktop.windows)) <= windows_before:
                await self.give_back()
            self.last_input = await self.call(self.desktop.last_input)

    def end(self):
        self.desktop.stop_listening()


class SharedDesktop(WindowsDesktop):
    """The real screen while the user works on it too."""

    def __init__(self):
        super().__init__()
        self.window = self.theirs = 0
        self.last_key = self.began = float("-inf")
        self.listener = None
        self.own_click = False  # the mouse buttons seen as pressed were ours
        self.disturbed = False  # the user pressed something in the middle of an action

    def listen(self):
        if self.listener:
            return
        self.listener = self.keys().Listener(on_press=self.key_pressed)
        self.listener.start()

    def stop_listening(self):
        if self.listener:
            self.listener.stop()
            self.listener = None

    def key_pressed(self, _key, injected=False):
        """Only the time, never the key. injected: typed by a program, like Jarvis itself."""
        if not injected:
            self.last_key = time.monotonic()

    def buttons(self) -> tuple[bool, bool]:
        """(a mouse button was pressed since the last call, one is down now)"""
        states = [ctypes.windll.user32.GetAsyncKeyState(key) for key in (1, 2, 4)]
        return any(state & 0x8001 for state in states), any(state & 0x8000 for state in states)

    def whole(self, window: int) -> int:
        from ctypes import wintypes

        api = ctypes.windll.user32
        api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        api.GetAncestor.restype = wintypes.HWND
        return api.GetAncestor(window, WHOLE_APP) or window or 0

    def front_window(self) -> int:
        """The app's window with the keyboard. 0 for the desktop and the taskbar: nobody's."""
        window = self.whole(ctypes.windll.user32.GetForegroundWindow())
        kind = ctypes.create_unicode_buffer(64)
        ctypes.windll.user32.GetClassNameW(window, kind, 64)
        return 0 if kind.value in SHELL else window

    def windows(self) -> list[tuple[int, tuple[int, int, int, int]]]:
        return [(self.whole(handle), box) for handle, box, style in visible_windows()
                if not style & SEE_THROUGH]

    def window_at(self, x: int, y: int) -> int:
        with self.hands.real_pixels():
            return self.whole(self.hands.window_at(x, y))

    def is_open(self, window: int) -> bool:
        return bool(ctypes.windll.user32.IsWindowVisible(window))

    def bring(self, window: int) -> bool:
        from plugins.windows.plugin import bring_to_front

        if self.front_window() == window:
            return True
        api = ctypes.windll.user32
        bring_to_front(window if api.IsIconic(window) else api.GetLastActivePopup(window) or window)
        time.sleep(0.1)  # Chrome needs a moment to put the keyboard back in its field
        return self.front_window() == window

    def screenshot(self):
        width, height = self.screen_size()
        with self.hands.real_pixels():
            return grab(bbox=(0, 0, width, height), theirs=self.theirs and self.is_theirs)

    def is_theirs(self, handle: int) -> bool:
        return self.whole(handle) == self.theirs

    def working_window(self) -> int:
        return self.window or super().working_window()

    @contextmanager
    def borrowed(self, x: int, y: int, end=None, rest=POINTER_REST_SECS):
        """The real pointer at a place, then back under the user's hand. Never in the middle of a
        drag of theirs. end: where the action leaves the pointer."""
        home = self.mouse_position()
        self.move(x, y)
        try:
            time.sleep(rest)
            if self.buttons()[1]:
                self.disturbed = True
                raise HandsOff(IN_USE)
            self.move(x, y)
            yield
            time.sleep(AFTER_SECS)
        finally:
            self.move(*back_home(home, end or (x, y), self.mouse_position()))

    def click(self, x: int, y: int, button: str, count: int, held: list[str]):
        down, up = MOUSE_BUTTONS[button]
        self.hands.wait_for_free_keys()
        with self.borrowed(x, y), self.held(held):
            self.own_click = True
            for _ in range(count):
                ctypes.windll.user32.mouse_event(down, 0, 0, 0, 0)
                ctypes.windll.user32.mouse_event(up, 0, 0, 0, 0)

    def drag(self, start: tuple[int, int], end: tuple[int, int], held: list[str]):
        with self.borrowed(*start, end=end):
            self.own_click = True
            super().drag(start, end, held)

    def scroll(self, x: int, y: int, direction: str, amount: int, held: list[str]):
        with self.borrowed(x, y, rest=WHEEL_REST_SECS):
            super().scroll(x, y, direction, amount, held)

    def check_typing(self):
        """Before each letter: still Jarvis's window, and the user pressed nothing since."""
        if self.last_key > self.began or self.buttons()[1] or self.front_window() != self.window:
            self.disturbed = True
            raise HandsOff(CUT_OFF)

    def type_text(self, text: str):
        self.began = time.monotonic()
        super().type_text(text)

    def press(self, held: list[str], last: str, repeat: int):
        self.began = time.monotonic()
        self.check_typing()
        super().press(held, last, repeat)

    def press_button(self, x: int, y: int, name: str) -> bool:
        """Press the button with this name there through Windows' accessibility. True also when the
        app didn't answer in time: it may have worked, so it is never pressed a second time."""
        with self.hands.real_pixels():
            try:
                element, module = self.button_element(x, y)
                if (element is None or element.CurrentControlType != BUTTON
                        or self.hands.short(element.CurrentName or "") != name
                        or not element.CurrentIsEnabled or element.CurrentIsPassword
                        or element.GetCurrentPattern(TOGGLE)):
                    return False
                pattern = element.GetCurrentPattern(INVOKE)
                if not pattern:
                    return False
                button = pattern.QueryInterface(module.IUIAutomationInvokePattern)
            except Exception:  # noqa: BLE001  (many apps don't take part: the mouse can)
                return False
            try:
                button.Invoke()
            except Exception:  # noqa: BLE001, S110  (a dialog it opened may hold up the answer)
                pass
            return True

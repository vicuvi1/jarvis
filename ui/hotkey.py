"""Global hold-to-talk hotkey (Ctrl+1), using pynput."""
from collections.abc import Callable

from pynput import keyboard

CTRL_KEYS = {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}
TALK_KEY_VK = 0x31
KEY_DOWN_MESSAGES = {0x0100, 0x0104}
KEY_UP_MESSAGES = {0x0101, 0x0105}


class HoldHotkey:
    """Calls on_press when Ctrl+1 goes down and on_release when either key comes up.

    Works in any app. Key repeat while holding is ignored. The "1" presses that belong to
    the hotkey are swallowed, so the app you're in doesn't also see Ctrl+1 (which would
    switch to the first tab in a browser). "1" on its own types normally.
    """

    def __init__(self, on_press: Callable, on_release: Callable):
        self.on_press = on_press
        self.on_release = on_release
        self.ctrl_down = False
        self.talk_key_down = False
        self.active = False
        self.listener = keyboard.Listener(
            on_press=self._key_down,
            on_release=self._key_up,
            win32_event_filter=self._filter_talk_key,
        )

    def start(self):
        self.listener.start()

    def stop(self):
        self.listener.stop()

    def _filter_talk_key(self, message: int, data) -> bool:
        """Runs before the normal callbacks, for every key. Handles "1" itself while Ctrl is
        held (or while the hotkey is active), and stops Windows passing it to other apps."""
        if data.vkCode != TALK_KEY_VK:
            return True
        if message in KEY_DOWN_MESSAGES and (self.ctrl_down or self.talk_key_down):
            self.talk_key_down = True
            self._update()
            self.listener.suppress_event()
        elif message in KEY_UP_MESSAGES and self.talk_key_down:
            self.talk_key_down = False
            self._update()
            self.listener.suppress_event()
        return True

    def _key_down(self, key):
        if key in CTRL_KEYS:
            self.ctrl_down = True
            self._update()

    def _key_up(self, key):
        if key in CTRL_KEYS:
            self.ctrl_down = False
            self._update()

    def _update(self):
        pressed = self.ctrl_down and self.talk_key_down
        if pressed and not self.active:
            self.active = True
            self.on_press()
        elif not pressed and self.active:
            self.active = False
            self.on_release()

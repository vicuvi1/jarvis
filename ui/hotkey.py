"""Global hold-to-talk hotkey (Ctrl+Space), using pynput."""
from collections.abc import Callable

from pynput import keyboard

CTRL_KEYS = {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}
VK_SPACE = 0x20
KEY_DOWN_MESSAGES = {0x0100, 0x0104}
KEY_UP_MESSAGES = {0x0101, 0x0105}


class HoldHotkey:
    """Calls on_press when Ctrl+Space goes down and on_release when either key comes up.

    Works in any app. Key repeat while holding is ignored. The Space presses that belong to
    the hotkey are swallowed, so the app you're in doesn't also see Ctrl+Space.
    """

    def __init__(self, on_press: Callable, on_release: Callable):
        self.on_press = on_press
        self.on_release = on_release
        self.ctrl_down = False
        self.space_down = False
        self.hotkey_space = False
        self.active = False
        self.listener = keyboard.Listener(
            on_press=self._key_down,
            on_release=self._key_up,
            win32_event_filter=self._filter_space,
        )

    def start(self):
        self.listener.start()

    def stop(self):
        self.listener.stop()

    def _filter_space(self, message: int, data) -> bool:
        """Runs before the normal callbacks, for every key. Handles Space itself while Ctrl
        is held, and stops Windows from passing it on to other apps."""
        if data.vkCode != VK_SPACE:
            return True
        if message in KEY_DOWN_MESSAGES and (self.ctrl_down or self.hotkey_space):
            self.hotkey_space = True
            self._key_down(keyboard.Key.space)
            self.listener.suppress_event()
        elif message in KEY_UP_MESSAGES and self.hotkey_space:
            self.hotkey_space = False
            self._key_up(keyboard.Key.space)
            self.listener.suppress_event()
        return True

    def _key_down(self, key):
        if key in CTRL_KEYS:
            self.ctrl_down = True
        elif key == keyboard.Key.space:
            self.space_down = True
        if self.ctrl_down and self.space_down and not self.active:
            self.active = True
            self.on_press()

    def _key_up(self, key):
        if key in CTRL_KEYS:
            self.ctrl_down = False
        elif key == keyboard.Key.space:
            self.space_down = False
        if self.active and not (self.ctrl_down and self.space_down):
            self.active = False
            self.on_release()

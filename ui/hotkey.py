"""Global hold-to-talk hotkey (Ctrl+Space by default), using pynput."""
from collections.abc import Callable

from pynput import keyboard

CTRL_KEYS = {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r}


class HoldHotkey:
    """Calls on_press when Ctrl+Space goes down and on_release when either key comes up.

    Works in any app. Key repeat while holding is ignored.
    """

    def __init__(self, on_press: Callable, on_release: Callable):
        self.on_press = on_press
        self.on_release = on_release
        self.ctrl_down = False
        self.space_down = False
        self.active = False
        self.listener = keyboard.Listener(on_press=self._key_down, on_release=self._key_up)

    def start(self):
        self.listener.start()

    def stop(self):
        self.listener.stop()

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

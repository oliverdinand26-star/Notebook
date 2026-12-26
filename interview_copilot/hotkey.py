"""Tastenkuerzel, die auch wirken, wenn Zoom oder Teams im Vordergrund ist (nur Windows)."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable

_MOD_ALT, _MOD_CONTROL, _MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
_WM_HOTKEY = 0x0312


def listen(actions: dict[str, Callable[[], None]], on_failure: Callable[[str], None]) -> None:
    """Meldet Strg+Alt+<Buchstabe> systemweit an, z. B. ``{"F": naechste_frage}``."""

    if sys.platform != "win32":
        return

    def run() -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        letters = list(actions)
        for number, letter in enumerate(letters, start=1):
            if not user32.RegisterHotKey(None, number, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, ord(letter)):
                on_failure(f"Strg+Alt+{letter} ist schon von einem anderen Programm belegt. "
                           "Bitte den Knopf im Fenster benutzen.")
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == _WM_HOTKEY:
                actions[letters[message.wParam - 1]]()

    threading.Thread(target=run, daemon=True).start()

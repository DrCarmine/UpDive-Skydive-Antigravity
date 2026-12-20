"""
Global hotkey & physical-input override guard (Skydive-style safety).

- Ctrl+Alt+Space: toggle Skydive floating bar / live listening.
- Esc (single while AI is acting, or double-tap within 0.6s): instant STOP.
- Physical mouse movement (>55px while AI is executing & not synthetic): instant STOP.
"""

from __future__ import annotations

import math
import time
from typing import Callable

from pynput import keyboard, mouse

from desktop_engine import DesktopEngine


class InputGuard:
    def __init__(
        self,
        engine: DesktopEngine,
        on_stop: Callable[[str], None],
        on_toggle_bar: Callable[[], None],
    ) -> None:
        self._engine = engine
        self._on_stop = on_stop
        self._on_toggle_bar = on_toggle_bar
        self._kb_listener: keyboard.Listener | None = None
        self._mouse_listener: mouse.Listener | None = None
        self._pressed_keys: set[str] = set()
        self._last_esc_time: float = 0.0
        self._last_mouse_pos: tuple[int, int] | None = None
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._kb_listener = keyboard.Listener(
            on_press=self._handle_key_press,
            on_release=self._handle_key_release,
        )
        self._mouse_listener = mouse.Listener(on_move=self._handle_mouse_move)
        self._kb_listener.daemon = True
        self._mouse_listener.daemon = True
        self._kb_listener.start()
        self._mouse_listener.start()

    def stop(self) -> None:
        self._running = False
        if self._kb_listener:
            try:
                self._kb_listener.stop()
            except Exception:
                pass
            self._kb_listener = None
        if self._mouse_listener:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
            self._mouse_listener = None

    @staticmethod
    def _normalize_key(key: keyboard.Key | keyboard.KeyCode | None) -> str:
        if key is None:
            return ""
        if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r, keyboard.Key.ctrl):
            return "ctrl"
        if key in (keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt, keyboard.Key.alt_gr):
            return "alt"
        if key == keyboard.Key.space:
            return "space"
        if key == keyboard.Key.esc:
            return "esc"
        return str(key)

    def _handle_key_press(self, key: keyboard.Key | keyboard.KeyCode | None) -> None:
        name = self._normalize_key(key)
        if not name:
            return
        self._pressed_keys.add(name)

        if name == "esc":
            now = time.monotonic()
            if self._engine.is_acting or (now - self._last_esc_time) <= 0.65:
                self._last_esc_time = 0.0
                self._engine.request_stop()
                self._on_stop("Interrotto tramite tasto Esc")
            else:
                self._last_esc_time = now
            return

        if {"ctrl", "alt", "space"}.issubset(self._pressed_keys):
            self._pressed_keys.discard("space")
            self._on_toggle_bar()

    def _handle_key_release(self, key: keyboard.Key | keyboard.KeyCode | None) -> None:
        name = self._normalize_key(key)
        self._pressed_keys.discard(name)

    def _handle_mouse_move(self, x: int, y: int) -> None:
        now = time.monotonic()
        if self._last_mouse_pos is None:
            self._last_mouse_pos = (x, y)
            return

        px, py = self._last_mouse_pos
        self._last_mouse_pos = (x, y)

        # Ignore synthetic moves performed by Skydive itself
        if now <= self._engine.ai_moving_until:
            return

        if self._engine.is_acting:
            dist = math.hypot(x - px, y - py)
            if dist > 55:
                self._engine.request_stop()
                self._on_stop("Controllo ripreso dal movimento del mouse")

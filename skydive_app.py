"""
Skydive Desktop — Full standalone Skydive-style assistant for Windows.

Combines:
- Full-screen transparent click-through overlay (glowing border, dedicated AI cursor, annotations)
- Draggable floating glassmorphic control bar (voice + text + live waveform + STOP)
- Real-time bidirectional Gemini Live API (16 kHz mic + 1 FPS live screen + 24 kHz native voice)
- Global hotkeys (Ctrl+Alt+Space toggle, Esc instant STOP) & physical mouse override
"""

from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from desktop_engine import DesktopEngine
from input_guard import InputGuard
from live_agent import LiveAgentController
from overlay_ui import FloatingBar, ScreenOverlay, load_config


class _Bridge(QObject):
    """Thread-safe signal bridge from background hooks to Qt GUI thread."""

    cursor_event = Signal(int, int, str)
    stop_triggered = Signal(str)
    toggle_bar_triggered = Signal()


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    config = load_config()
    bridge = _Bridge()

    engine = DesktopEngine(on_cursor_event=lambda x, y, k: bridge.cursor_event.emit(x, y, k))
    overlay = ScreenOverlay()
    bar = FloatingBar(config)
    agent = LiveAgentController(engine, config)
    guard = InputGuard(
        engine=engine,
        on_stop=lambda reason: bridge.stop_triggered.emit(reason),
        on_toggle_bar=lambda: bridge.toggle_bar_triggered.emit(),
    )

    # Wire visual & control signals
    bridge.cursor_event.connect(overlay.update_ai_cursor)
    bridge.stop_triggered.connect(lambda reason: agent.emergency_stop(reason))

    def _toggle_bar() -> None:
        if bar.isVisible():
            bar.hide()
        else:
            bar.show()
            bar.raise_()
            bar.activateWindow()

    bridge.toggle_bar_triggered.connect(_toggle_bar)

    def _on_status_changed(connected: bool, label: str) -> None:
        bar.set_live_state(connected, label)
        overlay.set_live_active(connected, "#38BDF8" if connected else "#EF4444")

    agent.status_changed.connect(_on_status_changed)
    agent.log_message.connect(bar.append_log)
    agent.audio_level.connect(bar.set_audio_level)
    agent.annotation_requested.connect(
        lambda d: overlay.add_annotation(
            kind=d.get("kind", "box"),
            x=int(d.get("x", 100)),
            y=int(d.get("y", 100)),
            width=int(d.get("width", 140)),
            height=int(d.get("height", 48)),
            to_x=int(d["to_x"]) if d.get("to_x") is not None else None,
            to_y=int(d["to_y"]) if d.get("to_y") is not None else None,
            label=str(d.get("label", "")),
            color=str(d.get("color", "#38BDF8")),
            duration=float(d.get("duration", 6.0)),
        )
    )
    agent.clear_annotations_requested.connect(overlay.clear_annotations)

    def _toggle_live() -> None:
        if agent.is_connected:
            agent.stop()
        else:
            agent.start()

    bar.start_stop_live_requested.connect(_toggle_live)
    bar.mic_toggled.connect(agent.set_mic_enabled)
    bar.screen_toggled.connect(agent.set_screen_enabled)
    bar.text_command_submitted.connect(agent.send_text)
    bar.emergency_stop_requested.connect(lambda: agent.emergency_stop("Pulsante STOP premuto"))

    def _on_settings_changed(new_cfg: dict[str, Any]) -> None:
        agent.update_config(new_cfg)
        if agent.is_connected:
            agent.stop()
            agent.start()

    bar.settings_changed.connect(_on_settings_changed)

    def _quit_app() -> None:
        guard.stop()
        agent.stop()
        overlay.close()
        bar.close()
        app.quit()

    bar.quit_requested.connect(_quit_app)

    overlay.show()
    bar.show()
    guard.start()

    bar.append_log(
        "<b>Skydive Desktop pronto.</b> Premi <b>▶ Avvia Live</b> per iniziare "
        "(o <b>⚙</b> per inserire la GEMINI_API_KEY). Scorciatoie: <b>Ctrl+Alt+Space</b> / <b>Esc</b>."
    )

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

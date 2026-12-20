"""
Skydive-style Windows UI built with PySide6:
1. ScreenOverlay: full-screen transparent, click-through layer with glowing active border,
   dedicated animated AI cursor + click ripples, and on-screen annotations (box/circle/arrow/label).
2. FloatingBar: sleek always-on-top draggable glassmorphic pill with live voice waveform,
   mic & screen toggles, text input, instant STOP button, activity log drawer, and Settings dialog.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

CONFIG_PATH = Path(__file__).resolve().parent / "skydive_config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "api_key": "",
    "model": "gemini-live-duplex-1",
    "voice": "Kore",
    "screen_fps": 1.0,
    "input_device": None,
    "output_device": None,
}

AVAILABLE_MODELS = [
    "gemini-live-duplex-1",
    "gemini-live-1",
    "gemini-4-live",
    "gemini-2.5-flash-native-audio",
]

AVAILABLE_VOICES = ["Kore", "Puck", "Zephyr", "Aoede", "Charon"]


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    if not cfg.get("api_key"):
        cfg["api_key"] = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Overlay data models
# ---------------------------------------------------------------------------


@dataclass
class AnnotationItem:
    kind: str  # "box" | "circle" | "arrow" | "label"
    x: float
    y: float
    width: float = 120.0
    height: float = 50.0
    to_x: float | None = None
    to_y: float | None = None
    label: str = ""
    color: str = "#38BDF8"
    expires_at: float = field(default_factory=lambda: time.monotonic() + 6.0)


@dataclass
class ClickRipple:
    x: float
    y: float
    created_at: float = field(default_factory=time.monotonic)
    color: str = "#38BDF8"


# ---------------------------------------------------------------------------
# Full-screen transparent click-through overlay
# ---------------------------------------------------------------------------


class ScreenOverlay(QWidget):
    """Full-screen transparent overlay for glowing border, AI cursor, ripples, and annotations."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SkydiveOverlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        screen = QApplication.primaryScreen()
        if screen:
            self.setGeometry(screen.geometry())

        self._active_border = False
        self._border_color = QColor("#38BDF8")
        self._pulse_phase = 0.0

        self._cursor_visible = False
        self._cursor_x = 0.0
        self._cursor_y = 0.0
        self._target_x = 0.0
        self._target_y = 0.0
        self._cursor_last_moved = 0.0

        self._annotations: list[AnnotationItem] = []
        self._ripples: list[ClickRipple] = []

        self._timer = QTimer(self)
        self._timer.setInterval(30)  # ~33 FPS smooth animation
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._enforce_win32_click_through()

    def _enforce_win32_click_through(self) -> None:
        try:
            hwnd = int(self.winId())
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            WS_EX_NOACTIVATE = 0x08000000
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(
                hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
            )
        except Exception:
            pass

    def _to_logical(self, px: float) -> float:
        dpr = self.devicePixelRatioF() or 1.0
        return px / dpr

    def set_live_active(self, active: bool, color: str = "#38BDF8") -> None:
        self._active_border = active
        self._border_color = QColor(color)
        self.update()

    def update_ai_cursor(self, phys_x: int, phys_y: int, kind: str = "move") -> None:
        lx = self._to_logical(float(phys_x))
        ly = self._to_logical(float(phys_y))
        if not self._cursor_visible:
            self._cursor_x, self._cursor_y = lx, ly
        self._target_x, self._target_y = lx, ly
        self._cursor_visible = True
        self._cursor_last_moved = time.monotonic()
        if kind in ("click", "double_click", "right_click"):
            col = "#F472B6" if kind == "right_click" else "#38BDF8"
            self._ripples.append(ClickRipple(x=lx, y=ly, color=col))
        self.update()

    def add_annotation(
        self,
        kind: str,
        x: int,
        y: int,
        width: int = 140,
        height: int = 48,
        to_x: int | None = None,
        to_y: int | None = None,
        label: str = "",
        color: str = "#38BDF8",
        duration: float = 6.0,
    ) -> None:
        item = AnnotationItem(
            kind=kind,
            x=self._to_logical(float(x)),
            y=self._to_logical(float(y)),
            width=self._to_logical(float(width)),
            height=self._to_logical(float(height)),
            to_x=self._to_logical(float(to_x)) if to_x is not None else None,
            to_y=self._to_logical(float(to_y)) if to_y is not None else None,
            label=label,
            color=color or "#38BDF8",
            expires_at=time.monotonic() + max(1.0, min(60.0, float(duration))),
        )
        self._annotations.append(item)
        self.update()

    def clear_annotations(self) -> None:
        self._annotations.clear()
        self._ripples.clear()
        self.update()

    def _tick(self) -> None:
        now = time.monotonic()
        dirty = False

        if self._active_border:
            self._pulse_phase = (self._pulse_phase + 0.08) % (2.0 * math.pi)
            dirty = True

        if self._cursor_visible:
            dx = self._target_x - self._cursor_x
            dy = self._target_y - self._cursor_y
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                self._cursor_x += dx * 0.35
                self._cursor_y += dy * 0.35
                dirty = True
            if now - self._cursor_last_moved > 4.5:
                self._cursor_visible = False
                dirty = True

        before_r = len(self._ripples)
        self._ripples = [r for r in self._ripples if now - r.created_at < 0.65]
        if self._ripples or len(self._ripples) != before_r:
            dirty = True

        before_a = len(self._annotations)
        self._annotations = [a for a in self._annotations if now < a.expires_at]
        if len(self._annotations) != before_a or self._annotations:
            dirty = True

        if dirty:
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        now = time.monotonic()

        # 1. Subtle glowing screen border while live session is active
        if self._active_border:
            alpha = int(105 + 65 * math.sin(self._pulse_phase))
            c = QColor(self._border_color)
            c.setAlpha(alpha)
            pen = QPen(c, 5)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(2.5, 2.5, self.width() - 5, self.height() - 5), 10, 10)

        # 2. On-screen annotations
        for ann in self._annotations:
            remaining = ann.expires_at - now
            fade = min(1.0, max(0.0, remaining / 0.7))
            col = QColor(ann.color)
            col.setAlpha(int(235 * fade))
            fill = QColor(ann.color)
            fill.setAlpha(int(36 * fade))

            pen = QPen(col, 3)
            painter.setPen(pen)

            if ann.kind == "box":
                painter.setBrush(QBrush(fill))
                painter.drawRoundedRect(QRectF(ann.x, ann.y, ann.width, ann.height), 8, 8)
            elif ann.kind == "circle":
                painter.setBrush(QBrush(fill))
                r = max(16.0, min(ann.width, ann.height) / 2.0)
                painter.drawEllipse(QPointF(ann.x, ann.y), r, r)
            elif ann.kind == "arrow" and ann.to_x is not None and ann.to_y is not None:
                p1 = QPointF(ann.x, ann.y)
                p2 = QPointF(ann.to_x, ann.to_y)
                painter.drawLine(p1, p2)
                angle = math.atan2(p2.y() - p1.y(), p2.x() - p1.x())
                head = 14.0
                left_pt = QPointF(
                    p2.x() - head * math.cos(angle - math.pi / 6),
                    p2.y() - head * math.sin(angle - math.pi / 6),
                )
                right_pt = QPointF(
                    p2.x() - head * math.cos(angle + math.pi / 6),
                    p2.y() - head * math.sin(angle + math.pi / 6),
                )
                painter.setBrush(QBrush(col))
                painter.drawPolygon(QPolygonF([p2, left_pt, right_pt]))

            if ann.label:
                font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
                painter.setFont(font)
                fm = painter.fontMetrics()
                tw = fm.horizontalAdvance(ann.label) + 16
                th = fm.height() + 8
                lx = ann.x
                ly = max(8.0, ann.y - th - 6)
                bg = QColor(15, 23, 42, int(225 * fade))
                painter.setPen(QPen(col, 1.5))
                painter.setBrush(QBrush(bg))
                painter.drawRoundedRect(QRectF(lx, ly, tw, th), 7, 7)
                txt_col = QColor(248, 250, 252, int(255 * fade))
                painter.setPen(txt_col)
                painter.drawText(QRectF(lx, ly, tw, th), Qt.AlignmentFlag.AlignCenter, ann.label)

        # 3. Click ripples
        for rip in self._ripples:
            t = (now - rip.created_at) / 0.65
            radius = 8.0 + 34.0 * t
            c = QColor(rip.color)
            c.setAlpha(int(210 * (1.0 - t)))
            painter.setPen(QPen(c, 3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(rip.x, rip.y), radius, radius)

        # 4. Dedicated glowing "Skydive" AI cursor
        if self._cursor_visible:
            cx, cy = self._cursor_x, self._cursor_y
            # Glow halo
            halo = QColor(56, 189, 248, 65)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(halo))
            painter.drawEllipse(QPointF(cx, cy), 14, 14)

            # Pointer arrow polygon
            poly = QPolygonF(
                [
                    QPointF(cx, cy),
                    QPointF(cx, cy + 20),
                    QPointF(cx + 5.5, cy + 15.5),
                    QPointF(cx + 10.5, cy + 23),
                    QPointF(cx + 13.5, cy + 21.5),
                    QPointF(cx + 8.5, cy + 14),
                    QPointF(cx + 15.5, cy + 13.5),
                ]
            )
            painter.setPen(QPen(QColor("#FFFFFF"), 1.6))
            painter.setBrush(QBrush(QColor("#0EA5E9")))
            painter.drawPolygon(poly)

            # "Skydive" badge next to cursor
            font = QFont("Segoe UI", 8, QFont.Weight.Bold)
            painter.setFont(font)
            badge = QRectF(cx + 16, cy + 16, 56, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(14, 165, 233, 230)))
            painter.drawRoundedRect(badge, 6, 6)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, "Skydive")


# ---------------------------------------------------------------------------
# Mini Audio Level Visualizer
# ---------------------------------------------------------------------------


class AudioWaveWidget(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(44, 24)
        self._level = 0.0
        self._color = QColor("#38BDF8")

    def set_level(self, level: float, color: str = "#38BDF8") -> None:
        self._level = max(0.0, min(1.0, float(level)))
        self._color = QColor(color)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        bars = 5
        weights = [0.45, 0.8, 1.0, 0.75, 0.4]
        bar_w = 4
        gap = 4
        total_w = bars * bar_w + (bars - 1) * gap
        start_x = (self.width() - total_w) / 2.0
        cy = self.height() / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._color))
        for i, w in enumerate(weights):
            h = max(4.0, (self.height() - 4) * min(1.0, 0.12 + self._level * w * 1.4))
            x = start_x + i * (bar_w + gap)
            painter.drawRoundedRect(QRectF(x, cy - h / 2.0, bar_w, h), 2, 2)


# ---------------------------------------------------------------------------
# Settings Dialog
# ---------------------------------------------------------------------------


class SettingsDialog(QDialog):
    def __init__(self, config: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Impostazioni Skydive Desktop")
        self.setMinimumWidth(460)
        self.setStyleSheet(
            """
            QDialog { background-color: #0F172A; color: #F8FAFC; }
            QLabel { color: #CBD5E1; font-size: 12px; }
            QLineEdit, QComboBox, QDoubleSpinBox {
                background-color: #1E293B; color: #F8FAFC;
                border: 1px solid #334155; border-radius: 6px; padding: 6px 8px;
            }
            QPushButton {
                background-color: #0284C7; color: white; border: none;
                border-radius: 6px; padding: 7px 14px; font-weight: 600;
            }
            QPushButton:hover { background-color: #0369A1; }
            """
        )

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.api_key_edit = QLineEdit(config.get("api_key", ""))
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Incolla la tua GEMINI_API_KEY (aistudio.google.com)")
        form.addRow("Gemini API Key:", self.api_key_edit)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItems(AVAILABLE_MODELS)
        self.model_combo.setCurrentText(config.get("model", DEFAULT_CONFIG["model"]))
        form.addRow("Modello Live:", self.model_combo)

        self.voice_combo = QComboBox()
        self.voice_combo.addItems(AVAILABLE_VOICES)
        self.voice_combo.setCurrentText(config.get("voice", DEFAULT_CONFIG["voice"]))
        form.addRow("Voce:", self.voice_combo)

        self.fps_spin = QDoubleSpinBox()
        self.fps_spin.setRange(0.2, 3.0)
        self.fps_spin.setSingleStep(0.5)
        self.fps_spin.setValue(float(config.get("screen_fps", 1.0)))
        form.addRow("Streaming schermo (FPS):", self.fps_spin)

        self.mic_combo = QComboBox()
        self.spk_combo = QComboBox()
        self.mic_combo.addItem("Predefinito di sistema", None)
        self.spk_combo.addItem("Predefinito di sistema", None)
        try:
            import sounddevice as sd

            for idx, dev in enumerate(sd.query_devices()):
                if dev.get("max_input_channels", 0) > 0:
                    self.mic_combo.addItem(f"[{idx}] {dev['name']}", idx)
                if dev.get("max_output_channels", 0) > 0:
                    self.spk_combo.addItem(f"[{idx}] {dev['name']}", idx)
        except Exception:
            pass

        self._select_combo_data(self.mic_combo, config.get("input_device"))
        self._select_combo_data(self.spk_combo, config.get("output_device"))
        form.addRow("Microfono:", self.mic_combo)
        form.addRow("Altoparlanti:", self.spk_combo)

        layout.addLayout(form)

        hint = QLabel(
            "Scorciatoie globali: Ctrl+Alt+Space (mostra/nascondi barra) • "
            "Esc (ferma subito l'azione) • Muovi il mouse per riprendere il controllo."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #94A3B8; font-size: 11px; margin-top: 6px;")
        layout.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _select_combo_data(combo: QComboBox, value: Any) -> None:
        for i in range(combo.count()):
            if combo.itemData(i) == value:
                combo.setCurrentIndex(i)
                return

    def get_config(self) -> dict[str, Any]:
        return {
            "api_key": self.api_key_edit.text().strip(),
            "model": self.model_combo.currentText().strip() or DEFAULT_CONFIG["model"],
            "voice": self.voice_combo.currentText().strip() or DEFAULT_CONFIG["voice"],
            "screen_fps": float(self.fps_spin.value()),
            "input_device": self.mic_combo.currentData(),
            "output_device": self.spk_combo.currentData(),
        }


# ---------------------------------------------------------------------------
# Sleek Floating Control Bar (Skydive-style pill)
# ---------------------------------------------------------------------------


class FloatingBar(QWidget):
    start_stop_live_requested = Signal()
    mic_toggled = Signal(bool)
    screen_toggled = Signal(bool)
    text_command_submitted = Signal(str)
    emergency_stop_requested = Signal()
    settings_changed = Signal(dict)
    quit_requested = Signal()

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__()
        self._config = dict(config)
        self._drag_pos: QPoint | None = None
        self._live_connected = False
        self._mic_enabled = True
        self._screen_enabled = True

        self.setWindowTitle("SkydiveBar")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)

        # Collapsible activity log drawer (above the main pill)
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setFixedHeight(140)
        self.log_box.setVisible(False)
        self.log_box.setStyleSheet(
            """
            QTextEdit {
                background-color: rgba(15, 23, 42, 235);
                color: #E2E8F0;
                border: 1px solid rgba(56, 189, 248, 90);
                border-radius: 14px;
                padding: 8px 10px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
            }
            """
        )
        outer.addWidget(self.log_box)

        # Main glassmorphic pill container
        self.pill = QWidget()
        self.pill.setObjectName("pill")
        self.pill.setStyleSheet(
            """
            QWidget#pill {
                background-color: rgba(15, 23, 42, 238);
                border: 1.5px solid rgba(56, 189, 248, 130);
                border-radius: 26px;
            }
            QPushButton {
                background-color: rgba(30, 41, 59, 220);
                color: #F8FAFC;
                border: 1px solid rgba(148, 163, 184, 55);
                border-radius: 16px;
                padding: 6px 12px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: rgba(51, 65, 85, 240); }
            QLineEdit {
                background-color: rgba(30, 41, 59, 210);
                color: #F8FAFC;
                border: 1px solid rgba(148, 163, 184, 65);
                border-radius: 16px;
                padding: 6px 12px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
                min-width: 210px;
            }
            QLineEdit:focus { border: 1px solid #38BDF8; }
            """
        )

        row = QHBoxLayout(self.pill)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)

        self.wave = AudioWaveWidget()
        row.addWidget(self.wave)

        self.status_label = QLabel("Skydive • Pronto")
        self.status_label.setStyleSheet(
            "color: #E2E8F0; font-family: 'Segoe UI'; font-size: 12px; font-weight: 600; padding-right: 4px;"
        )
        row.addWidget(self.status_label)

        self.live_btn = QPushButton("▶ Avvia Live")
        self.live_btn.setStyleSheet(
            "QPushButton { background-color: #0284C7; border: none; color: white; }"
            "QPushButton:hover { background-color: #0369A1; }"
        )
        self.live_btn.clicked.connect(self.start_stop_live_requested.emit)
        row.addWidget(self.live_btn)

        self.mic_btn = QPushButton("🎤")
        self.mic_btn.setToolTip("Attiva/Disattiva Microfono")
        self.mic_btn.setFixedWidth(36)
        self.mic_btn.clicked.connect(self._toggle_mic)
        row.addWidget(self.mic_btn)

        self.screen_btn = QPushButton("🖥️")
        self.screen_btn.setToolTip("Attiva/Disattiva Streaming Schermo")
        self.screen_btn.setFixedWidth(36)
        self.screen_btn.clicked.connect(self._toggle_screen)
        row.addWidget(self.screen_btn)

        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Parla o scrivi un comando...")
        self.input_edit.returnPressed.connect(self._submit_text)
        row.addWidget(self.input_edit)

        self.stop_btn = QPushButton("■ STOP")
        self.stop_btn.setToolTip("Ferma subito azioni e audio (Esc)")
        self.stop_btn.setStyleSheet(
            "QPushButton { background-color: #DC2626; border: none; color: white; }"
            "QPushButton:hover { background-color: #B91C1C; }"
        )
        self.stop_btn.clicked.connect(self.emergency_stop_requested.emit)
        row.addWidget(self.stop_btn)

        self.log_btn = QPushButton("📋")
        self.log_btn.setToolTip("Mostra/Nascondi Log attività")
        self.log_btn.setFixedWidth(34)
        self.log_btn.clicked.connect(self._toggle_log)
        row.addWidget(self.log_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setToolTip("Impostazioni API Key, Voce e Dispositivi")
        self.settings_btn.setFixedWidth(34)
        self.settings_btn.clicked.connect(self._open_settings)
        row.addWidget(self.settings_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setToolTip("Chiudi Skydive Desktop")
        self.close_btn.setFixedWidth(32)
        self.close_btn.clicked.connect(self.quit_requested.emit)
        row.addWidget(self.close_btn)

        outer.addWidget(self.pill)
        self.adjustSize()
        self._position_bottom_center()

    def _position_bottom_center(self) -> None:
        screen = QApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 22
        self.move(x, y)

    def set_live_state(self, connected: bool, status_text: str) -> None:
        self._live_connected = connected
        self.status_label.setText(status_text)
        if connected:
            self.live_btn.setText("⏹ Disconnetti")
            self.live_btn.setStyleSheet(
                "QPushButton { background-color: #0F766E; border: none; color: white; }"
                "QPushButton:hover { background-color: #115E59; }"
            )
        else:
            self.live_btn.setText("▶ Avvia Live")
            self.live_btn.setStyleSheet(
                "QPushButton { background-color: #0284C7; border: none; color: white; }"
                "QPushButton:hover { background-color: #0369A1; }"
            )
            self.wave.set_level(0.0)

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def set_audio_level(self, level: float, color: str = "#38BDF8") -> None:
        self.wave.set_level(level, color)

    def append_log(self, line: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_box.append(f"<span style='color:#64748B'>[{ts}]</span> {line}")

    def _toggle_mic(self) -> None:
        self._mic_enabled = not self._mic_enabled
        self.mic_btn.setText("🎤" if self._mic_enabled else "🔇")
        self.mic_toggled.emit(self._mic_enabled)

    def _toggle_screen(self) -> None:
        self._screen_enabled = not self._screen_enabled
        self.screen_btn.setText("🖥️" if self._screen_enabled else "🚫")
        self.screen_toggled.emit(self._screen_enabled)

    def _toggle_log(self) -> None:
        visible = not self.log_box.isVisible()
        self.log_box.setVisible(visible)
        self.adjustSize()
        self._position_bottom_center()

    def _submit_text(self) -> None:
        txt = self.input_edit.text().strip()
        if not txt:
            return
        self.input_edit.clear()
        self.append_log(f"<b style='color:#38BDF8'>Tu:</b> {txt}")
        self.text_command_submitted.emit(txt)

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._config, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._config = dlg.get_config()
            save_config(self._config)
            self.settings_changed.emit(self._config)
            self.append_log("Impostazioni salvate.")

    # Smooth dragging on pill background
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_pos = None
        event.accept()

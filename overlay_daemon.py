"""
UpDive Overlay Companion Daemon for the Antigravity MCP Plugin (zero API key).

Runs as a lightweight singleton PySide6 process listening on 127.0.0.1:47621 (JSON lines).
Displays:
- Full-screen transparent click-through ScreenOverlay (glowing border, dedicated AI cursor,
  click ripples, and box/circle/arrow/label annotations).
- Compact sleek Antigravity UpDive Mini-Bar with status, Clear, Voice (Win+H), and STOP (Esc).
- Global Esc / physical mouse override that writes a stop flag for the MCP server.
"""

from __future__ import annotations

import collections
import ctypes
import json
import queue
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyautogui
import pyperclip
import sounddevice as sd
import speech_recognition as sr
import urllib.request
from speech_recognition.recognizers import google as sr_google
from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from desktop_engine import DesktopEngine
from input_guard import InputGuard
from overlay_ui import ScreenOverlay

IPC_HOST = "127.0.0.1"
IPC_PORT = 47621
SILENCE_TIMEOUT_MS = 2000
STT_SAMPLE_RATE = 16000
STT_BLOCK_SIZE = 1600  # 100ms chunks
STT_START_RMS = 0.016
STT_CONT_RMS = 0.012
STT_SILENCE_CHUNKS = 20  # 2.0 seconds of silence after speech
STT_MAX_CHUNKS = 250  # 25 seconds max single utterance
STOP_FLAG_PATH = Path(__file__).resolve().parent / "updive_stop.flag"
MUTE_FLAG_PATH = Path(__file__).resolve().parent / "updive_mute.flag"
DEBUG_LOG_PATH = Path(__file__).resolve().parent / "overlay_debug.log"
_user32 = ctypes.windll.user32


def _dbg(msg: str) -> None:
    try:
        ts = time.strftime("%H:%M:%S")
        with DEBUG_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


class _IPCBridge(QObject):
    command_received = Signal(dict)
    stop_triggered = Signal(str)
    toggle_bar_triggered = Signal()
    dispatch_finished = Signal(bool, str)
    stt_status = Signal(str, str)
    stt_transcript = Signal(str)


class _ClickWakeLineEdit(QLineEdit):
    """QLineEdit that emits a signal when clicked so dictation can wake instantly."""

    clicked = Signal()

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        self.clicked.emit()


class CompactAntigravityBar(QWidget):
    """Compact UpDive-style floating pill with built-in dictation input & 2s auto-send."""

    stop_clicked = Signal()
    clear_clicked = Signal()
    voice_toggled = Signal(bool)
    tts_toggled = Signal(bool)
    command_submitted = Signal(str)
    close_clicked = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._drag_pos: QPoint | None = None
        self._silence_deadline: float = 0.0
        self._continuous_mode: bool = False
        self._is_speaking: bool = False
        self.last_dictation_activity: float = 0.0
        self.setWindowTitle("UpDiveBar")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        pill = QWidget()
        pill.setObjectName("mcpPill")
        pill.setStyleSheet(
            """
            QWidget#mcpPill {
                background-color: rgba(15, 23, 42, 242);
                border: 1.5px solid rgba(56, 189, 248, 155);
                border-radius: 22px;
            }
            QLineEdit {
                background-color: rgba(30, 41, 59, 235);
                color: #F8FAFC;
                border: 1px solid rgba(56, 189, 248, 110);
                border-radius: 13px;
                padding: 5px 10px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1.5px solid #38BDF8;
                background-color: rgba(30, 41, 59, 255);
            }
            QPushButton {
                background-color: rgba(30, 41, 59, 225);
                color: #F8FAFC;
                border: 1px solid rgba(148, 163, 184, 60);
                border-radius: 14px;
                padding: 5px 10px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton:hover { background-color: rgba(51, 65, 85, 245); }
            QPushButton:checked {
                background-color: rgba(14, 165, 233, 220);
                border: 1px solid #7DD3FC;
                color: #FFFFFF;
            }
            """
        )

        row = QHBoxLayout(pill)
        row.setContentsMargins(12, 7, 10, 7)
        row.setSpacing(7)

        self.dot = QLabel("●")
        self.dot.setStyleSheet("color: #38BDF8; font-size: 13px;")
        row.addWidget(self.dot)

        self.status_lbl = QLabel("UpDive • Pronto")
        self.status_lbl.setStyleSheet(
            "color: #F1F5F9; font-family: 'Segoe UI'; font-size: 12px; font-weight: 600; padding-right: 4px;"
        )
        row.addWidget(self.status_lbl)

        self.cmd_input = _ClickWakeLineEdit()
        self.cmd_input.setPlaceholderText("Parla con 🔴 In ascolto o scrivi qui...")
        self.cmd_input.setMinimumWidth(290)
        self.cmd_input.textChanged.connect(self._on_text_changed)
        self.cmd_input.returnPressed.connect(self._submit_now)
        self.cmd_input.clicked.connect(self._on_input_clicked)
        row.addWidget(self.cmd_input)

        self.send_btn = QPushButton("➤")
        self.send_btn.setFixedWidth(32)
        self.send_btn.setToolTip("Invia subito ad Antigravity (Invio)")
        self.send_btn.clicked.connect(self._submit_now)
        row.addWidget(self.send_btn)

        self.voice_btn = QPushButton("🎤 Ascolto")
        self.voice_btn.setCheckable(True)
        self.voice_btn.setToolTip("Attiva/disattiva ascolto vocale integrato continuo (invio dopo 2s di silenzio, zero Win+H)")
        self.voice_btn.toggled.connect(self._on_voice_toggled)
        row.addWidget(self.voice_btn)

        self.winh_btn = QPushButton("🎙️")
        self.winh_btn.setFixedWidth(32)
        self.winh_btn.setToolTip("Apri/riattiva manualmente la dettatura di Windows (Win+H) su UpDive")
        self.winh_btn.clicked.connect(lambda: self.activate_for_dictation(trigger_win_h=True))
        row.addWidget(self.winh_btn)

        self.tts_btn = QPushButton("🔊")
        self.tts_btn.setCheckable(True)
        self.tts_btn.setChecked(not MUTE_FLAG_PATH.exists())
        self.tts_btn.setFixedWidth(34)
        self.tts_btn.setToolTip("Attiva/muta la voce delle risposte di Antigravity")
        self.tts_btn.toggled.connect(self._on_tts_toggled)
        if not self.tts_btn.isChecked():
            self.tts_btn.setText("🔇")
        row.addWidget(self.tts_btn)

        self.clear_btn = QPushButton("🧹")
        self.clear_btn.setFixedWidth(32)
        self.clear_btn.setToolTip("Rimuovi annotazioni sullo schermo")
        self.clear_btn.clicked.connect(self.clear_clicked.emit)
        row.addWidget(self.clear_btn)

        self.stop_btn = QPushButton("■ STOP")
        self.stop_btn.setStyleSheet(
            "QPushButton { background-color: #DC2626; border: none; border-radius: 14px; color: white; padding: 5px 10px; }"
            "QPushButton:hover { background-color: #B91C1C; }"
        )
        self.stop_btn.setToolTip("Interrompi subito (Esc)")
        self.stop_btn.clicked.connect(self.stop_clicked.emit)
        row.addWidget(self.stop_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedWidth(28)
        self.close_btn.setToolTip("Nascondi overlay")
        self.close_btn.clicked.connect(self.close_clicked.emit)
        row.addWidget(self.close_btn)

        outer.addWidget(pill)

        # 2-second silence auto-send timers
        self._silence_timer = QTimer(self)
        self._silence_timer.setSingleShot(True)
        self._silence_timer.setInterval(SILENCE_TIMEOUT_MS)
        self._silence_timer.timeout.connect(self._submit_now)

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(200)
        self._countdown_timer.timeout.connect(self._update_countdown)

        self.adjustSize()
        self._position_bottom_center()

    @property
    def continuous_mode(self) -> bool:
        return self._continuous_mode

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    def _on_voice_toggled(self, checked: bool) -> None:
        self._continuous_mode = checked
        if checked:
            self.voice_btn.setText("🔴 In ascolto")
        else:
            self.voice_btn.setText("🎤 Ascolto")
            self._silence_timer.stop()
            self._countdown_timer.stop()
        self.voice_toggled.emit(checked)

    def _on_tts_toggled(self, checked: bool) -> None:
        self.tts_btn.setText("🔊" if checked else "🔇")
        try:
            if checked:
                MUTE_FLAG_PATH.unlink(missing_ok=True)
            else:
                MUTE_FLAG_PATH.write_text("muted", encoding="utf-8")
        except Exception:
            pass
        self.tts_toggled.emit(checked)

    def set_speaking(self, speaking: bool) -> None:
        """Anti-echo guard: block auto-send & clear echoed dictation while UpDive is speaking."""
        self._is_speaking = speaking
        if speaking:
            self._silence_timer.stop()
            self._countdown_timer.stop()
            self.cmd_input.blockSignals(True)
            self.cmd_input.clear()
            self.cmd_input.blockSignals(False)
            self.set_status("🔊 Antigravity parla...", "#A78BFA", reposition=False)
        else:
            self.cmd_input.blockSignals(True)
            self.cmd_input.clear()
            self.cmd_input.blockSignals(False)
            if self._continuous_mode:
                self.set_status("🔴 In ascolto...", "#38BDF8", reposition=False)
            else:
                self.set_status("UpDive • Pronto", "#34D399", reposition=False)

    def _on_input_clicked(self) -> None:
        """Clicking the input box focuses UpDiveBar without accidentally toggling Win+H off."""
        self.activate_for_dictation(trigger_win_h=False)

    def extend_silence_for_speech(self) -> None:
        """Called while user's mic still has voice energy: never cut off mid-sentence!"""
        if self._is_speaking:
            return
        self.last_dictation_activity = time.monotonic()
        if self.cmd_input.text().strip():
            self._silence_deadline = time.monotonic() + (SILENCE_TIMEOUT_MS / 1000.0)
            self._silence_timer.start(SILENCE_TIMEOUT_MS)
            self.set_status("🎙️ Ti ascolto...", "#38BDF8", reposition=False)

    def _on_text_changed(self, text: str) -> None:
        if self._is_speaking:
            # Discard any speaker echo captured by Win+H while Antigravity is speaking
            if text:
                self.cmd_input.blockSignals(True)
                self.cmd_input.clear()
                self.cmd_input.blockSignals(False)
            return
        self.last_dictation_activity = time.monotonic()
        if text.strip():
            self._silence_deadline = time.monotonic() + (SILENCE_TIMEOUT_MS / 1000.0)
            self._silence_timer.start(SILENCE_TIMEOUT_MS)
            if not self._countdown_timer.isActive():
                self._countdown_timer.start()
            self._update_countdown()
        else:
            self._silence_timer.stop()
            self._countdown_timer.stop()

    def _update_countdown(self) -> None:
        rem = max(0.0, self._silence_deadline - time.monotonic())
        if rem <= 0.05 or not self.cmd_input.text().strip():
            self._countdown_timer.stop()
            return
        self.set_status(f"Invio tra {rem:.1f}s...", "#F59E0B", reposition=False)

    def _submit_now(self) -> None:
        self._silence_timer.stop()
        self._countdown_timer.stop()
        text = self.cmd_input.text().strip()
        if not text:
            return
        self.cmd_input.blockSignals(True)
        self.cmd_input.clear()
        self.cmd_input.blockSignals(False)
        self.set_status("Invio ad Antigravity...", "#38BDF8", reposition=False)
        self.command_submitted.emit(text)

    def activate_for_dictation(self, trigger_win_h: bool = True) -> None:
        """Focus the floating bar input and optionally start Windows Voice Typing (Win+H)."""
        self.show()
        self.raise_()
        self.activateWindow()
        self.cmd_input.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self.last_dictation_activity = time.monotonic()
        if trigger_win_h:
            QTimer.singleShot(80, lambda: pyautogui.hotkey("win", "h"))

    def _position_bottom_center(self) -> None:
        screen = QApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 22
        self.move(x, y)

    def set_status(self, text: str, dot_color: str = "#38BDF8", reposition: bool = False) -> None:
        self.status_lbl.setText(text)
        self.dot.setStyleSheet(f"color: {dot_color}; font-size: 13px;")
        if reposition:
            self.adjustSize()
            self._position_bottom_center()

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


def _ipc_server_loop(sock: socket.socket, bridge: _IPCBridge, stop_evt: threading.Event) -> None:
    sock.settimeout(0.5)
    while not stop_evt.is_set():
        try:
            conn, _ = sock.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        try:
            with conn:
                conn.settimeout(2.0)
                data = b""
                while b"\n" not in data and len(data) < 65536:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                line = data.decode("utf-8", errors="ignore").strip()
                if line:
                    msg = json.loads(line)
                    if isinstance(msg, dict):
                        bridge.command_received.emit(msg)
                conn.sendall(b'{"ok":true}\n')
        except Exception:
            pass


def main() -> int:
    # Bind singleton IPC socket first (without SO_REUSEADDR on Windows so it is truly exclusive)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        srv.bind((IPC_HOST, IPC_PORT))
        srv.listen(8)
    except OSError:
        return 0

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    bridge = _IPCBridge()
    engine_stub = DesktopEngine()
    overlay = ScreenOverlay()
    bar = CompactAntigravityBar()
    stop_ipc = threading.Event()
    dispatch_lock = threading.Lock()
    state: dict[str, Any] = {
        "last_app_hwnd": None,
        "awaiting_rearm": False,
        "dispatching": False,
        "allow_app_focus_until": 0.0,
    }

    def _capture_foreground_app() -> None:
        try:
            fg = int(_user32.GetForegroundWindow())
            if not fg or fg == int(bar.winId()) or fg == int(overlay.winId()):
                return
            _, proc = engine_stub.get_window_pid_and_process(fg)
            proc_l = (proc or "").lower()
            if proc_l and "antigravity" not in proc_l and "python" not in proc_l:
                state["last_app_hwnd"] = fg
        except Exception:
            pass

    # Periodically remember the user's active non-Antigravity app (e.g., Word, Excel, Edge)
    # Built-in STT listens directly to the mic so we NEVER need to steal focus from Word/Excel!
    fg_tracker = QTimer()
    fg_tracker.setInterval(700)
    fg_tracker.timeout.connect(_capture_foreground_app)
    fg_tracker.start()

    rearm_timer = QTimer()
    rearm_timer.setSingleShot(True)

    def _on_stt_status(msg: str, color: str) -> None:
        if bar.is_speaking:
            return
        bar.set_status(msg, color, reposition=False)

    def _on_stt_transcript(text: str) -> None:
        if not text or not bar.continuous_mode or bar.is_speaking:
            return
        # Briefly show what was understood, then dispatch immediately (user already paused 2s)
        bar.cmd_input.blockSignals(True)
        bar.cmd_input.setText(text)
        bar.cmd_input.blockSignals(False)
        QTimer.singleShot(350, lambda: _clear_and_dispatch(text))

    def _clear_and_dispatch(text: str) -> None:
        bar.cmd_input.blockSignals(True)
        if bar.cmd_input.text().strip() == text:
            bar.cmd_input.clear()
        bar.cmd_input.blockSignals(False)
        bar.set_status("Invio ad Antigravity...", "#38BDF8", reposition=False)
        _dispatch_to_antigravity(text)

    bridge.stt_status.connect(_on_stt_status)
    bridge.stt_transcript.connect(_on_stt_transcript)

    def _voice_stt_loop() -> None:
        """Built-in continuous microphone VAD + Italian Speech-to-Text (zero Win+H, zero API key)."""
        recognizer = sr.Recognizer()
        audio_q: queue.Queue[bytes] = queue.Queue(maxsize=300)

        def _audio_cb(indata, frames, time_info, status) -> None:
            try:
                audio_q.put_nowait(bytes(indata))
            except queue.Full:
                pass

        def _transcribe_async(pcm_bytes: bytes) -> None:
            def _run() -> None:
                try:
                    # Send raw 16-bit PCM (audio/l16) directly via HTTP — ZERO flac-win32.exe
                    # subprocess, so it NEVER fails with WinError 50 under pythonw/DETACHED_PROCESS.
                    url = sr_google.create_request_builder(
                        endpoint=sr_google.ENDPOINT,
                        key=None,
                        language="it-IT",
                        filter_level=0,
                    ).build_url()
                    req = urllib.request.Request(
                        url,
                        data=pcm_bytes,
                        headers={"Content-Type": f"audio/l16; rate={STT_SAMPLE_RATE}"},
                    )
                    with urllib.request.urlopen(req, timeout=12) as resp:
                        body = resp.read().decode("utf-8", errors="ignore")
                    text = sr_google.OutputParser(
                        show_all=False, with_confidence=False
                    ).parse(body).strip()
                    if text:
                        _dbg(f"STT recognized: {text!r}")
                        bridge.stt_transcript.emit(text)
                    else:
                        if bar.continuous_mode:
                            bridge.stt_status.emit("🔴 In ascolto...", "#38BDF8")
                except sr.UnknownValueError:
                    if bar.continuous_mode:
                        bridge.stt_status.emit("🔴 In ascolto...", "#38BDF8")
                except Exception as exc:
                    _dbg(f"STT error: {exc!r}")
                    if bar.continuous_mode:
                        bridge.stt_status.emit("🔴 In ascolto (riprova)...", "#F59E0B")

            threading.Thread(target=_run, daemon=True).start()

        try:
            with sd.RawInputStream(
                samplerate=STT_SAMPLE_RATE,
                blocksize=STT_BLOCK_SIZE,
                dtype="int16",
                channels=1,
                callback=_audio_cb,
            ):
                pre_buf: collections.deque[bytes] = collections.deque(maxlen=4)
                recording = False
                speech_streak = 0
                silence_chunks = 0
                voiced_chunks = 0
                frames_buf: list[bytes] = []

                while not stop_ipc.is_set():
                    try:
                        chunk = audio_q.get(timeout=0.2)
                    except queue.Empty:
                        continue

                    # Pause & discard audio while not listening, while speaking (anti-echo), or while acting
                    if (
                        not bar.continuous_mode
                        or bar.is_speaking
                        or engine_stub.is_acting
                        or state["dispatching"]
                    ):
                        if recording:
                            recording = False
                            frames_buf.clear()
                        pre_buf.clear()
                        speech_streak = 0
                        silence_chunks = 0
                        voiced_chunks = 0
                        continue

                    samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32768.0
                    rms = float(np.sqrt(np.mean(samples * samples)))

                    if not recording:
                        pre_buf.append(chunk)
                        if rms >= STT_START_RMS:
                            speech_streak += 1
                            if speech_streak >= 2:
                                recording = True
                                frames_buf = list(pre_buf)
                                silence_chunks = 0
                                voiced_chunks = 2
                                bridge.stt_status.emit("🎙️ Ti ascolto...", "#38BDF8")
                        else:
                            speech_streak = 0
                    else:
                        frames_buf.append(chunk)
                        if rms >= STT_CONT_RMS:
                            silence_chunks = 0
                            voiced_chunks += 1
                        else:
                            silence_chunks += 1
                            if silence_chunks in (6, 12, 16):
                                rem = (STT_SILENCE_CHUNKS - silence_chunks) * 0.1
                                bridge.stt_status.emit(f"⏳ Invio tra {rem:.1f}s...", "#F59E0B")

                        if silence_chunks >= STT_SILENCE_CHUNKS or len(frames_buf) >= STT_MAX_CHUNKS:
                            recording = False
                            pcm = b"".join(frames_buf)
                            frames_buf.clear()
                            pre_buf.clear()
                            speech_streak = 0
                            silence_chunks = 0
                            if voiced_chunks >= 4:
                                bridge.stt_status.emit("⏳ Trascrizione...", "#F59E0B")
                                _transcribe_async(pcm)
                            else:
                                bridge.stt_status.emit("🔴 In ascolto...", "#38BDF8")
                            voiced_chunks = 0
        except Exception as exc:
            _dbg(f"Built-in STT stream unavailable: {exc!r}")

    def _find_antigravity_hwnd() -> int | None:
        wins = engine_stub.enumerate_windows(include_minimized=True)
        browser_procs = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe")
        # 1. Always prefer the actual Antigravity IDE executable (never a browser tab whose title mentions "Antigravity")
        for w in wins:
            proc = (w.get("process") or "").lower()
            if "antigravity" in proc:
                return int(w["hwnd"])
        # 2. Fallback: match by title only for non-browser processes
        for w in wins:
            title = (w.get("title") or "").lower()
            proc = (w.get("process") or "").lower()
            if "antigravity" in title and proc not in browser_procs:
                return int(w["hwnd"])
        return None

    def _dispatch_to_antigravity(text: str) -> None:
        def _worker() -> None:
            with dispatch_lock:
                state["dispatching"] = True
                state["allow_app_focus_until"] = time.monotonic() + 2.5
                _dbg(f"Dispatch start: {text!r}")
                ag_hwnd = _find_antigravity_hwnd()
                if not ag_hwnd:
                    state["dispatching"] = False
                    _dbg("Antigravity window not found")
                    bridge.dispatch_finished.emit(False, "Finestra Antigravity non trovata")
                    return

                prev_hwnd = state.get("last_app_hwnd")
                prev_pos = pyautogui.position()
                prev_clip = ""
                try:
                    prev_clip = pyperclip.paste()
                except Exception:
                    pass

                # Clear any previous Stop/Override state since the user just issued a new command
                engine_stub.clear_stop()
                # Prevent InputGuard false-positives while we focus, click, paste & restore
                engine_stub.ai_moving_until = time.monotonic() + 1.8
                try:
                    pyperclip.copy(text)
                    engine_stub.focus_window(hwnd=ag_hwnd, action="focus")
                    time.sleep(0.22)

                    # Click directly inside Antigravity's bottom-right chat input box
                    ag_rect = engine_stub.get_window_rect(ag_hwnd)
                    chat_x = max(ag_rect["left"] + 40, ag_rect["right"] - 300)
                    chat_y = max(ag_rect["top"] + 40, ag_rect["bottom"] - 200)
                    _dbg(f"Focusing ag_hwnd={ag_hwnd}, clicking chat input at ({chat_x}, {chat_y})")
                    pyautogui.click(chat_x, chat_y)
                    time.sleep(0.07)

                    # Fast, reliable Ctrl+V for Electron/Chromium editors
                    pyautogui.keyDown("ctrl")
                    time.sleep(0.025)
                    pyautogui.press("v")
                    time.sleep(0.025)
                    pyautogui.keyUp("ctrl")
                    time.sleep(0.09)

                    pyautogui.press("enter")
                    time.sleep(0.08)

                    # Restore cursor position and return immediately to the user's app (e.g., Word)
                    pyautogui.moveTo(prev_pos.x, prev_pos.y)
                    if prev_hwnd and int(prev_hwnd) != ag_hwnd:
                        try:
                            engine_stub.focus_window(hwnd=int(prev_hwnd), action="focus")
                        except Exception:
                            pass

                    _dbg("Dispatch OK")
                    preview = text if len(text) <= 28 else text[:25] + "..."
                    bridge.dispatch_finished.emit(True, preview)
                except Exception as exc:
                    _dbg(f"Dispatch error: {exc!r}")
                    bridge.dispatch_finished.emit(False, str(exc)[:40])
                finally:
                    state["dispatching"] = False
                    time.sleep(0.20)
                    try:
                        if prev_clip:
                            pyperclip.copy(prev_clip)
                    except Exception:
                        pass

        threading.Thread(target=_worker, daemon=True).start()

    def _on_dispatch_finished(ok: bool, info: str) -> None:
        if ok:
            bar.set_status(f"Inviato: «{info}»", "#34D399")
            if bar.continuous_mode:
                QTimer.singleShot(1500, lambda: bar.set_status("🔴 In ascolto...", "#38BDF8") if (bar.continuous_mode and not bar.is_speaking and not engine_stub.is_acting) else None)
        else:
            bar.set_status(f"Errore: {info}", "#EF4444")

    def _on_voice_toggled(checked: bool) -> None:
        if checked:
            _clear_stop_flag()
            _capture_foreground_app()
            bar.set_status("🔴 In ascolto...", "#38BDF8")
        else:
            rearm_timer.stop()
            state["awaiting_rearm"] = False
            bar.set_status("UpDive • Pronto", "#38BDF8")

    def _trigger_stop(reason: str) -> None:
        try:
            STOP_FLAG_PATH.write_text(f"{time.time()}|{reason}", encoding="utf-8")
        except Exception:
            pass
        rearm_timer.stop()
        state["awaiting_rearm"] = False
        if bar.voice_btn.isChecked():
            bar.voice_btn.setChecked(False)
        overlay.clear_annotations()
        overlay.set_live_active(True, "#EF4444")
        bar.set_status(f"STOP • {reason}", "#EF4444")

    def _clear_stop_flag() -> None:
        engine_stub.clear_stop()
        try:
            if STOP_FLAG_PATH.exists():
                STOP_FLAG_PATH.unlink()
        except Exception:
            pass

    guard = InputGuard(
        engine=engine_stub,
        on_stop=lambda reason: bridge.stop_triggered.emit(reason),
        on_toggle_bar=lambda: bridge.toggle_bar_triggered.emit(),
    )

    bridge.stop_triggered.connect(_trigger_stop)
    bridge.toggle_bar_triggered.connect(lambda: bar.setVisible(not bar.isVisible()))
    bridge.dispatch_finished.connect(_on_dispatch_finished)

    def _handle_command(msg: dict[str, Any]) -> None:
        cmd = msg.get("cmd", "")
        if cmd == "ping":
            return
        if cmd == "speaking_start":
            bar.set_speaking(True)
            return
        if cmd == "speaking_done":
            # 450ms anti-echo tail so residual room echo is discarded cleanly
            QTimer.singleShot(450, lambda: bar.set_speaking(False))
            return
        if cmd == "acting_start":
            engine_stub.is_acting = True
            state["allow_app_focus_until"] = time.monotonic() + 4.0
            rearm_timer.stop()
            return
        if cmd == "cursor":
            engine_stub.is_acting = True
            engine_stub.ai_moving_until = time.monotonic() + 0.8
            state["allow_app_focus_until"] = time.monotonic() + 2.5
            rearm_timer.stop()
            overlay.show()
            overlay.set_live_active(True, "#38BDF8")
            overlay.update_ai_cursor(
                int(msg.get("x", 0)),
                int(msg.get("y", 0)),
                str(msg.get("kind", "move")),
            )
            if not bar.isVisible():
                bar.show()
            bar.set_status(f"UpDive • {msg.get('kind', 'azione')}", "#38BDF8")
            return
        if cmd == "acting_done":
            engine_stub.is_acting = False
            if bar.continuous_mode and not bar.is_speaking:
                bar.set_status("🔴 In ascolto...", "#38BDF8")
            else:
                bar.set_status("UpDive • Pronto", "#34D399")
            return
        if cmd == "annotate":
            _clear_stop_flag()
            overlay.show()
            overlay.set_live_active(True, "#38BDF8")
            if not bar.isVisible():
                bar.show()
            overlay.add_annotation(
                kind=str(msg.get("kind", "box")),
                x=int(msg.get("x", 100)),
                y=int(msg.get("y", 100)),
                width=int(msg.get("width", 140)),
                height=int(msg.get("height", 48)),
                to_x=int(msg["to_x"]) if msg.get("to_x") is not None else None,
                to_y=int(msg["to_y"]) if msg.get("to_y") is not None else None,
                label=str(msg.get("label", "")),
                color=str(msg.get("color", "#38BDF8")),
                duration=float(msg.get("duration", 6.0)),
            )
            return
        if cmd == "clear":
            overlay.clear_annotations()
            return
        if cmd == "set_overlay":
            visible = bool(msg.get("visible", True))
            active_border = bool(msg.get("active_border", True))
            status = str(msg.get("status", "UpDive • Attivo"))
            if visible:
                _clear_stop_flag()
                overlay.show()
                overlay.set_live_active(active_border, "#38BDF8")
                bar.show()
                bar.set_status(status, "#38BDF8")
            else:
                rearm_timer.stop()
                overlay.clear_annotations()
                overlay.set_live_active(False)
                overlay.hide()
                bar.hide()
            return
        if cmd == "shutdown":
            stop_ipc.set()
            fg_tracker.stop()
            rearm_timer.stop()
            guard.stop()
            try:
                srv.close()
            except Exception:
                pass
            overlay.close()
            bar.close()
            app.quit()

    bridge.command_received.connect(_handle_command)

    bar.stop_clicked.connect(lambda: _trigger_stop("Pulsante STOP"))
    bar.clear_clicked.connect(overlay.clear_annotations)
    bar.voice_toggled.connect(_on_voice_toggled)
    bar.command_submitted.connect(_dispatch_to_antigravity)
    bar.close_clicked.connect(lambda: _handle_command({"cmd": "set_overlay", "visible": False}))

    overlay.show()
    overlay.set_live_active(True, "#38BDF8")
    bar.show()
    guard.start()

    ipc_thread = threading.Thread(target=_ipc_server_loop, args=(srv, bridge, stop_ipc), daemon=True)
    ipc_thread.start()

    stt_thread = threading.Thread(target=_voice_stt_loop, daemon=True)
    stt_thread.start()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

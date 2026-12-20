"""
Skydive Desktop Control — Antigravity MCP Server for Windows (Zero API Key).

Provides screen capture, Windows UI Automation inspection, window management,
application launching, mouse/keyboard control, real-time Skydive visual overlay
(glowing border, dedicated AI cursor, click ripples, on-screen annotations, STOP bar),
and local Windows SAPI5 voice feedback (TTS) over MCP stdio.
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import warnings
from pathlib import Path
from typing import Any, Literal

# Keep stdout strictly clean for MCP JSON-RPC frames
warnings.filterwarnings("ignore")
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="[skydive-desktop] %(levelname)s: %(message)s",
)
logging.getLogger("comtypes").setLevel(logging.ERROR)

from desktop_engine import DesktopEngine, enable_dpi_awareness

enable_dpi_awareness()

import mss
import pyautogui
from mcp.server.mcpserver import MCPServer
from mcp.types import ImageContent, TextContent
from PIL import Image as PILImage

IPC_HOST = "127.0.0.1"
IPC_PORT = 47621
BASE_DIR = Path(__file__).resolve().parent
STOP_FLAG_PATH = BASE_DIR / "skydive_stop.flag"
MUTE_FLAG_PATH = BASE_DIR / "skydive_mute.flag"
OVERLAY_SCRIPT = BASE_DIR / "overlay_daemon.py"

mcp = MCPServer("skydive-desktop")


# ---------------------------------------------------------------------------
# Overlay Companion IPC client
# ---------------------------------------------------------------------------


def _send_overlay_raw(payload: dict[str, Any], timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((IPC_HOST, IPC_PORT), timeout=timeout) as s:
            s.sendall((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
            s.recv(256)
        return True
    except OSError:
        return False


def _ensure_overlay_running() -> bool:
    if _send_overlay_raw({"cmd": "ping"}, timeout=0.25):
        return True
    # Use python.exe with CREATE_NO_WINDOW (not pythonw.exe + DETACHED_PROCESS),
    # because child processes like SpeechRecognition's flac-win32.exe fail with
    # WinError 50 (ERROR_NOT_SUPPORTED) when spawned from a detached pythonw.exe.
    exe = sys.executable
    try:
        subprocess.Popen(
            [exe, str(OVERLAY_SCRIPT)],
            cwd=str(BASE_DIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    except Exception:
        return False

    deadline = time.monotonic() + 7.0
    while time.monotonic() < deadline:
        if _send_overlay_raw({"cmd": "ping"}, timeout=0.5):
            return True
        time.sleep(0.2)
    return False


def _send_overlay(payload: dict[str, Any], auto_launch: bool = True) -> bool:
    if _send_overlay_raw(payload):
        return True
    if auto_launch and _ensure_overlay_running():
        return _send_overlay_raw(payload)
    return False


def _check_user_stop_flag() -> str | None:
    if not STOP_FLAG_PATH.exists():
        return None
    try:
        content = STOP_FLAG_PATH.read_text(encoding="utf-8").strip()
        parts = content.split("|", 1)
        ts = float(parts[0])
        reason = parts[1] if len(parts) > 1 else "STOP premuto"
        # Respect recent stop presses (last 8 seconds), then auto-expire
        if time.time() - ts <= 8.0:
            return reason
        STOP_FLAG_PATH.unlink(missing_ok=True)
    except Exception:
        pass
    return None


def _on_cursor_event(x: int, y: int, kind: str) -> None:
    _send_overlay({"cmd": "cursor", "x": x, "y": y, "kind": kind}, auto_launch=True)


engine = DesktopEngine(on_cursor_event=_on_cursor_event)


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def get_screen_info() -> dict[str, Any]:
    """Return all connected monitors (physical pixel bounds), active window, and current cursor position."""
    info = engine.get_screen_info()
    info["failsafe"] = "Sposta il mouse in (0,0), premi Esc, o clicca STOP sulla barra Skydive."
    return info


@mcp.tool()
def take_screenshot(
    monitor: int = 1,
    region: list[int] | None = None,
    hwnd: int | None = None,
    max_width: int = 1280,
    quality: int = 80,
    save_path: str | None = None,
) -> list[TextContent | ImageContent]:
    """Capture the screen, a specific window (hwnd), or a region [left, top, width, height].

    Returns both the screenshot image and exact coordinate mapping metadata so
    mouse_action and draw_annotation align accurately with physical screen pixels.
    """
    with mss.mss() as sct:
        if hwnd is not None:
            rect = engine.get_window_rect(int(hwnd))
            if rect["width"] <= 0 or rect["height"] <= 0:
                return [
                    TextContent(
                        type="text",
                        text=json.dumps({"error": f"Window {hwnd} has invalid bounds: {rect}"}),
                    )
                ]
            grab_box = {
                "left": rect["left"],
                "top": rect["top"],
                "width": rect["width"],
                "height": rect["height"],
            }
        elif region is not None and len(region) == 4:
            grab_box = {
                "left": int(region[0]),
                "top": int(region[1]),
                "width": max(1, int(region[2])),
                "height": max(1, int(region[3])),
            }
        else:
            if monitor < 0 or monitor >= len(sct.monitors):
                monitor = 1 if len(sct.monitors) > 1 else 0
            grab_box = dict(sct.monitors[monitor])

        shot = sct.grab(grab_box)
        img = PILImage.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    orig_w, orig_h = img.size
    out_img = img
    if max_width > 0 and orig_w > max_width:
        scale = max_width / float(orig_w)
        new_h = max(1, int(round(orig_h * scale)))
        out_img = img.resize((max_width, new_h), PILImage.Resampling.LANCZOS)

    out_w, out_h = out_img.size

    if save_path:
        os.makedirs(os.path.dirname(os.path.abspath(save_path)), exist_ok=True)
        out_img.save(save_path)

    buf = io.BytesIO()
    q = max(20, min(95, int(quality)))
    out_img.save(buf, format="JPEG", quality=q, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    cx, cy = pyautogui.position()
    meta = {
        "capture_origin": {"left": grab_box["left"], "top": grab_box["top"]},
        "original_size": {"width": orig_w, "height": orig_h},
        "image_size": {"width": out_w, "height": out_h},
        "scale_to_screen": {
            "x": round(orig_w / float(out_w), 4),
            "y": round(orig_h / float(out_h), 4),
        },
        "coordinate_formula": "screen_x = capture_origin.left + image_x * scale_to_screen.x",
        "cursor": {"x": int(cx), "y": int(cy)},
        "saved_to": save_path,
    }

    return [
        TextContent(type="text", text=json.dumps(meta, ensure_ascii=False)),
        ImageContent(type="image", data=b64, mimeType="image/jpeg"),
    ]


@mcp.tool()
def list_windows(include_minimized: bool = False) -> dict[str, Any]:
    """List visible top-level desktop windows with hwnd, title, process, pid, bounds, and active state."""
    return engine.list_windows(include_minimized=include_minimized)


@mcp.tool()
def focus_window(
    title_substring: str | None = None,
    hwnd: int | None = None,
    action: Literal["focus", "minimize", "maximize", "restore", "close"] = "focus",
) -> dict[str, Any]:
    """Focus, minimize, maximize, restore, or close a desktop window by hwnd or title/process substring."""
    stopped = _check_user_stop_flag()
    if stopped:
        return {"ok": False, "error": f"Interrotto dall'utente: {stopped}"}
    engine.clear_stop()
    _send_overlay({"cmd": "acting_start"}, auto_launch=False)
    res = engine.focus_window(title_substring=title_substring, hwnd=hwnd, action=action)
    _send_overlay({"cmd": "acting_done"}, auto_launch=False)
    return res


@mcp.tool()
def launch_app(
    command: str,
    args: list[str] | None = None,
    wait_seconds: float = 0.8,
) -> dict[str, Any]:
    """Launch an installed Windows application, executable, file, or protocol URI (e.g. 'notepad.exe', 'calc.exe')."""
    stopped = _check_user_stop_flag()
    if stopped:
        return {"ok": False, "error": f"Interrotto dall'utente: {stopped}"}
    engine.clear_stop()
    _send_overlay({"cmd": "acting_start"}, auto_launch=False)
    res = engine.launch_app(command=command, args=args, wait_seconds=wait_seconds)
    _send_overlay({"cmd": "acting_done"}, auto_launch=False)
    return res


@mcp.tool()
def inspect_ui_tree(
    hwnd: int | None = None,
    title_substring: str | None = None,
    max_depth: int = 4,
    max_elements: int = 120,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """Inspect interactive UI elements of a Windows application using Windows UI Automation (UIA).

    Returns element names, control types, automation IDs, bounding boxes, and center (x, y)
    physical screen coordinates ready for mouse_action and draw_annotation.
    """
    engine.clear_stop()
    return engine.inspect_ui_tree(
        hwnd=hwnd,
        title_substring=title_substring,
        max_depth=max_depth,
        max_elements=max_elements,
        timeout_seconds=timeout_seconds,
    )


@mcp.tool()
def mouse_action(
    action: Literal["move", "click", "double_click", "right_click", "drag", "scroll"],
    x: int | None = None,
    y: int | None = None,
    button: Literal["left", "right", "middle"] = "left",
    clicks: int = 1,
    to_x: int | None = None,
    to_y: int | None = None,
    scroll_amount: int = 0,
    duration: float = 0.14,
) -> dict[str, Any]:
    """Perform a mouse action in physical screen coordinates while showing the Skydive AI cursor & click ripple."""
    stopped = _check_user_stop_flag()
    if stopped:
        return {"ok": False, "error": f"Interrotto dall'utente: {stopped}"}
    engine.clear_stop()
    res = engine.mouse_action(
        action=action,
        x=x,
        y=y,
        button=button,
        clicks=clicks,
        to_x=to_x,
        to_y=to_y,
        scroll_amount=scroll_amount,
        duration=duration,
    )
    _send_overlay({"cmd": "acting_done"}, auto_launch=False)
    return res


@mcp.tool()
def keyboard_action(
    action: Literal["type_text", "press_key", "hotkey"],
    text: str | None = None,
    keys: list[str] | None = None,
    press_enter: bool = False,
    use_clipboard: bool = True,
) -> dict[str, Any]:
    """Perform keyboard input (type_text with Italian Unicode support, press_key, or hotkey)."""
    stopped = _check_user_stop_flag()
    if stopped:
        return {"ok": False, "error": f"Interrotto dall'utente: {stopped}"}
    engine.clear_stop()
    _send_overlay({"cmd": "acting_start"}, auto_launch=False)
    res = engine.keyboard_action(
        action=action,
        text=text,
        keys=keys,
        press_enter=press_enter,
        use_clipboard=use_clipboard,
    )
    _send_overlay({"cmd": "acting_done"}, auto_launch=False)
    return res


@mcp.tool()
def draw_annotation(
    kind: Literal["box", "circle", "arrow", "label"] = "box",
    x: int = 100,
    y: int = 100,
    width: int = 140,
    height: int = 48,
    to_x: int | None = None,
    to_y: int | None = None,
    label: str = "",
    color: str = "#38BDF8",
    duration: float = 6.0,
) -> dict[str, Any]:
    """Draw a Skydive visual annotation (box, circle, arrow, or text label) on the transparent desktop overlay."""
    ok = _send_overlay(
        {
            "cmd": "annotate",
            "kind": kind,
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "to_x": to_x,
            "to_y": to_y,
            "label": label,
            "color": color,
            "duration": duration,
        },
        auto_launch=True,
    )
    return {"ok": ok, "kind": kind, "x": x, "y": y, "label": label}


@mcp.tool()
def clear_annotations() -> dict[str, Any]:
    """Clear all visual annotations currently displayed on the Skydive overlay."""
    ok = _send_overlay({"cmd": "clear"}, auto_launch=False)
    return {"ok": ok}


@mcp.tool()
def set_overlay(
    visible: bool = True,
    status: str = "Antigravity Skydive • Attivo",
    active_border: bool = True,
) -> dict[str, Any]:
    """Show or hide the Skydive transparent overlay, glowing screen border, and compact STOP/Voice bar."""
    if visible and STOP_FLAG_PATH.exists():
        STOP_FLAG_PATH.unlink(missing_ok=True)
    ok = _send_overlay(
        {
            "cmd": "set_overlay",
            "visible": visible,
            "status": status,
            "active_border": active_border,
        },
        auto_launch=visible,
    )
    return {"ok": ok, "visible": visible, "status": status}


@mcp.tool()
def speak(text: str) -> dict[str, Any]:
    """Speak a short message aloud using native Windows SAPI5 COM (zero API key, non-blocking, anti-echo)."""
    msg = (text or "").strip()
    if not msg:
        return {"ok": False, "error": "Empty text"}
    if MUTE_FLAG_PATH.exists():
        return {"ok": True, "muted": True, "spoken_length": 0}

    def _speak_worker() -> None:
        _send_overlay({"cmd": "speaking_start"}, auto_launch=False)
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            try:
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                try:
                    for v in voice.GetVoices():
                        desc = (v.GetDescription() or "").lower()
                        if "elsa" in desc or "italian" in desc or "cosimo" in desc:
                            voice.Voice = v
                            break
                except Exception:
                    pass
                voice.Volume = 100
                voice.Rate = 1
                voice.Speak(msg)
            finally:
                pythoncom.CoUninitialize()
        except Exception:
            pass
        finally:
            _send_overlay({"cmd": "speaking_done"}, auto_launch=False)

    try:
        threading.Thread(target=_speak_worker, daemon=True).start()
        return {"ok": True, "spoken_length": len(msg)}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@mcp.tool()
def wait(seconds: float = 1.0) -> dict[str, Any]:
    """Pause briefly to let an application open, render, or complete a transition (0.1 to 15 seconds)."""
    engine.clear_stop()
    return engine.wait(seconds=seconds)


if __name__ == "__main__":
    mcp.run(transport="stdio")

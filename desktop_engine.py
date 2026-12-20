"""
Shared Windows Desktop Automation Engine for Skydive Desktop & Antigravity MCP.

DPI-aware screen capture, Win32 window management, Windows UI Automation,
mouse/keyboard input with Italian Unicode support, and instant abort/override hooks.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import io
import os
import subprocess
import threading
import time
import warnings
from typing import Any, Callable, Literal

warnings.filterwarnings("ignore")


def enable_dpi_awareness() -> None:
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


enable_dpi_awareness()

import mss
import psutil
import pyautogui
import pyperclip
from PIL import Image as PILImage

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.04

user32 = ctypes.windll.user32

SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9
WM_CLOSE = 0x0010
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


INTERACTIVE_TYPES = {
    "Button",
    "Edit",
    "Document",
    "MenuItem",
    "TabItem",
    "CheckBox",
    "RadioButton",
    "ComboBox",
    "ListItem",
    "Hyperlink",
    "TreeItem",
    "Slider",
    "SplitButton",
    "DataItem",
    "Text",
    "ToolBar",
}


class DesktopEngine:
    """Thread-safe Windows desktop controller with instant cancellation and visual hooks."""

    def __init__(
        self,
        on_cursor_event: Callable[[int, int, str], None] | None = None,
    ) -> None:
        self.stop_event = threading.Event()
        self.ai_moving_until: float = 0.0
        self.is_acting: bool = False
        self._on_cursor_event = on_cursor_event

    def request_stop(self) -> None:
        self.stop_event.set()
        self.is_acting = False

    def clear_stop(self) -> None:
        self.stop_event.clear()

    def _check_stopped(self) -> None:
        if self.stop_event.is_set():
            raise RuntimeError("Azione interrotta dall'utente (Stop / Override).")

    def _mark_ai_mouse(self, duration: float = 0.35) -> None:
        self.ai_moving_until = max(self.ai_moving_until, time.monotonic() + duration + 0.25)

    def _emit_cursor(self, x: int, y: int, kind: str) -> None:
        if self._on_cursor_event:
            try:
                self._on_cursor_event(int(x), int(y), kind)
            except Exception:
                pass

    # -- Win32 helpers --

    @staticmethod
    def get_window_text(hwnd: int) -> str:
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    @staticmethod
    def get_window_rect(hwnd: int) -> dict[str, int]:
        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return {
            "left": rect.left,
            "top": rect.top,
            "right": rect.right,
            "bottom": rect.bottom,
            "width": max(0, rect.right - rect.left),
            "height": max(0, rect.bottom - rect.top),
        }

    @staticmethod
    def get_window_pid_and_process(hwnd: int) -> tuple[int, str]:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_val = int(pid.value)
        proc_name = ""
        if pid_val:
            try:
                proc_name = psutil.Process(pid_val).name()
            except Exception:
                proc_name = ""
        return pid_val, proc_name

    def enumerate_windows(self, include_minimized: bool = False) -> list[dict[str, Any]]:
        foreground = user32.GetForegroundWindow()
        results: list[dict[str, Any]] = []

        def _callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            title = self.get_window_text(hwnd).strip()
            if not title or title in ("SkydiveOverlay", "SkydiveBar"):
                return True
            is_minimized = bool(user32.IsIconic(hwnd))
            if is_minimized and not include_minimized:
                return True
            rect = self.get_window_rect(hwnd)
            if not is_minimized and (rect["width"] < 20 or rect["height"] < 20):
                return True
            pid, proc_name = self.get_window_pid_and_process(hwnd)
            results.append(
                {
                    "hwnd": int(hwnd),
                    "title": title,
                    "process": proc_name,
                    "pid": pid,
                    "rect": rect,
                    "is_active": int(hwnd) == int(foreground),
                    "is_minimized": is_minimized,
                }
            )
            return True

        user32.EnumWindows(WNDENUMPROC(_callback), 0)
        return results

    def resolve_hwnd(self, hwnd: int | None, title_substring: str | None) -> int | None:
        if hwnd is not None:
            return int(hwnd)
        if title_substring:
            needle = title_substring.lower()
            windows = self.enumerate_windows(include_minimized=True)
            for w in windows:
                if needle in w["title"].lower():
                    return w["hwnd"]
            for w in windows:
                if needle in w["process"].lower():
                    return w["hwnd"]
            return None
        fg = user32.GetForegroundWindow()
        return int(fg) if fg else None

    def force_focus_hwnd(self, hwnd: int) -> bool:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.keybd_event(VK_MENU, 0, 0, 0)
        user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        user32.BringWindowToTop(hwnd)
        ok = bool(user32.SetForegroundWindow(hwnd))
        time.sleep(0.08)
        return ok or int(user32.GetForegroundWindow()) == int(hwnd)

    # -- Public tool methods --

    def get_screen_info(self) -> dict[str, Any]:
        with mss.mss() as sct:
            monitors = [
                {
                    "index": idx,
                    "label": "all_monitors_virtual" if idx == 0 else f"monitor_{idx}",
                    "left": mon["left"],
                    "top": mon["top"],
                    "width": mon["width"],
                    "height": mon["height"],
                }
                for idx, mon in enumerate(sct.monitors)
            ]
        cx, cy = pyautogui.position()
        fg = user32.GetForegroundWindow()
        return {
            "monitors": monitors,
            "cursor": {"x": int(cx), "y": int(cy)},
            "active_window": {
                "hwnd": int(fg) if fg else None,
                "title": self.get_window_text(fg) if fg else "",
            },
        }

    def capture_screen_jpeg(
        self,
        monitor: int = 1,
        max_width: int = 1024,
        quality: int = 65,
    ) -> tuple[bytes, dict[str, Any]]:
        with mss.mss() as sct:
            if monitor < 0 or monitor >= len(sct.monitors):
                monitor = 1 if len(sct.monitors) > 1 else 0
            grab_box = dict(sct.monitors[monitor])
            shot = sct.grab(grab_box)
            img = PILImage.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

        orig_w, orig_h = img.size
        out_img = img
        if max_width > 0 and orig_w > max_width:
            scale = max_width / float(orig_w)
            out_img = img.resize((max_width, max(1, int(round(orig_h * scale)))), PILImage.Resampling.BILINEAR)

        buf = io.BytesIO()
        out_img.save(buf, format="JPEG", quality=max(25, min(95, int(quality))))
        meta = {
            "left": grab_box["left"],
            "top": grab_box["top"],
            "orig_width": orig_w,
            "orig_height": orig_h,
            "width": out_img.size[0],
            "height": out_img.size[1],
            "scale_x": round(orig_w / float(out_img.size[0]), 4),
            "scale_y": round(orig_h / float(out_img.size[1]), 4),
        }
        return buf.getvalue(), meta

    def list_windows(self, include_minimized: bool = False) -> dict[str, Any]:
        wins = self.enumerate_windows(include_minimized=include_minimized)
        return {"count": len(wins), "windows": wins}

    def focus_window(
        self,
        title_substring: str | None = None,
        hwnd: int | None = None,
        action: Literal["focus", "minimize", "maximize", "restore", "close"] = "focus",
    ) -> dict[str, Any]:
        self._check_stopped()
        target = self.resolve_hwnd(hwnd, title_substring)
        if not target:
            return {"ok": False, "error": f"Finestra non trovata (hwnd={hwnd}, title={title_substring!r})"}
        title = self.get_window_text(target)
        if action == "focus":
            focused = self.force_focus_hwnd(target)
            return {"ok": True, "action": action, "hwnd": target, "title": title, "focused": focused}
        if action == "minimize":
            user32.ShowWindow(target, SW_MINIMIZE)
            return {"ok": True, "action": action, "hwnd": target, "title": title}
        if action == "maximize":
            user32.ShowWindow(target, SW_MAXIMIZE)
            self.force_focus_hwnd(target)
            return {"ok": True, "action": action, "hwnd": target, "title": title}
        if action == "restore":
            user32.ShowWindow(target, SW_RESTORE)
            self.force_focus_hwnd(target)
            return {"ok": True, "action": action, "hwnd": target, "title": title}
        if action == "close":
            user32.PostMessageW(target, WM_CLOSE, 0, 0)
            return {"ok": True, "action": action, "hwnd": target, "title": title}
        return {"ok": False, "error": f"Azione non valida: {action}"}

    def launch_app(
        self,
        command: str,
        args: list[str] | None = None,
        wait_seconds: float = 0.8,
    ) -> dict[str, Any]:
        self._check_stopped()
        cmd = command.strip()
        if not cmd:
            return {"ok": False, "error": "Comando vuoto"}
        try:
            if not args and (
                cmd.startswith(("http://", "https://", "ms-settings:"))
                or (os.path.exists(cmd) and not cmd.lower().endswith((".exe", ".bat", ".cmd", ".com")))
            ):
                os.startfile(cmd)  # type: ignore[attr-defined]
                pid = None
            else:
                proc = subprocess.Popen(
                    [cmd] + (args or []),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                )
                pid = proc.pid
        except FileNotFoundError:
            try:
                os.startfile(cmd)  # type: ignore[attr-defined]
                pid = None
            except Exception as exc:
                return {"ok": False, "error": f"Impossibile avviare {cmd!r}: {exc}"}
        except Exception as exc:
            return {"ok": False, "error": f"Impossibile avviare {cmd!r}: {exc}"}

        self.wait(wait_seconds)
        return {"ok": True, "command": cmd, "args": args or [], "pid": pid}

    def inspect_ui_tree(
        self,
        hwnd: int | None = None,
        title_substring: str | None = None,
        max_depth: int = 4,
        max_elements: int = 90,
        timeout_seconds: float = 4.0,
    ) -> dict[str, Any]:
        from pywinauto import Desktop

        self._check_stopped()
        target = self.resolve_hwnd(hwnd, title_substring)
        if not target:
            return {"ok": False, "error": f"Finestra non trovata (hwnd={hwnd}, title={title_substring!r})"}

        title = self.get_window_text(target)
        max_depth = max(1, min(7, int(max_depth)))
        max_elements = max(10, min(200, int(max_elements)))
        deadline = time.monotonic() + max(1.0, min(10.0, float(timeout_seconds)))

        elements: list[dict[str, Any]] = []
        truncated = False

        try:
            win = Desktop(backend="uia").window(handle=target)
            root_wrapper = win.wrapper_object()

            def _walk(ctrl: Any, depth: int) -> None:
                nonlocal truncated
                if len(elements) >= max_elements or time.monotonic() > deadline or self.stop_event.is_set():
                    truncated = True
                    return
                if depth > max_depth:
                    return
                try:
                    children = ctrl.children()
                except Exception:
                    return
                for child in children:
                    if len(elements) >= max_elements or time.monotonic() > deadline or self.stop_event.is_set():
                        truncated = True
                        return
                    try:
                        info = child.element_info
                        ctype = info.control_type or ""
                        name = (info.name or "").strip()
                        auto_id = (info.automation_id or "").strip()
                        rect = child.rectangle()
                        w = rect.right - rect.left
                        h = rect.bottom - rect.top
                        if w > 0 and h > 0 and (ctype in INTERACTIVE_TYPES or name or auto_id):
                            elements.append(
                                {
                                    "control_type": ctype,
                                    "name": name[:100],
                                    "automation_id": auto_id[:60],
                                    "rect": [rect.left, rect.top, rect.right, rect.bottom],
                                    "center": [
                                        int((rect.left + rect.right) / 2),
                                        int((rect.top + rect.bottom) / 2),
                                    ],
                                }
                            )
                    except Exception:
                        pass
                    if depth < max_depth:
                        _walk(child, depth + 1)

            _walk(root_wrapper, 1)
        except Exception as exc:
            return {"ok": False, "hwnd": target, "title": title, "error": str(exc)}

        return {
            "ok": True,
            "hwnd": target,
            "title": title,
            "window_rect": self.get_window_rect(target),
            "element_count": len(elements),
            "truncated": truncated,
            "elements": elements,
        }

    def mouse_action(
        self,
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
        self._check_stopped()
        dur = max(0.0, min(1.5, float(duration)))
        self.is_acting = True
        try:
            if x is not None and y is not None:
                self._emit_cursor(int(x), int(y), action)
            self._mark_ai_mouse(dur)

            if action == "move":
                if x is None or y is None:
                    return {"ok": False, "error": "x e y obbligatori per move"}
                pyautogui.moveTo(int(x), int(y), duration=dur)
            elif action == "click":
                if x is not None and y is not None:
                    pyautogui.click(int(x), int(y), clicks=max(1, int(clicks)), button=button, duration=dur)
                else:
                    pyautogui.click(clicks=max(1, int(clicks)), button=button)
            elif action == "double_click":
                if x is not None and y is not None:
                    pyautogui.doubleClick(int(x), int(y), button=button, duration=dur)
                else:
                    pyautogui.doubleClick(button=button)
            elif action == "right_click":
                if x is not None and y is not None:
                    pyautogui.rightClick(int(x), int(y), duration=dur)
                else:
                    pyautogui.rightClick()
            elif action == "drag":
                if x is None or y is None or to_x is None or to_y is None:
                    return {"ok": False, "error": "x, y, to_x, to_y obbligatori per drag"}
                self._mark_ai_mouse(dur + 0.3)
                pyautogui.moveTo(int(x), int(y), duration=min(dur, 0.15))
                self._emit_cursor(int(to_x), int(to_y), "drag")
                pyautogui.dragTo(int(to_x), int(to_y), duration=max(0.15, dur), button=button)
            elif action == "scroll":
                if x is not None and y is not None:
                    pyautogui.moveTo(int(x), int(y), duration=min(dur, 0.12))
                pyautogui.scroll(int(scroll_amount))
            else:
                return {"ok": False, "error": f"Azione mouse non valida: {action}"}
        except pyautogui.FailSafeException:
            self.request_stop()
            return {"ok": False, "error": "Interrotto da FailSafe (mouse in angolo 0,0)."}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            self.is_acting = False

        cx, cy = pyautogui.position()
        return {"ok": True, "action": action, "cursor": {"x": int(cx), "y": int(cy)}}

    def keyboard_action(
        self,
        action: Literal["type_text", "press_key", "hotkey"],
        text: str | None = None,
        keys: list[str] | None = None,
        press_enter: bool = False,
        use_clipboard: bool = True,
    ) -> dict[str, Any]:
        self._check_stopped()
        self.is_acting = True
        try:
            if action == "type_text":
                if text is None:
                    return {"ok": False, "error": "text obbligatorio per type_text"}
                if use_clipboard:
                    prev_clip: str | None = None
                    try:
                        prev_clip = pyperclip.paste()
                    except Exception:
                        prev_clip = None
                    try:
                        pyperclip.copy(text)
                        time.sleep(0.06)
                        pyautogui.keyDown("ctrl")
                        time.sleep(0.04)
                        pyautogui.press("v")
                        time.sleep(0.04)
                        pyautogui.keyUp("ctrl")
                        time.sleep(0.28)
                    finally:
                        if prev_clip is not None:
                            try:
                                pyperclip.copy(prev_clip)
                            except Exception:
                                pass
                else:
                    pyautogui.write(text, interval=0.015)
                if press_enter:
                    pyautogui.press("enter")
                return {"ok": True, "action": action, "length": len(text), "press_enter": press_enter}

            if action == "press_key":
                key_name = (keys[0] if keys else text or "").strip()
                if not key_name:
                    return {"ok": False, "error": "Specifica il tasto in keys o text"}
                pyautogui.press(key_name)
                return {"ok": True, "action": action, "key": key_name}

            if action == "hotkey":
                if not keys:
                    return {"ok": False, "error": "keys obbligatorio per hotkey"}
                cleaned = [k.strip().lower() for k in keys if k and k.strip()]
                pyautogui.hotkey(*cleaned)
                return {"ok": True, "action": action, "keys": cleaned}

            return {"ok": False, "error": f"Azione tastiera non valida: {action}"}
        except pyautogui.FailSafeException:
            self.request_stop()
            return {"ok": False, "error": "Interrotto da FailSafe."}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            self.is_acting = False

    def wait(self, seconds: float = 0.8) -> dict[str, Any]:
        clamped = max(0.05, min(15.0, float(seconds)))
        end = time.monotonic() + clamped
        while time.monotonic() < end:
            self._check_stopped()
            time.sleep(min(0.05, max(0.0, end - time.monotonic())))
        return {"ok": True, "waited_seconds": clamped}

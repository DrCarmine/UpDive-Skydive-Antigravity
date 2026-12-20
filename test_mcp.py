"""
End-to-end test for the Skydive Desktop Control MCP server.
Connects over real MCP stdio transport, lists tools, exercises screen info,
window listing, screenshot capture, launching Notepad, UI Automation inspection,
Unicode typing, verification screenshot, and clean teardown.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

WORKSPACE = Path(__file__).resolve().parent
PYTHON_EXE = WORKSPACE / ".venv" / "Scripts" / "python.exe"
SERVER_PY = WORKSPACE / "server.py"
TEST_SHOT = WORKSPACE / "test_verification_screenshot.jpg"


def _parse_text_result(result) -> object:
    texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
    if not texts:
        return None
    raw = texts[0]
    try:
        return json.loads(raw)
    except Exception:
        return raw


async def run_tests() -> None:
    server_params = StdioServerParameters(
        command=str(PYTHON_EXE),
        args=[str(SERVER_PY)],
    )

    print("1) Connecting to skydive-desktop MCP server over stdio...")
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools_resp = await session.list_tools()
            tool_names = sorted(t.name for t in tools_resp.tools)
            print(f"   OK - Discovered {len(tool_names)} tools: {tool_names}")
            expected = {
                "focus_window",
                "get_screen_info",
                "inspect_ui_tree",
                "keyboard_action",
                "launch_app",
                "list_windows",
                "mouse_action",
                "take_screenshot",
                "wait",
            }
            missing = expected - set(tool_names)
            assert not missing, f"Missing expected tools: {missing}"

            print("2) Testing get_screen_info...")
            res = await session.call_tool("get_screen_info", {})
            screen_info = _parse_text_result(res)
            assert isinstance(screen_info, dict) and screen_info.get("monitors"), f"Bad screen_info: {screen_info}"
            print(f"   OK - Monitors: {len(screen_info['monitors']) - 1}, Cursor: {screen_info['cursor']}")

            print("3) Testing list_windows...")
            res = await session.call_tool("list_windows", {"include_minimized": False})
            win_data = _parse_text_result(res)
            assert isinstance(win_data, dict) and isinstance(win_data.get("windows"), list), f"Bad windows: {win_data}"
            windows = win_data["windows"]
            print(f"   OK - Visible windows: {len(windows)}")

            print("4) Testing take_screenshot (monitor 1)...")
            res = await session.call_tool("take_screenshot", {"monitor": 1, "max_width": 960})
            meta = _parse_text_result(res)
            images = [c for c in res.content if getattr(c, "type", None) == "image"]
            assert images and len(images[0].data) > 1000, "Screenshot image missing or too small"
            print(f"   OK - Screenshot captured: {meta['image_size']} (orig {meta['original_size']}), b64 len={len(images[0].data)}")

            print("5) Testing launch_app (notepad.exe) + focus_window + inspect_ui_tree...")
            before_data = _parse_text_result(await session.call_tool("list_windows", {"include_minimized": True}))
            before_windows = before_data["windows"]
            before_hwnds = {w["hwnd"] for w in before_windows if isinstance(w, dict)}

            launch_res = _parse_text_result(
                await session.call_tool("launch_app", {"command": "notepad.exe", "wait_seconds": 1.5})
            )
            assert launch_res and launch_res.get("ok"), f"launch_app failed: {launch_res}"

            after_data = _parse_text_result(await session.call_tool("list_windows", {"include_minimized": True}))
            after_windows = after_data["windows"]
            notepad_win = None
            for w in after_windows:
                if not isinstance(w, dict):
                    continue
                if w["hwnd"] not in before_hwnds and (
                    "notepad" in w["process"].lower()
                    or "blocco note" in w["title"].lower()
                    or "notepad" in w["title"].lower()
                ):
                    notepad_win = w
                    break
            if notepad_win is None:
                # Windows 11 Notepad may reuse an existing process/tabbed window
                for w in after_windows:
                    if isinstance(w, dict) and (
                        "notepad" in w["process"].lower()
                        or "blocco note" in w["title"].lower()
                        or "notepad" in w["title"].lower()
                    ):
                        notepad_win = w
                        break

            assert notepad_win is not None, "Could not locate Notepad window after launch"
            hwnd = notepad_win["hwnd"]
            print(f"   OK - Notepad window found: hwnd={hwnd}, title={notepad_win['title']!r}")

            focus_res = _parse_text_result(await session.call_tool("focus_window", {"hwnd": hwnd, "action": "focus"}))
            assert focus_res and focus_res.get("ok"), f"focus_window failed: {focus_res}"

            ui_res = _parse_text_result(
                await session.call_tool("inspect_ui_tree", {"hwnd": hwnd, "max_depth": 4, "max_elements": 60})
            )
            assert ui_res and ui_res.get("ok") and ui_res.get("element_count", 0) > 0, f"inspect_ui_tree failed: {ui_res}"
            print(f"   OK - UI Automation inspected {ui_res['element_count']} elements in Notepad")

            # Click inside the editor area if found (Document or Edit control), else center of window
            edit_center = None
            for el in ui_res["elements"]:
                if el.get("control_type") in ("Document", "Edit"):
                    edit_center = el["center"]
                    break
            if edit_center is None:
                r = notepad_win["rect"]
                edit_center = [r["left"] + r["width"] // 2, r["top"] + r["height"] // 2]

            print("6) Opening a fresh Notepad tab (Ctrl+N), clicking editor, and typing Italian Unicode...")
            await session.call_tool("keyboard_action", {"action": "hotkey", "keys": ["ctrl", "n"]})
            await session.call_tool("wait", {"seconds": 0.4})
            click_res = _parse_text_result(
                await session.call_tool("mouse_action", {"action": "click", "x": edit_center[0], "y": edit_center[1]})
            )
            assert click_res and click_res.get("ok"), f"mouse_action failed: {click_res}"

            test_text = "Test Skydive Desktop Plugin OK! Accenti: àèìòù €"
            type_res = _parse_text_result(
                await session.call_tool(
                    "keyboard_action",
                    {"action": "type_text", "text": test_text, "press_enter": True, "use_clipboard": True},
                )
            )
            assert type_res and type_res.get("ok"), f"keyboard_action failed: {type_res}"

            await session.call_tool("wait", {"seconds": 0.4})
            shot_res = await session.call_tool(
                "take_screenshot", {"hwnd": hwnd, "max_width": 960, "save_path": str(TEST_SHOT)}
            )
            shot_meta = _parse_text_result(shot_res)
            assert TEST_SHOT.exists() and TEST_SHOT.stat().st_size > 1000, "Verification screenshot not saved"
            print(f"   OK - Notepad screenshot saved to {TEST_SHOT} ({TEST_SHOT.stat().st_size} bytes)")

            print("7) Cleaning up only the test tab (select all, delete, Ctrl+W)...")
            await session.call_tool("keyboard_action", {"action": "hotkey", "keys": ["ctrl", "a"]})
            await session.call_tool("keyboard_action", {"action": "press_key", "keys": ["backspace"]})
            await session.call_tool("wait", {"seconds": 0.2})
            await session.call_tool("keyboard_action", {"action": "hotkey", "keys": ["ctrl", "w"]})
            print("   OK - Cleanup complete!")

            print("\nALL MCP END-TO-END TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(run_tests())

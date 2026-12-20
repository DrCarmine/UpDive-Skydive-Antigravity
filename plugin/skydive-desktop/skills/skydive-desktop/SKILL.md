---
name: skydive-desktop
description: Control the local Windows desktop and installed applications via the skydive-desktop MCP server with live Skydive visual overlay (glowing border, dedicated AI cursor, annotations, STOP bar), UI Automation, screenshots, mouse/keyboard, and local Windows TTS. Use whenever the user asks to interact with native desktop apps or automate GUI workflows on Windows.
---

# Skydive Desktop Control Workflow (Antigravity MCP — Zero API Key)

Use the `skydive-desktop` MCP tools to observe, annotate, and control native Windows applications accurately and safely.

## Recommended Loop

1. **Orient first**: Call `list_windows` and/or `get_screen_info` to see what is open and what monitors exist.
2. **Show visual feedback**:
   - `mouse_action` automatically displays the Skydive glowing screen border, dedicated `"Skydive"` AI cursor, click ripples, and compact STOP/Voice bar.
   - Use `draw_annotation(kind="box"|"circle"|"arrow"|"label", x, y, ...)` to highlight buttons, menus, or guide the user on screen!
   - Use `set_overlay(visible=False)` when a workflow is finished if the user wants the screen clear.
   - Use `speak(text=...)` at the end of every turn during an active Skydive session to deliver a concise 1–2 sentence spoken summary (local Windows SAPI5 TTS, zero API key, automatic anti-echo + mute button `🔊`/`🔇` on the floating bar).
3. **Focus or launch the target app**:
   - If the app is already open, call `focus_window(title_substring=...)` or `focus_window(hwnd=...)`.
   - If not open, call `launch_app(command=...)` and then `list_windows` to get its `hwnd`.
4. **Prefer UI Automation before guessing pixels**:
   - Call `inspect_ui_tree(hwnd=...)` to get exact element names, control types, and `center: [x, y]` physical screen coordinates.
   - Combine with `take_screenshot(hwnd=...)` or `take_screenshot(monitor=1)` whenever visual layout matters.
5. **Act cleanly & verify**:
   - Use `mouse_action` for clicks, drags, and scrolling.
   - Use `keyboard_action(action="type_text", text=..., use_clipboard=True)` for Italian/Unicode text.
   - Verify significant changes with `take_screenshot` or `inspect_ui_tree`.

## Safety & User Control

- **Ask before irreversible actions**: Always confirm with the user before clicking Send/Submit on emails or messages, deleting files, confirming financial transactions, changing system security settings, or closing unsaved work.
- **Instant STOP**: The user can press `Esc`, click **`■ STOP (Esc)`** on the floating bar, move the mouse during an action, or move the mouse to `(0, 0)` to halt automation immediately. If a tool returns `"Interrotto dall'utente"`, stop immediately and check in with the user.

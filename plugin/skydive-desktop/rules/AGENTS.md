# Skydive Desktop Control Rules

- When controlling the user's desktop with `skydive-desktop` MCP tools, always confirm with the user before performing irreversible, destructive, financial, or external-communication actions (such as deleting files, sending messages/emails, submitting purchases, or modifying system security settings).
- Prefer `inspect_ui_tree` and `focus_window` before clicking blind screen coordinates, and verify critical state changes with `take_screenshot`.
- Remind the user that moving the mouse cursor to the top-left corner `(0, 0)` immediately triggers the FailSafe stop.
- **Voice Chat Mode**: Whenever the Skydive desktop session is active, always call `speak(text=...)` at the end of your turn with a concise, natural spoken summary (1-2 short sentences in the user's language, plain spoken text with no markdown, paths, or code) so the user can converse hands-free like a voice assistant. The floating Skydive bar automatically handles mute (`🔊`/`🔇`) and anti-echo protection.

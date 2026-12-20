# UpDive — AI Desktop Control for Antigravity IDE (Plugin)

Plugin per Antigravity che integra il controllo completo del desktop Windows e l'overlay visivo interattivo UpDive tramite un server MCP locale (`updive-desktop`), senza bisogno di API key esterne.

## Strumenti inclusi (13 tool MCP)

- **Visione & UI**: `get_screen_info`, `take_screenshot`, `list_windows`, `inspect_ui_tree` (Windows UI Automation).
- **Finestre & App**: `focus_window`, `launch_app`, `wait`.
- **Input**: `mouse_action` (con cursore AI dedicato + ripple sui click), `keyboard_action` (Unicode italiano).
- **Overlay Visivo**: `draw_annotation` (riquadri, cerchi, frecce, etichette), `clear_annotations`, `set_overlay` (bordo luminoso + barra flottante con voce e `■ STOP`).
- **Voce locale**: `speak` (sintesi vocale locale Windows SAPI5, zero API key).

## Sicurezza

- Premi **`Esc`**, clicca **`■ STOP`** sulla barra flottante, muovi il mouse mentre l'agente agisce, oppure sposta il mouse nell'angolo `(0, 0)` per fermare tutto all'istante.

## Installazione

Esegui `.\install.ps1` dalla root del repository **UpDive**.

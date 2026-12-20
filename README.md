# Skydive for Antigravity IDE (UpDive) — Open-Source AI Desktop Control

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)](https://github.com/DrCarmine/UpDive-Skydive-Antigravity)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://github.com/DrCarmine/UpDive-Skydive-Antigravity)
[![MCP](https://img.shields.io/badge/Protocol-MCP%2013%20Tools-38BDF8)](https://github.com/DrCarmine/UpDive-Skydive-Antigravity)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E.svg)](LICENSE)

> **Language / Lingua**: [English](#-english) • [Italiano](#-italiano)

![UpDive Overlay & Floating Bar Demo](assets/updive_demo.png)

### Live Demo / Demo dal vivo
* **Watch Demo Video (MP4 — 1920×1200, English PowerPoint created live)**: [UpDive_Demo_EN.mp4](https://github.com/DrCarmine/UpDive-Skydive-Antigravity/releases/download/v1.0.0/UpDive_Demo_EN.mp4) *(also in [`assets/UpDive_Demo_EN.mp4`](assets/UpDive_Demo_EN.mp4))*
* **Download Generated Presentation (PPTX)**: [UpDive_Demo_EN.pptx](https://github.com/DrCarmine/UpDive-Skydive-Antigravity/releases/download/v1.0.0/UpDive_Demo_EN.pptx) *(also in [`assets/UpDive_Demo_EN.pptx`](assets/UpDive_Demo_EN.pptx))*

---

## 🇬🇧 English

**UpDive** is an open-source plugin for **Antigravity IDE** (plus an optional standalone app) inspired by **OpenAI's Skydive** experience: it gives Antigravity real-time Windows desktop control, **Windows UI Automation**, a click-through transparent visual overlay, a dedicated animated AI cursor, on-screen annotations, and hands-free voice chat — **with zero external API keys** when used inside Antigravity IDE.

> **How it compares to Skydive**: Just like Skydive, UpDive lets the AI see your desktop, draw visual highlights and arrows on screen, move a dedicated AI cursor, control native installed apps (PowerPoint, Word, Excel, browsers, etc.), and talk with you hands-free — while keeping instant human override via **`■ STOP`**, **`Esc`**, physical mouse movement, or corner FailSafe `(0, 0)`. *(UpDive is an independent open-source project for Antigravity IDE and is not affiliated with OpenAI.)*

### Key Features

* **Zero API Key (Antigravity MCP Mode)**: Uses your active Antigravity IDE model directly through a local stdio MCP server (`server.py`).
* **13 Native MCP Tools**:
  | Category | Tools |
  | :--- | :--- |
  | **Vision & UI Automation** | `get_screen_info`, `take_screenshot`, `list_windows`, `inspect_ui_tree` (Per-Monitor DPI Aware v2) |
  | **Window & App Control** | `focus_window`, `launch_app`, `wait` |
  | **Mouse & Keyboard** | `mouse_action` (`move`, `click`, `double_click`, `right_click`, `drag`, `scroll`), `keyboard_action` (full Unicode support, keys, hotkeys) |
  | **Live Visual Overlay** | `draw_annotation` (`box`, `circle`, `arrow`, `label`), `clear_annotations`, `set_overlay` |
  | **Local Voice Feedback** | `speak` (local Windows SAPI5 TTS, zero API key, anti-echo + mute toggle) |
* **Hands-Free Voice Chat**: Built-in continuous microphone VAD + Speech-to-Text on the floating bar (`🎤 Ascolto`), automatic dispatch to Antigravity even while working in other apps/browsers, and spoken summaries.
* **Built-In Safety & Instant Override**:
  * Click **`■ STOP`** on the floating bar or press **`Esc`** to halt immediately.
  * Moving your physical mouse during an AI action overrides and pauses automation.
  * Top-left corner `(0, 0)` FailSafe stops mouse/keyboard engine immediately.
  * Bundled `AGENTS.md` safety rules require user confirmation before irreversible actions (deleting files, sending emails/messages, payments, security changes).
* **Optional Standalone Gemini Live Mode**: Run `Avvia_UpDive.bat` (`updive_app.py`) for full-duplex live audio + video streaming via `GEMINI_API_KEY`.

### Quick Install (Windows 10/11)

```powershell
git clone https://github.com/DrCarmine/UpDive-Skydive-Antigravity.git
cd UpDive-Skydive-Antigravity
.\install.ps1
```

`install.ps1` automatically creates `.venv`, installs `requirements.txt`, and installs the plugin bundle into `%USERPROFILE%\.gemini\config\plugins\updive-desktop` with your local paths configured.

Restart **Antigravity IDE** once, then type **`/updive-desktop`** or ask Antigravity directly to control any Windows app!

---

## 🇮🇹 Italiano

**UpDive** è un plugin open-source per **Antigravity IDE** (con app standalone opzionale) ispirato al funzionamento di **Skydive** di ChatGPT/OpenAI: porta il controllo desktop visivo e vocale su Windows direttamente dentro Antigravity, combinando visione dello schermo, **Windows UI Automation**, overlay trasparente interattivo, cursore AI dedicato, annotazioni sullo schermo e chat vocale hands-free — **senza alcuna API key esterna** quando usato tramite Antigravity.

### Funzionalità principali

* **Zero API Key (modalità Antigravity MCP)**: sfrutta direttamente il modello attivo in Antigravity tramite il server MCP locale (`server.py`).
* **13 Tool MCP integrati**:
  * **Visione & UI Automation**: `get_screen_info`, `take_screenshot`, `list_windows`, `inspect_ui_tree` (coordinate fisiche esatte, Per-Monitor DPI Aware v2).
  * **Finestre & App**: `focus_window`, `launch_app`, `wait`.
  * **Mouse & Tastiera**: `mouse_action` e `keyboard_action` (pieno supporto Unicode/italiano e scorciatoie).
  * **Overlay Interattivo**: `draw_annotation` (riquadri, cerchi, frecce, etichette), `clear_annotations`, `set_overlay`.
  * **Voce Locale**: `speak` (sintesi vocale locale Windows SAPI5, zero API key).
* **Chat Vocale Hands-Free**: microfono integrato nella barra flottante con rilevamento silenzio automatico, invio diretto ad Antigravity anche mentre sei su altre app o sul browser, e risposte lette ad alta voce con protezione anti-eco.
* **Sicurezza e Controllo Immediato**: pulsante **`■ STOP`**, tasto **`Esc`**, override fisico del mouse, FailSafe nell'angolo `(0, 0)` e conferma preventiva per azioni irreversibili.
* **Modalità Standalone Gemini Live (opzionale)**: avviabile con `Avvia_UpDive.bat` (`updive_app.py`) usando una `GEMINI_API_KEY`.

### Installazione rapida (Windows 10/11)

1. Clona la repository (o scarica lo ZIP dalla sezione **Releases**):
   ```powershell
   git clone https://github.com/DrCarmine/UpDive.git
   cd UpDive
   ```
2. Avvia l'installer automatico in PowerShell:
   ```powershell
   .\install.ps1
   ```
3. **Riavvia Antigravity IDE una sola volta**, poi scrivi **`/updive-desktop`** o chiedi direttamente in chat qualsiasi operazione sui programmi Windows!

---

## Project Structure / Struttura del Progetto

```text
UpDive/
├── server.py                  # Antigravity MCP stdio server (13 tools)
├── desktop_engine.py          # DPI-aware Windows engine (mss, Win32, pywinauto, pyautogui)
├── overlay_daemon.py          # PySide6 companion overlay, AI cursor, floating bar & voice STT
├── overlay_ui.py              # PySide6 visual components (ScreenOverlay, FloatingBar, Settings)
├── input_guard.py             # Global hotkeys (Ctrl+Alt+Space, Esc) & physical mouse override
├── live_agent.py              # Optional Gemini Live API full-duplex audio/video agent
├── updive_app.py              # Standalone app entry point
├── Avvia_UpDive.bat           # Quick Windows launcher for standalone mode
├── install.ps1                # One-click Windows installer for Antigravity IDE
├── requirements.txt           # Python dependencies
├── assets/
│   └── updive_demo.png        # Overlay & floating bar preview
├── plugin/
│   └── updive-desktop/        # Antigravity plugin bundle (plugin.json, SKILL.md, AGENTS.md)
└── test_*.py                  # End-to-end verification tests
```

## Running Tests / Test

```powershell
.\.venv\Scripts\python.exe test_mcp.py
.\.venv\Scripts\python.exe test_mcp_overlay.py
.\.venv\Scripts\python.exe test_updive_app.py
```

## License

Released under the **MIT License** — see [LICENSE](LICENSE).

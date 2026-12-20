# UpDive — AI Desktop Control for Antigravity IDE

**UpDive** è un plugin open-source per **Antigravity IDE** (con app standalone opzionale) ispirato al funzionamento di **Skydive** di ChatGPT/OpenAI: porta il controllo desktop visivo e vocale su Windows direttamente dentro Antigravity, combinando visione dello schermo, **Windows UI Automation**, overlay trasparente interattivo, cursore AI dedicato, annotazioni sullo schermo e chat vocale hands-free — **senza alcuna API key esterna** quando usato tramite Antigravity.

> **Come funziona rispetto a Skydive**: proprio come Skydive, UpDive permette all'assistente AI di osservare il desktop, evidenziare elementi con annotazioni visive, muovere un cursore AI dedicato, controllare i programmi installati e dialogare con te a voce — con interruzione immediata tramite `STOP`, `Esc` o movimento del mouse. *(UpDive è un progetto indipendente per Antigravity IDE, non affiliato a OpenAI.)*

---

## Caratteristiche principali

* **Zero API Key (modalità Antigravity MCP)**: sfrutta direttamente il modello attivo in Antigravity IDE tramite un server MCP locale (`server.py`).
* **13 Tool MCP per il controllo completo di Windows**:
  * **Visione & UI Automation**: `get_screen_info`, `take_screenshot`, `list_windows`, `inspect_ui_tree` (coordinate fisiche esatte dei controlli UI di Windows, Per-Monitor DPI Aware v2).
  * **Gestione Finestre & App**: `focus_window`, `launch_app`, `wait`.
  * **Mouse & Tastiera**: `mouse_action` (`move`, `click`, `double_click`, `right_click`, `drag`, `scroll`) e `keyboard_action` (`type_text` con pieno supporto Unicode/italiano, `press_key`, `hotkey`).
  * **Overlay Interattivo UpDive**: `draw_annotation` (riquadri, cerchi, frecce, etichette), `clear_annotations`, `set_overlay`.
  * **Voce Locale**: `speak` (sintesi vocale locale Windows SAPI5, nessuna API esterna).
* **Overlay Trasparente Click-Through (`PySide6`)**:
  * Bordo luminoso attorno allo schermo quando l'agente è attivo.
  * Cursore AI dedicato con animazione ripple sui click.
  * Barra flottante sempre visibile con stato live, dettatura vocale, controllo audio (`🔊`/`🔇`) e pulsante **`■ STOP`**.
* **Sicurezza e Ripresa Immediata del Controllo**:
  * **Pulsante `■ STOP` / Tasto `Esc`**: ferma immediatamente azioni e audio.
  * **Override fisico del mouse**: muovendo il mouse mentre l'agente sta agendo, l'automazione si interrompe all'istante.
  * **FailSafe `(0, 0)`**: spostare il cursore nell'angolo in alto a sinistra blocca subito mouse e tastiera.
  * **Regole di sicurezza integrate (`AGENTS.md`)**: conferma obbligatoria prima di azioni irreversibili (cancellazioni, invio email/messaggi, pagamenti, modifiche di sicurezza).
* **Modalità Standalone Gemini Live (opzionale)**:
  * Avviabile con `Avvia_UpDive.bat` / `updive_app.py` per streaming audio+video bidirezionale continuo tramite `GEMINI_API_KEY`.

---

## Requisiti

* **Windows 10 / 11**
* **Python 3.11+** (testato su Python 3.13)
* **Antigravity IDE**

---

## Installazione rapida (Windows)

1. Clona o scarica questa repository:
   ```powershell
   git clone https://github.com/DrCarmine/UpDive.git
   cd UpDive
   ```
2. Esegui lo script di installazione automatica in PowerShell:
   ```powershell
   .\install.ps1
   ```
   Lo script crea automaticamente l'ambiente virtuale `.venv`, installa le dipendenze da `requirements.txt` e installa il plugin in `%USERPROFILE%\.gemini\config\plugins\updive-desktop` configurando i percorsi locali corretti.
3. **Riavvia Antigravity IDE una sola volta** per caricare il nuovo server MCP.

---

## Come usarlo in Antigravity IDE

Una volta riavviato Antigravity, il plugin è già attivo globalmente in tutte le chat.

* Digita **`/updive-desktop`** per attivare l'overlay e iniziare una sessione interattiva, oppure chiedi direttamente in chat:
  * *"Elenca le finestre aperte e fai uno screenshot"*
  * *"Apri PowerPoint e crea una presentazione..."*
  * *"Apri la Calcolatrice e calcola 245 × 18"*
  * *"Evidenzia sullo schermo dove si trova il pulsante Impostazioni"*
* Per i comandi vocali in chat puoi usare la barra flottante di UpDive, **`Win + H`** (Digitazione vocale di Windows) o strumenti come **Wispr Flow**.

---

## Struttura del progetto

```text
UpDive/
├── server.py                  # Server MCP stdio (13 tool) per Antigravity IDE
├── desktop_engine.py          # Motore Windows DPI-aware (mss, Win32, pywinauto, pyautogui)
├── overlay_daemon.py          # Daemon companion PySide6 (overlay, cursore AI, barra flottante, IPC)
├── overlay_ui.py              # Componenti grafici PySide6 (ScreenOverlay, FloatingBar, Settings)
├── input_guard.py             # Hotkey globali (Ctrl+Alt+Space, Esc) e override fisico del mouse
├── live_agent.py              # Agente Gemini Live API opzionale (streaming audio/video)
├── updive_app.py             # Entry point app standalone (modalità Gemini Live)
├── Avvia_UpDive.bat          # Launcher rapido per l'app standalone
├── install.ps1                # Installer automatico Windows per Antigravity IDE
├── requirements.txt           # Dipendenze Python
├── plugin/
│   └── updive-desktop/       # Bundle plugin Antigravity (plugin.json, SKILL.md, AGENTS.md, mcp_config.json)
└── test_*.py                  # Suite di test end-to-end (MCP, overlay, UI)
```

---

## Test inclusi

Dopo l'installazione puoi verificare il funzionamento end-to-end con:

```powershell
.\.venv\Scripts\python.exe test_mcp.py
.\.venv\Scripts\python.exe test_mcp_overlay.py
.\.venv\Scripts\python.exe test_updive_app.py
```

---

## Licenza

Distribuito con licenza **MIT**. Consulta il file [LICENSE](LICENSE) per i dettagli.

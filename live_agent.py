"""
Real-time bidirectional Gemini Live API agent for Skydive Desktop.

Streams live microphone audio (16 kHz PCM) + live desktop frames (JPEG) to Gemini Live API,
plays native AI voice output (24 kHz PCM) with instant barge-in/stop flush, and executes
Windows desktop & overlay annotation tools in real time.
"""

from __future__ import annotations

import asyncio
import queue
import threading
import time
from typing import Any

import numpy as np
import sounddevice as sd
from google import genai
from google.genai import types
from PySide6.QtCore import QObject, Signal

from desktop_engine import DesktopEngine

INPUT_SAMPLE_RATE = 16000
OUTPUT_SAMPLE_RATE = 24000
MIC_BLOCK_SIZE = 1600  # 100 ms chunks at 16 kHz


def build_tool_declarations() -> list[types.FunctionDeclaration]:
    """Build Gemini Live API function declarations for desktop & overlay control."""
    return [
        types.FunctionDeclaration(
            name="get_screen_info",
            description="Restituisce dimensioni fisiche dei monitor, finestra attiva e posizione del cursore.",
            parameters={"type": "OBJECT", "properties": {}},
        ),
        types.FunctionDeclaration(
            name="list_windows",
            description="Elenca le finestre aperte sul desktop con hwnd, titolo, processo e coordinate.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "include_minimized": {"type": "BOOLEAN", "description": "Includi finestre ridotte a icona."}
                },
            },
        ),
        types.FunctionDeclaration(
            name="focus_window",
            description="Porta in primo piano, minimizza, massimizza, ripristina o chiude una finestra.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "title_substring": {"type": "STRING", "description": "Parte del titolo o nome processo."},
                    "hwnd": {"type": "INTEGER", "description": "Handle finestra (opzionale)."},
                    "action": {
                        "type": "STRING",
                        "enum": ["focus", "minimize", "maximize", "restore", "close"],
                    },
                },
            },
        ),
        types.FunctionDeclaration(
            name="launch_app",
            description="Avvia un programma Windows installato (es. 'notepad.exe', 'calc.exe', 'mspaint', 'chrome') o URL.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "command": {"type": "STRING", "description": "Nome eseguibile, percorso o URL."},
                    "args": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "wait_seconds": {"type": "NUMBER"},
                },
                "required": ["command"],
            },
        ),
        types.FunctionDeclaration(
            name="inspect_ui_tree",
            description="Ispeziona gli elementi UI di Windows (UI Automation) della finestra attiva o indicata, restituendo nomi e coordinate center [x, y] esatte.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "hwnd": {"type": "INTEGER"},
                    "title_substring": {"type": "STRING"},
                    "max_depth": {"type": "INTEGER"},
                    "max_elements": {"type": "INTEGER"},
                },
            },
        ),
        types.FunctionDeclaration(
            name="mouse_action",
            description="Esegue un'azione del mouse in coordinate fisiche dello schermo.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "action": {
                        "type": "STRING",
                        "enum": ["move", "click", "double_click", "right_click", "drag", "scroll"],
                    },
                    "x": {"type": "INTEGER"},
                    "y": {"type": "INTEGER"},
                    "button": {"type": "STRING", "enum": ["left", "right", "middle"]},
                    "clicks": {"type": "INTEGER"},
                    "to_x": {"type": "INTEGER"},
                    "to_y": {"type": "INTEGER"},
                    "scroll_amount": {"type": "INTEGER"},
                },
                "required": ["action"],
            },
        ),
        types.FunctionDeclaration(
            name="keyboard_action",
            description="Digita testo Unicode (italiano supportato), preme un tasto o una scorciatoia (es. ['ctrl', 's']).",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "action": {"type": "STRING", "enum": ["type_text", "press_key", "hotkey"]},
                    "text": {"type": "STRING"},
                    "keys": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "press_enter": {"type": "BOOLEAN"},
                },
                "required": ["action"],
            },
        ),
        types.FunctionDeclaration(
            name="draw_annotation",
            description="Disegna un'evidenziazione visiva sull'overlay trasparente dello schermo (box, circle, arrow, label) per guidare l'utente.",
            parameters={
                "type": "OBJECT",
                "properties": {
                    "kind": {"type": "STRING", "enum": ["box", "circle", "arrow", "label"]},
                    "x": {"type": "INTEGER", "description": "Coordinata X fisica."},
                    "y": {"type": "INTEGER", "description": "Coordinata Y fisica."},
                    "width": {"type": "INTEGER"},
                    "height": {"type": "INTEGER"},
                    "to_x": {"type": "INTEGER", "description": "X destinazione (per arrow)."},
                    "to_y": {"type": "INTEGER", "description": "Y destinazione (per arrow)."},
                    "label": {"type": "STRING", "description": "Testo della nota sullo schermo."},
                    "color": {"type": "STRING", "description": "Colore hex, es. '#38BDF8', '#22C55E', '#F59E0B'."},
                    "duration": {"type": "NUMBER", "description": "Durata in secondi (default 6)."},
                },
                "required": ["kind", "x", "y"],
            },
        ),
        types.FunctionDeclaration(
            name="clear_annotations",
            description="Rimuove tutte le annotazioni attualmente disegnate sull'overlay.",
            parameters={"type": "OBJECT", "properties": {}},
        ),
        types.FunctionDeclaration(
            name="wait",
            description="Attende brevemente (0.1 - 10 secondi) per permettere a un'app di aprirsi.",
            parameters={
                "type": "OBJECT",
                "properties": {"seconds": {"type": "NUMBER"}},
            },
        ),
    ]


class LiveAgentController(QObject):
    """Manages the Gemini Live API WebSocket session, audio I/O, screen stream, and tool calls."""

    status_changed = Signal(bool, str)  # (connected, label)
    log_message = Signal(str)
    audio_level = Signal(float, str)  # (0..1, hex color)
    annotation_requested = Signal(dict)
    clear_annotations_requested = Signal()

    def __init__(self, engine: DesktopEngine, config: dict[str, Any]) -> None:
        super().__init__()
        self._engine = engine
        self._config = dict(config)
        self._mic_enabled = True
        self._screen_enabled = True

        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_session_event: asyncio.Event | None = None
        self._text_queue: asyncio.Queue[str] | None = None

        self._play_queue: queue.Queue[bytes] = queue.Queue(maxsize=250)
        self._connected = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def update_config(self, config: dict[str, Any]) -> None:
        self._config = dict(config)

    def set_mic_enabled(self, enabled: bool) -> None:
        self._mic_enabled = enabled

    def set_screen_enabled(self, enabled: bool) -> None:
        self._screen_enabled = enabled

    def flush_audio_output(self) -> None:
        while not self._play_queue.empty():
            try:
                self._play_queue.get_nowait()
            except queue.Empty:
                break

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        api_key = (self._config.get("api_key") or "").strip()
        if not api_key:
            self.log_message.emit(
                "<span style='color:#F87171'>Configura prima la tua <b>GEMINI_API_KEY</b> nelle Impostazioni (⚙).</span>"
            )
            self.status_changed.emit(False, "Skydive • API Key mancante")
            return

        self._engine.clear_stop()
        self.status_changed.emit(False, "Skydive • Connessione...")
        self._thread = threading.Thread(target=self._run_loop, name="SkydiveLiveThread", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._engine.request_stop()
        self.flush_audio_output()
        if self._loop and self._stop_session_event:
            try:
                self._loop.call_soon_threadsafe(self._stop_session_event.set)
            except Exception:
                pass
        self._connected = False
        self.status_changed.emit(False, "Skydive • Disconnesso")

    def emergency_stop(self, reason: str = "Fermato dall'utente") -> None:
        self._engine.request_stop()
        self.flush_audio_output()
        self.clear_annotations_requested.emit()
        self.log_message.emit(f"<span style='color:#F87171'><b>STOP:</b> {reason}</span>")
        if self._connected:
            self.status_changed.emit(True, "Skydive • In pausa (pronto)")

    def send_text(self, text: str) -> None:
        self._engine.clear_stop()
        if self._loop and self._text_queue and self._connected:
            self._loop.call_soon_threadsafe(self._text_queue.put_nowait, text)
        else:
            self.log_message.emit(
                "<span style='color:#FBBF24'>Avvia prima la sessione Live (▶ Avvia Live) per inviare comandi.</span>"
            )

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._live_session_main())
        except Exception as exc:
            self.log_message.emit(f"<span style='color:#F87171'>Errore Live API: {exc}</span>")
        finally:
            self._connected = False
            self.flush_audio_output()
            self.status_changed.emit(False, "Skydive • Pronto")
            try:
                loop.close()
            except Exception:
                pass
            self._loop = None

    async def _live_session_main(self) -> None:
        api_key = self._config["api_key"].strip()
        model = self._config.get("model") or "gemini-live-duplex-1"
        voice = self._config.get("voice") or "Kore"
        fps = max(0.2, min(3.0, float(self._config.get("screen_fps", 1.0))))
        in_dev = self._config.get("input_device")
        out_dev = self._config.get("output_device")

        screen_info = self._engine.get_screen_info()
        primary = screen_info["monitors"][1] if len(screen_info["monitors"]) > 1 else screen_info["monitors"][0]

        system_prompt = (
            "Sei Skydive Desktop, un assistente vocale e visivo in tempo reale su Windows.\n"
            f"Risoluzione fisica schermo principale: {primary['width']}x{primary['height']} "
            f"(origine {primary['left']},{primary['top']}).\n"
            "Parla sempre in italiano in modo conciso, naturale e amichevole.\n"
            "Puoi vedere lo schermo in tempo reale e controllare il PC tramite i tool.\n"
            "Regole operative:\n"
            "1. Prima di cliccare su un programma, usa spesso inspect_ui_tree o list_windows per avere coordinate fisiche esatte.\n"
            "2. Usa draw_annotation per evidenziare pulsanti o guidare l'utente sullo schermo quando è utile.\n"
            "3. Chiedi SEMPRE conferma a voce prima di azioni irreversibili (cancellare file, inviare email/messaggi, pagamenti).\n"
            "4. Se l'utente dice 'stop', 'ferma' o 'basta', fermati subito."
        )

        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
                )
            ),
            tools=[types.Tool(function_declarations=build_tool_declarations())],
            system_instruction=types.Content(parts=[types.Part.from_text(text=system_prompt)]),
        )

        self._stop_session_event = asyncio.Event()
        self._text_queue = asyncio.Queue()
        mic_async_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=60)

        loop = asyncio.get_running_loop()

        def _mic_callback(indata, _frames, _time_info, _status) -> None:
            if not self._mic_enabled:
                return
            pcm_bytes = bytes(indata)
            samples = np.frombuffer(pcm_bytes, dtype=np.int16)
            rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)) / 32768.0) if samples.size else 0.0
            self.audio_level.emit(min(1.0, rms * 5.0), "#38BDF8")
            try:
                loop.call_soon_threadsafe(mic_async_queue.put_nowait, pcm_bytes)
            except Exception:
                pass

        out_buf = bytearray()

        def _speaker_callback(outdata, frames, _time_info, _status) -> None:
            needed = frames * 2  # int16 mono = 2 bytes/sample
            while len(out_buf) < needed:
                try:
                    out_buf.extend(self._play_queue.get_nowait())
                except queue.Empty:
                    break
            if len(out_buf) >= needed:
                chunk = bytes(out_buf[:needed])
                del out_buf[:needed]
                outdata[:] = np.frombuffer(chunk, dtype=np.int16).reshape(-1, 1)
                rms = float(np.sqrt(np.mean(outdata.astype(np.float32) ** 2)) / 32768.0)
                self.audio_level.emit(min(1.0, rms * 4.0), "#34D399")
            else:
                outdata.fill(0)

        self.log_message.emit(f"Connessione a <b>{model}</b> (voce {voice})...")

        async with client.aio.live.connect(model=model, config=config) as session:
            self._connected = True
            self.status_changed.emit(True, "Skydive • In ascolto")
            self.log_message.emit("<span style='color:#34D399'>Sessione Live attiva! Parla o scrivi.</span>")

            with (
                sd.InputStream(
                    samplerate=INPUT_SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=MIC_BLOCK_SIZE,
                    device=in_dev,
                    callback=_mic_callback,
                ),
                sd.OutputStream(
                    samplerate=OUTPUT_SAMPLE_RATE,
                    channels=1,
                    dtype="int16",
                    blocksize=1200,
                    device=out_dev,
                    callback=_speaker_callback,
                ),
            ):
                tasks = [
                    asyncio.create_task(self._task_send_audio(session, mic_async_queue)),
                    asyncio.create_task(self._task_send_screen(session, fps)),
                    asyncio.create_task(self._task_send_text(session)),
                    asyncio.create_task(self._task_receive(session)),
                    asyncio.create_task(self._stop_session_event.wait()),
                ]
                done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in pending:
                    t.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for t in done:
                    exc = t.exception()
                    if exc and not isinstance(exc, asyncio.CancelledError):
                        raise exc

    async def _task_send_audio(self, session: Any, mic_queue: asyncio.Queue[bytes]) -> None:
        while True:
            chunk = await mic_queue.get()
            if self._mic_enabled:
                await session.send_realtime_input(
                    audio=types.Blob(data=chunk, mime_type=f"audio/pcm;rate={INPUT_SAMPLE_RATE}")
                )

    async def _task_send_screen(self, session: Any, fps: float) -> None:
        interval = 1.0 / max(0.2, fps)
        while True:
            if self._screen_enabled:
                jpeg_bytes, _meta = await asyncio.to_thread(
                    self._engine.capture_screen_jpeg, 1, 1024, 60
                )
                await session.send_realtime_input(
                    video=types.Blob(data=jpeg_bytes, mime_type="image/jpeg")
                )
            await asyncio.sleep(interval)

    async def _task_send_text(self, session: Any) -> None:
        assert self._text_queue is not None
        while True:
            txt = await self._text_queue.get()
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part.from_text(text=txt)]),
                turn_complete=True,
            )

    async def _task_receive(self, session: Any) -> None:
        async for response in session.receive():
            server_content = getattr(response, "server_content", None)
            if server_content:
                if getattr(server_content, "interrupted", False):
                    self.flush_audio_output()
                    self.status_changed.emit(True, "Skydive • In ascolto")

                model_turn = getattr(server_content, "model_turn", None)
                if model_turn and getattr(model_turn, "parts", None):
                    for part in model_turn.parts:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            self.status_changed.emit(True, "Skydive • Sta parlando")
                            try:
                                self._play_queue.put_nowait(bytes(inline.data))
                            except queue.Full:
                                pass
                        text = getattr(part, "text", None)
                        if text:
                            self.log_message.emit(f"<b style='color:#34D399'>Skydive:</b> {text}")

                if getattr(server_content, "turn_complete", False):
                    self.status_changed.emit(True, "Skydive • In ascolto")

            tool_call = getattr(response, "tool_call", None)
            if tool_call and getattr(tool_call, "function_calls", None):
                self._engine.clear_stop()
                responses: list[types.FunctionResponse] = []
                for fc in tool_call.function_calls:
                    name = fc.name
                    args = dict(fc.args or {})
                    self.status_changed.emit(True, f"Skydive • {name}")
                    self.log_message.emit(f"<span style='color:#93C5FD'>⚡ {name}({args})</span>")
                    result = await asyncio.to_thread(self._execute_tool, name, args)
                    responses.append(
                        types.FunctionResponse(
                            name=name,
                            id=fc.id,
                            response={"result": result},
                        )
                    )
                await session.send_tool_response(function_responses=responses)
                self.status_changed.emit(True, "Skydive • In ascolto")

    def _execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            if name == "get_screen_info":
                return self._engine.get_screen_info()
            if name == "list_windows":
                return self._engine.list_windows(**args)
            if name == "focus_window":
                return self._engine.focus_window(**args)
            if name == "launch_app":
                return self._engine.launch_app(**args)
            if name == "inspect_ui_tree":
                return self._engine.inspect_ui_tree(**args)
            if name == "mouse_action":
                return self._engine.mouse_action(**args)
            if name == "keyboard_action":
                return self._engine.keyboard_action(**args)
            if name == "wait":
                return self._engine.wait(**args)
            if name == "draw_annotation":
                self.annotation_requested.emit(args)
                return {"ok": True, "drawn": args}
            if name == "clear_annotations":
                self.clear_annotations_requested.emit()
                return {"ok": True}
            return {"ok": False, "error": f"Tool sconosciuto: {name}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

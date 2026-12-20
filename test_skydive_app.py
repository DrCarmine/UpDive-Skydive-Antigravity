"""
Automated verification test for Skydive Desktop:
- Gemini Live API tool declarations & LiveConnectConfig schema validation
- Audio input/output device enumeration (sounddevice)
- PySide6 ScreenOverlay (glowing border, dedicated AI cursor, ripple, box + arrow annotations)
- PySide6 FloatingBar (live waveform, status, log)
- InputGuard start/stop & DesktopEngine instant cancellation
- Captures a verification screenshot of the live overlay + floating bar on screen
"""

from __future__ import annotations

import sys
from pathlib import Path

import sounddevice as sd
from google.genai import types
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from desktop_engine import DesktopEngine
from input_guard import InputGuard
from live_agent import LiveAgentController, build_tool_declarations
from overlay_ui import FloatingBar, ScreenOverlay, load_config

OUT_SHOT = Path(__file__).resolve().parent / "skydive_ui_verification.jpg"


def main() -> int:
    print("1) Validating Gemini Live API tool declarations & LiveConnectConfig...")
    decls = build_tool_declarations()
    assert len(decls) == 10, f"Expected 10 tool declarations, got {len(decls)}"
    cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Kore")
            )
        ),
        tools=[types.Tool(function_declarations=decls)],
        system_instruction=types.Content(parts=[types.Part.from_text(text="Test prompt")]),
    )
    assert cfg.tools and len(cfg.tools[0].function_declarations) == 10
    print(f"   OK - {len(decls)} Gemini Live tool schemas validated")

    print("2) Checking Windows audio devices (sounddevice)...")
    devices = sd.query_devices()
    in_devs = [d["name"] for d in devices if d.get("max_input_channels", 0) > 0]
    out_devs = [d["name"] for d in devices if d.get("max_output_channels", 0) > 0]
    print(f"   OK - Found {len(in_devs)} input devices, {len(out_devs)} output devices")

    print("3) Launching PySide6 ScreenOverlay, FloatingBar, DesktopEngine, InputGuard...")
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    config = load_config()
    engine = DesktopEngine()
    overlay = ScreenOverlay()
    bar = FloatingBar(config)
    agent = LiveAgentController(engine, config)
    guard = InputGuard(
        engine=engine,
        on_stop=lambda reason: print(f"   [Guard stop]: {reason}"),
        on_toggle_bar=lambda: None,
    )

    overlay.show()
    bar.show()
    guard.start()

    def _stage_visuals() -> None:
        info = engine.get_screen_info()
        mon = info["monitors"][1] if len(info["monitors"]) > 1 else info["monitors"][0]
        w, h = mon["width"], mon["height"]

        overlay.set_live_active(True, "#38BDF8")
        bar.set_live_state(True, "Skydive • In ascolto (Test)")
        bar.set_audio_level(0.75, "#38BDF8")

        # Draw sample Skydive annotations + dedicated AI cursor + click ripple
        overlay.add_annotation(
            kind="box",
            x=int(w * 0.32),
            y=int(h * 0.28),
            width=int(w * 0.24),
            height=int(h * 0.12),
            label="Area evidenziata da Skydive",
            color="#38BDF8",
            duration=8.0,
        )
        overlay.add_annotation(
            kind="arrow",
            x=int(w * 0.62),
            y=int(h * 0.55),
            to_x=int(w * 0.56),
            to_y=int(h * 0.40),
            label="Guida visiva",
            color="#34D399",
            duration=8.0,
        )
        overlay.update_ai_cursor(int(w * 0.44), int(h * 0.34), "click")

    def _capture_and_finish() -> None:
        jpeg_bytes, meta = engine.capture_screen_jpeg(monitor=1, max_width=1440, quality=85)
        OUT_SHOT.write_bytes(jpeg_bytes)
        assert OUT_SHOT.exists() and OUT_SHOT.stat().st_size > 10000
        print(f"4) OK - Captured Skydive UI + Overlay screenshot: {OUT_SHOT} ({OUT_SHOT.stat().st_size} bytes, {meta['width']}x{meta['height']})")

        # Test instant stop_event cancellation
        engine.request_stop()
        try:
            engine.wait(1.0)
            raise AssertionError("wait() should have aborted when stop_event is set")
        except RuntimeError:
            print("5) OK - Instant stop/override cancellation verified")

        guard.stop()
        agent.stop()
        overlay.close()
        bar.close()
        print("\nALL SKYDIVE DESKTOP TESTS PASSED!")
        app.quit()

    QTimer.singleShot(350, _stage_visuals)
    QTimer.singleShot(950, _capture_and_finish)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

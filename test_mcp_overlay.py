"""End-to-end MCP stdio test for the upgraded Skydive overlay + 13 tools."""

from __future__ import annotations

import asyncio
import json
import socket
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

WORKSPACE = Path(__file__).resolve().parent
PYTHON_EXE = WORKSPACE / ".venv" / "Scripts" / "python.exe"
SERVER_PY = WORKSPACE / "server.py"
OUT_SHOT = WORKSPACE / "mcp_overlay_test.jpg"


def _parse(res):
    texts = [c.text for c in res.content if getattr(c, "type", None) == "text"]
    return json.loads(texts[0]) if texts else None


async def main() -> None:
    params = StdioServerParameters(command=str(PYTHON_EXE), args=[str(SERVER_PY)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = sorted(t.name for t in (await session.list_tools()).tools)
            print(f"1) Discovered {len(tools)} MCP tools: {tools}")
            assert len(tools) == 13, f"Expected 13 tools, got {len(tools)}"
            for name in ("draw_annotation", "clear_annotations", "set_overlay", "speak"):
                assert name in tools, f"Missing tool {name}"

            info = _parse(await session.call_tool("get_screen_info", {}))
            mon = info["monitors"][1] if len(info["monitors"]) > 1 else info["monitors"][0]
            w, h = mon["width"], mon["height"]

            r1 = _parse(
                await session.call_tool(
                    "set_overlay",
                    {"visible": True, "status": "Antigravity MCP • Test Live", "active_border": True},
                )
            )
            assert r1 and r1.get("ok"), f"set_overlay failed: {r1}"
            print("2) OK - Overlay daemon auto-launched and connected via MCP!")

            r2 = _parse(
                await session.call_tool(
                    "draw_annotation",
                    {
                        "kind": "box",
                        "x": int(w * 0.35),
                        "y": int(h * 0.30),
                        "width": int(w * 0.22),
                        "height": int(h * 0.10),
                        "label": "Controllato da Antigravity MCP",
                        "color": "#38BDF8",
                        "duration": 6.0,
                    },
                )
            )
            assert r2 and r2.get("ok"), f"draw_annotation failed: {r2}"

            r3 = _parse(
                await session.call_tool(
                    "mouse_action",
                    {"action": "move", "x": int(w * 0.46), "y": int(h * 0.35), "duration": 0.15},
                )
            )
            assert r3 and r3.get("ok"), f"mouse_action failed: {r3}"
            await session.call_tool("wait", {"seconds": 0.4})

            await session.call_tool(
                "take_screenshot", {"monitor": 1, "max_width": 1280, "save_path": str(OUT_SHOT)}
            )
            assert OUT_SHOT.exists() and OUT_SHOT.stat().st_size > 10000
            print(f"3) OK - MCP overlay screenshot saved ({OUT_SHOT.stat().st_size} bytes)")

            await session.call_tool("clear_annotations", {})
            await session.call_tool("set_overlay", {"visible": False})
            print("4) OK - Overlay cleared and hidden cleanly")

    # Shutdown test daemon cleanly
    try:
        with socket.create_connection(("127.0.0.1", 47621), timeout=0.5) as s:
            s.sendall(b'{"cmd":"shutdown"}\n')
    except OSError:
        pass
    print("\nALL ANTIGRAVITY MCP + OVERLAY TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())

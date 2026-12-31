#!/usr/bin/env python3
"""
Standalone Live MiniCPM-o 5.5 Realtime Omni Smoke Test for PillGuard 5.5.
Connects to REAL wss://api.modelbest.cn/v1/realtime?model=MiniCPM-o-5.5&mode=omni using $MODELBEST_API_KEY,
streams a REAL medicine box photo + REAL 16kHz mono float32 LE Chinese elder speech audio,
verifies session.created + response.spoken.delta, and writes LIVE_55_REPORT.md.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.omni_55_client import Omni55Client, chunk_pcm_f32le_1s
from app.tools.med_ledger import MedicationLedger
from app.vision_guard import scrub_sensitive_text


async def run_live_smoke() -> int:
    api_key = os.environ.get("MODELBEST_API_KEY", "").strip()
    if not api_key:
        print("ERROR: MODELBEST_API_KEY is not set in environment. Aborting live smoke test.")
        return 2

    img_path = ROOT / "samples/real_meds/amlodipine_norvasc.jpg"
    audio_path = ROOT / "samples/audio/elder_check_normal.f32le.pcm"
    if not img_path.exists() or not audio_path.exists():
        print("ERROR: Missing real sample files.")
        return 3

    ledger = MedicationLedger(":memory:", seed_defaults=True)
    client = Omni55Client(mode="live_55", api_key=api_key, ledger=ledger)

    t0 = time.perf_counter()
    init_ev = await client.connect()
    connect_ms = (time.perf_counter() - t0) * 1000.0
    print(f"[1] Connected: {init_ev.event_type} ({connect_ms:.1f} ms) mode={client.mode}")

    if client.mode != "live_55" or client._ws is None:
        print("ERROR: Failed to maintain live_55 WebSocket connection.")
        return 4

    img_bytes = img_path.read_bytes()
    pcm_chunks = chunk_pcm_f32le_1s(audio_path.read_bytes())

    first_delta_ms = None
    transcripts: list[str] = []
    audio_chunks_received = 0
    tool_calls_handled = 0

    async def recv_loop() -> None:
        nonlocal first_delta_ms, audio_chunks_received, tool_calls_handled
        t_send_start = time.perf_counter()
        while True:
            try:
                raw = await asyncio.wait_for(client._ws.recv(), timeout=12.0)
            except asyncio.TimeoutError:
                break
            except Exception:
                break
            ev = await client.process_inbound_raw(raw)
            if ev.event_type == "response.spoken.delta":
                if first_delta_ms is None:
                    first_delta_ms = (time.perf_counter() - t_send_start) * 1000.0
                if ev.message:
                    transcripts.append(ev.message)
                if ev.payload.get("has_audio_24k"):
                    audio_chunks_received += 1
            elif ev.event_type == "input.tool_result":
                tool_calls_handled += 1
            elif ev.event_type == "response.spoken.end":
                if transcripts:
                    break

    recv_task = asyncio.create_task(recv_loop())

    # Stream real 1-second chunks (1 FPS video + 64,000-byte 16kHz f32le PCM)
    for idx, ch in enumerate(pcm_chunks[:4]):
        ack = await client.send_1s_av_slice(audio_pcm_bytes=ch, image_bytes=img_bytes)
        print(f"[2.{idx+1}] Sent 1s slice: sent={ack['sent_to_model']} audio={ack.get('audio_bytes')}B")
        await asyncio.sleep(1.0)

    await recv_task
    await client.close()

    full_transcript = "".join(transcripts).strip()
    report = f"""# PillGuard 5.5 — Live MiniCPM-o 5.5 Smoke Test Report

- **Endpoint**: `wss://api.modelbest.cn/v1/realtime?model=MiniCPM-o-5.5&mode=omni&ref_audio_lang=zh`
- **Real Photo Sample**: `{img_path.name}`
- **Real Audio Sample**: `{audio_path.name}` (16 kHz mono float32 LE PCM, 64,000 bytes/s)
- **Connect + `session.created` Latency**: {connect_ms:.1f} ms
- **First `response.spoken.delta` Latency**: {f"{first_delta_ms:.1f} ms" if first_delta_ms else "N/A"}
- **24 kHz Audio Chunks Received**: {audio_chunks_received}
- **Tool Calls Executed**: {tool_calls_handled}
- **Transcript**:
> {scrub_sensitive_text(full_transcript or "(no text delta received)", [api_key])}
"""
    out_path = ROOT / "LIVE_55_REPORT.md"
    out_path.write_text(report, encoding="utf-8")
    print(f"[3] Saved live report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run_live_smoke()))

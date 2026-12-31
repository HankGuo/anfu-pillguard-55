#!/usr/bin/env python3
"""
REAL LIVE 4-Scenario End-to-End Verification Suite for PillGuard 5.5 against ModelBest MiniCPM-o 5.5 Realtime.
- Never prints or logs MODELBEST_API_KEY.
- Streams REAL Wikimedia Commons EXIF medicine box photos + REAL 16 kHz mono f32le PCM Chinese elder audio.
- Saves REAL 24 kHz output WAV clips under samples/live_55_outputs/.
- Records exact latencies, transcripts, tool calls, standalone events, and writes LIVE_55_REPORT.md.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import struct
import sys
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.omni_55_client import Omni55Client, SILENCE_1S_PCM, chunk_pcm_f32le_1s
from app.tools.caregiver_notifier import CaregiverNotifier
from app.tools.med_ledger import MedicationLedger
from app.vision_guard import scrub_sensitive_text

OUT_WAV_DIR = ROOT / "samples" / "live_55_outputs"
OUT_WAV_DIR.mkdir(parents=True, exist_ok=True)


def save_f32le_to_wav24k(pcm_f32_bytes: bytes, out_path: Path) -> float:
    """Convert raw 24 kHz mono float32 LE PCM to standard 16-bit PCM WAV for playback."""
    if not pcm_f32_bytes:
        return 0.0
    rem = len(pcm_f32_bytes) % 4
    if rem:
        pcm_f32_bytes = pcm_f32_bytes[:-rem]
    samples = np.frombuffer(pcm_f32_bytes, dtype="<f4")
    samples = np.clip(samples, -1.0, 1.0)
    int16_data = (samples * 32767.0).astype("<i2")
    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(int16_data.tobytes())
    return len(samples) / 24000.0


async def run_scenario(
    name: str,
    wav_name: str,
    steps: list[tuple[bytes, bytes, dict[str, Any] | None]],
    pre_seed_amlodipine_dose: bool = False,
) -> dict[str, Any]:
    """
    steps: list of 1-second tuples (audio_1s_pcm, img_bytes, optional_standalone_event)
    """
    api_key = os.environ["MODELBEST_API_KEY"].strip()
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    if pre_seed_amlodipine_dose:
        _, matches = ledger.match_medication("氨氯地平片")
        ledger.record_dose(matches[0], note="早上08:05已服氨氯地平片1片")
    notifier = CaregiverNotifier(channel="dry_run")
    client = Omni55Client(mode="live_55", api_key=api_key, ledger=ledger, notifier=notifier)

    t_conn0 = time.perf_counter()
    init_ev = await client.connect()
    connect_ms = (time.perf_counter() - t_conn0) * 1000.0
    if client.mode != "live_55" or client._ws is None:
        return {"name": name, "ok": False, "error": f"Failed live connect: {init_ev.message}", "connect_ms": round(connect_ms, 1)}

    transcripts: list[str] = []
    audio_buf = bytearray()
    tool_calls: list[dict[str, Any]] = []
    unit_latencies_ms: list[float] = []
    standalone_acked = 0
    first_spoken_ms: float | None = None
    close_reason = ""
    raw_event_counts: dict[str, int] = {}
    t_stream0 = time.perf_counter()
    unit_sent_ts: dict[str, float] = {}

    done_ev = asyncio.Event()

    async def recv_loop() -> None:
        nonlocal first_spoken_ms, standalone_acked, close_reason
        while not done_ev.is_set():
            try:
                raw = await asyncio.wait_for(client._ws.recv(), timeout=6.0)
            except asyncio.TimeoutError:
                break
            except Exception:
                break
            msg = client._safe_parse_json(raw)
            etype = msg.get("type", "unknown")
            raw_event_counts[etype] = raw_event_counts.get(etype, 0) + 1

            if etype == "response.unit.started" or etype == "response.unit.committed":
                iid = msg.get("input_id", "")
                if iid in unit_sent_ts and etype == "response.unit.committed":
                    unit_latencies_ms.append((time.perf_counter() - unit_sent_ts[iid]) * 1000.0)
                sa_list = msg.get("standalone_events") or []
                standalone_acked += len(sa_list)
            elif etype in ("response.spoken.delta", "response.spoken.delta.audio"):
                if first_spoken_ms is None:
                    first_spoken_ms = (time.perf_counter() - t_stream0) * 1000.0
                txt = msg.get("text") or msg.get("delta") or ""
                if txt:
                    transcripts.append(str(txt))
                a_b64 = msg.get("audio") or msg.get("audio_base64") or ""
                if isinstance(a_b64, str) and a_b64:
                    try:
                        audio_buf.extend(base64.b64decode(a_b64))
                    except Exception:
                        pass
            elif etype == "response.tool_call.done":
                ev = await client.process_inbound_raw(raw)
                tool_calls.append(ev.payload)
            elif etype == "session.closed":
                close_reason = str(msg.get("reason", ""))
                break

    rtask = asyncio.create_task(recv_loop())

    for idx, (pcm_1s, img_b, sa_evt) in enumerate(steps):
        if sa_evt is not None:
            await client.inject_standalone_event(
                event_name=sa_evt["event_name"],
                urgent_text=sa_evt["urgent_text"],
                details=sa_evt.get("details", {}),
            )
        next_iid = f"unit_{client._unit_seq + 1}"
        unit_sent_ts[next_iid] = time.perf_counter()
        await client.send_1s_av_slice(audio_pcm_bytes=pcm_1s, image_bytes=img_b)
        await asyncio.sleep(1.0)

    # Give model 4s to finish speaking current turn
    await asyncio.sleep(4.0)
    done_ev.set()
    await client.close()
    try:
        await asyncio.wait_for(rtask, timeout=3.0)
    except Exception:
        rtask.cancel()

    wav_path = OUT_WAV_DIR / wav_name
    wav_dur_s = save_f32le_to_wav24k(bytes(audio_buf), wav_path) if audio_buf else 0.0
    full_text = scrub_sensitive_text("".join(transcripts).strip(), [api_key])

    res = {
        "name": name,
        "ok": len(audio_buf) > 0 or len(full_text) > 0,
        "server_session_id": client.session_id,
        "connect_ms": round(connect_ms, 1),
        "first_spoken_ms": round(first_spoken_ms, 1) if first_spoken_ms is not None else None,
        "unit_p50_ms": round(float(np.median(unit_latencies_ms)), 1) if unit_latencies_ms else None,
        "units_sent": len(steps),
        "transcript": full_text,
        "audio_bytes_24k": len(audio_buf),
        "wav_path": str(wav_path) if wav_dur_s > 0 else None,
        "wav_duration_s": round(wav_dur_s, 2),
        "tool_calls": [
            {"tool": tc.get("tool_name"), "args": tc.get("args"), "verdict": (tc.get("result") or {}).get("verdict")}
            for tc in tool_calls
        ],
        "standalone_acked": standalone_acked,
        "caregiver_alerts": len(notifier.sent_history),
        "event_counts": raw_event_counts,
        "close_reason": close_reason or "client_closed",
    }
    print(f"\n=== {name} ===")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return res


async def main() -> int:
    if not os.environ.get("MODELBEST_API_KEY", "").strip():
        print("ERROR: MODELBEST_API_KEY missing")
        return 2

    img_amlo = (ROOT / "samples/real_meds/amlodipine_norvasc.jpg").read_bytes()
    img_ibu = (ROOT / "samples/real_meds/ibuprofen_otc_box.jpg").read_bytes()
    img_met = (ROOT / "samples/real_meds/metformin_500mg_box.jpg").read_bytes()

    aud_normal = chunk_pcm_f32le_1s((ROOT / "samples/audio/elder_check_normal.f32le.pcm").read_bytes())
    aud_otc = chunk_pcm_f32le_1s((ROOT / "samples/audio/elder_otc_cold.f32le.pcm").read_bytes())
    aud_barge = chunk_pcm_f32le_1s((ROOT / "samples/audio/elder_bargein_lefthand.f32le.pcm").read_bytes())
    aud_noisy = chunk_pcm_f32le_1s((ROOT / "samples/audio/elder_check_noisy.f32le.pcm").read_bytes())

    results: list[dict[str, Any]] = []

    # Scenario A: Real Photo Recognition & Normal Verify (7s speech + 4s silence = 11s)
    steps_a = [(ch, img_amlo, None) for ch in aud_normal] + [(SILENCE_1S_PCM, img_amlo, None) for _ in range(4)]
    results.append(await run_scenario("Scenario A: Real Photo Recognition & Normal Verify", "scenario_a_normal.wav", steps_a))

    # Scenario B: Proactive Duplicate-Dose Alert via input.standalone_event (2s silence + standalone_event + 6s silence = 8s)
    dup_evt = {
        "event_name": "DUPLICATE_DOSE_ALERT",
        "urgent_text": "这盒氨氯地平片今天早上08:05已经吃过了！老人现在又拿起了这盒药，请立刻主动开口叫停老人千万别重复吃！",
    }
    steps_b = [
        (SILENCE_1S_PCM, img_amlo, None),
        (SILENCE_1S_PCM, img_amlo, dup_evt),
    ] + [(SILENCE_1S_PCM, img_amlo, None) for _ in range(6)]
    results.append(await run_scenario("Scenario B: Proactive Duplicate-Dose Alert (input.standalone_event)", "scenario_b_duplicate_alert.wav", steps_b, pre_seed_amlodipine_dose=True))

    # Scenario C: Real OTC Drug Conflict (Ibuprofen vs Warfarin/Aspirin, 7s speech + 4s silence = 11s)
    steps_c = [(ch, img_ibu, None) for ch in aud_otc] + [(SILENCE_1S_PCM, img_ibu, None) for _ in range(4)]
    results.append(await run_scenario("Scenario C: Real OTC Drug Conflict (Ibuprofen vs Warfarin/Aspirin)", "scenario_c_otc_conflict.wav", steps_c))

    # Scenario D: Barge-In & Room Noise (3s noisy Amlodipine -> mid-stream switch to Metformin + barge-in speech + 4s silence = 13s)
    steps_d = (
        [(aud_noisy[i], img_amlo, None) for i in range(3)]
        + [(ch, img_met, None) for ch in aud_barge]
        + [(SILENCE_1S_PCM, img_met, None) for _ in range(4)]
    )
    results.append(await run_scenario("Scenario D: Full-Duplex Barge-In & Room Noise Switch", "scenario_d_bargein_noise.wav", steps_d))

    # Save raw JSON summary for report generation
    (ROOT / "live_55_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))

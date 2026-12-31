"""Category 5 (Performance & Soak / 性能与长稳压测): 12 distinct tests."""
from __future__ import annotations

import asyncio
import time
import tracemalloc
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.models import CST
from app.omni_55_client import Omni55Client, SILENCE_1S_PCM, chunk_pcm_f32le_1s
from app.server import create_app
from app.tools.interaction_guard import evaluate_medication_event
from app.tools.med_ledger import MedicationLedger
from app.vision_guard import FrameDebounceGate, VisionGuard, scrub_sensitive_text

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples" / "real_meds"


def _p95(vals: list[float]) -> float:
    return float(np.percentile(vals, 95))


def test_perf_01_vision_guard_aspirin_p95_under_80ms() -> None:
    guard = VisionGuard()
    img = (SAMPLES_DIR / "aspirin_box.jpg").read_bytes()
    guard.check_frame(img, encode_for_stream=True)
    lats = []
    for _ in range(25):
        t0 = time.perf_counter()
        assert guard.check_frame(img, pii_boxes=[(10, 10, 120, 50)], encode_for_stream=True).ok
        lats.append((time.perf_counter() - t0) * 1000.0)
    p95 = _p95(lats)
    print(f"\n[PERF] VisionGuard(aspirin 1004x753) mean={np.mean(lats):.2f}ms P95={p95:.2f}ms")
    assert p95 < 80.0


def test_perf_02_vision_guard_atorvastatin_p95_under_50ms() -> None:
    guard = VisionGuard()
    img = (SAMPLES_DIR / "atorvastatin_box.jpg").read_bytes()
    lats = []
    for _ in range(30):
        t0 = time.perf_counter()
        assert guard.check_frame(img, encode_for_stream=True).ok
        lats.append((time.perf_counter() - t0) * 1000.0)
    p95 = _p95(lats)
    print(f"\n[PERF] VisionGuard(atorvastatin 640x480) P95={p95:.2f}ms")
    assert p95 < 50.0


def test_perf_03_rule_engine_25_drug_matrix_p95_under_25ms() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False, seed_full_catalog=True)
    dt = datetime(2027, 1, 1, 8, 15, tzinfo=CST)
    probes = ["氨氯地平片", "布洛芬", "藿香正气水", "奥美拉唑", "999感冒灵", "泰诺", "二甲双胍", "利伐沙班"]
    lats = []
    for i in range(120):
        t0 = time.perf_counter()
        evaluate_medication_event(ledger, probes[i % len(probes)], now_dt=dt)
        lats.append((time.perf_counter() - t0) * 1000.0)
    p95 = _p95(lats)
    print(f"\n[PERF] 25-drug RuleEngine mean={np.mean(lats):.2f}ms P95={p95:.2f}ms")
    assert p95 < 25.0


@pytest.mark.asyncio
async def test_perf_04_100_concurrency_burst() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False, seed_full_catalog=True)
    dt = datetime(2027, 1, 1, 8, 15, tzinfo=CST)
    drugs = ["氨氯地平片", "布洛芬", "格华止", "藿香正气水", "波立维"]

    async def worker(i: int) -> str:
        return evaluate_medication_event(ledger, drugs[i % len(drugs)], now_dt=dt).verdict

    t0 = time.perf_counter()
    out = await asyncio.gather(*(worker(i) for i in range(100)))
    elapsed = time.perf_counter() - t0
    rps = 100.0 / max(elapsed, 1e-6)
    print(f"\n[PERF] 100-concurrency burst: {elapsed*1000:.2f}ms ({rps:.1f} RPS)")
    assert len(out) == 100


@pytest.mark.asyncio
async def test_perf_05_300_frame_5min_soak_memory_under_30mib() -> None:
    img = (SAMPLES_DIR / "atorvastatin_box.jpg").read_bytes()
    client = Omni55Client(mode="replay_test")
    await client.connect()
    tracemalloc.start()
    cur0, _ = tracemalloc.get_traced_memory()
    for _ in range(300):
        ack = await client.send_1s_av_slice(audio_pcm_bytes=SILENCE_1S_PCM, image_bytes=img)
        assert ack["sent_to_model"] is True
    cur1, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    growth_mib = (cur1 - cur0) / (1024.0 * 1024.0)
    print(f"\n[PERF] 300-frame (5-min) soak memory growth={growth_mib:.3f} MiB, peak={peak/(1024*1024):.3f} MiB")
    assert growth_mib < 30.0
    await client.close()


def test_perf_06_sqlite_write_throughput_with_concurrent_queries() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    _, m = ledger.match_medication("氨氯地平片")
    t0 = time.perf_counter()
    for i in range(100):
        ledger.append_audit("SOAK_EVT", m[0].med_id, "test", f"evt_{i}", {"i": i})
        if i % 5 == 0:
            hist = ledger.get_history(limit=20)
            assert len(hist["audit_events"]) > 0
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"\n[PERF] 100 SQLite audit writes + 20 caregiver queries: {elapsed_ms:.2f}ms")
    assert elapsed_ms < 500.0


def test_perf_07_pcm_60s_chunking_speed() -> None:
    raw_60s = b"\x00" * (64000 * 60)
    t0 = time.perf_counter()
    chunks = chunk_pcm_f32le_1s(raw_60s)
    ms = (time.perf_counter() - t0) * 1000.0
    assert len(chunks) == 60 and ms < 50.0


def test_perf_08_pii_scrubber_1000_calls() -> None:
    sample = "患者姓名：王阿姨 身份证510104195203041234 手机13800138000 sk-SecretKey123456789"
    t0 = time.perf_counter()
    for _ in range(1000):
        assert "13800138000" not in scrub_sensitive_text(sample)
    assert (time.perf_counter() - t0) * 1000.0 < 300.0


def test_perf_09_debounce_gate_10000_checks() -> None:
    gate = FrameDebounceGate(cooldown_seconds=8.0)
    t0 = time.perf_counter()
    for i in range(10000):
        gate.should_emit(f"k_{i % 20}", now_ts=float(i) * 0.1)
    assert (time.perf_counter() - t0) * 1000.0 < 100.0


def test_perf_10_multi_elder_50_profiles_lookup() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False)
    from app.tools.med_ledger import DEFAULT_ELDER_MEDICATIONS
    for e in range(50):
        for med in DEFAULT_ELDER_MEDICATIONS:
            ledger.upsert_medication(med, elder_id=f"elder_{e:02d}")
    t0 = time.perf_counter()
    for e in range(50):
        st, _ = ledger.match_medication("络活喜", elder_id=f"elder_{e:02d}")
        assert st == "EXACT"
    assert (time.perf_counter() - t0) * 1000.0 < 250.0


def test_perf_11_fastapi_health_50_requests() -> None:
    tc = TestClient(create_app(db_path=":memory:", mode="replay_test"))
    t0 = time.perf_counter()
    for _ in range(50):
        assert tc.get("/api/health").status_code == 200
    assert (time.perf_counter() - t0) * 1000.0 < 1500.0


def test_perf_12_roi_pii_redaction_overhead() -> None:
    guard = VisionGuard()
    img = (SAMPLES_DIR / "atorvastatin_box.jpg").read_bytes()
    t0 = time.perf_counter()
    res = guard.check_frame(img, pii_boxes=[(0, 0, 100, 40), (200, 10, 350, 60)], encode_for_stream=True)
    ms = (time.perf_counter() - t0) * 1000.0
    assert res.ok and res.pii_redacted_regions == 2 and ms < 50.0

"""Category 3 (Boundary / 边界): 18 distinct tests covering midnight, window edges, PCM 64KB framing, 15x barge-in, 20-drug profile & loose pills."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.models import CST, MedicationRule
from app.omni_55_client import Omni55Client, PCM_16K_F32LE_1S_BYTES, chunk_pcm_f32le_1s
from app.tools.interaction_guard import evaluate_medication_event
from app.tools.med_ledger import MedicationLedger, classify_time_window
from app.vision_guard import FrameDebounceGate

AUDIO_DIR = Path(__file__).resolve().parent.parent / "samples" / "audio"


def test_midnight_day_rollover_exact() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    _, m = ledger.match_medication("阿托伐他汀钙片")
    ledger.record_dose(m[0], dt=datetime(2027, 1, 1, 23, 59, tzinfo=CST))
    assert len(ledger.get_today_doses(m[0].med_id, dt=datetime(2027, 1, 1, 23, 59, tzinfo=CST))) == 1
    assert len(ledger.get_today_doses(m[0].med_id, dt=datetime(2027, 1, 2, 0, 1, tzinfo=CST))) == 0


@pytest.mark.parametrize(
    "h,m,expected",
    [
        (0, 0, "bedtime"), (4, 59, "bedtime"), (5, 0, "morning"), (10, 59, "morning"),
        (11, 0, "noon"), (14, 59, "noon"), (15, 0, "evening"), (20, 29, "evening"),
        (20, 30, "bedtime"), (23, 59, "bedtime"),
    ],
)
def test_exact_time_window_minute_boundaries(h: int, m: int, expected: str) -> None:
    assert classify_time_window(datetime(2027, 1, 1, h, m, tzinfo=CST)) == expected


def test_wrong_window_alert_bedtime_drug_in_morning() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    res = evaluate_medication_event(ledger, "阿托伐他汀钙片", now_dt=datetime(2027, 1, 1, 8, 0, tzinfo=CST))
    assert res.verdict == "WARN" and "WRONG_TIME_WINDOW_ALERT" in res.reason_codes


@pytest.mark.parametrize("nbytes,expected_chunks", [(0, 1), (1, 1), (103, 1), (63999, 1), (64000, 1), (64001, 2), (640000, 10)])
def test_pcm_64000_byte_chunking_edge_lengths(nbytes: int, expected_chunks: int) -> None:
    chunks = chunk_pcm_f32le_1s(b"\x01" * nbytes)
    assert len(chunks) == expected_chunks
    assert all(len(c) == PCM_16K_F32LE_1S_BYTES for c in chunks)


def test_all_11_real_audio_pcm_clips_frame_cleanly() -> None:
    files = sorted(AUDIO_DIR.glob("*.f32le.pcm"))
    assert len(files) >= 11
    for f in files:
        chunks = chunk_pcm_f32le_1s(f.read_bytes())
        assert len(chunks) >= 4
        assert all(len(c) == PCM_16K_F32LE_1S_BYTES for c in chunks)


@pytest.mark.asyncio
async def test_rapid_15x_consecutive_bargein() -> None:
    client = Omni55Client(mode="replay_test")
    await client.connect()
    for i in range(15):
        await client.process_inbound_raw(f'{{"type": "response.spoken.delta", "response_id": "r-{i}", "text": "播报{i}"}}')
        ev = await client.handle_barge_in(f"打断第{i}次")
        assert ev.payload["bargein_seq"] == i + 1
    assert client._bargein_count == 15
    await client.close()


def test_20_drug_polypharmacy_elder_profile() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False, seed_full_catalog=True)
    for i in range(5):
        ledger.upsert_medication(
            MedicationRule(
                med_id=f"med_extra_{i}", generic_name=f"慢病辅助片{i}",
                aliases=[f"辅助{i}"], active_ingredients=[f"成分{i}"],
                dosage="1片", windows=["morning"], max_daily_doses=1,
            )
        )
    assert ledger.count_medications() == 20
    res = evaluate_medication_event(ledger, "慢病辅助片4", now_dt=datetime(2027, 1, 1, 8, 10, tzinfo=CST))
    assert res.verdict == "PASS"


@pytest.mark.parametrize("loose_desc", ["散装小白药片", "没有药盒的白色药片", "unboxed loose pill"])
def test_loose_unboxed_white_pill_mandatory_refusal(loose_desc: str) -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    res = evaluate_medication_event(ledger, loose_desc, elder_utterance="桌上捡的能吃吗")
    assert res.verdict == "BLOCK" and "UNBOXED_LOOSE_PILL" in res.reason_codes


def test_ambiguous_partial_names_force_clarify() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False, seed_full_catalog=True)
    for q in ["片", "缓释", "钙", "胶囊", "a"]:
        res = evaluate_medication_event(ledger, q, now_dt=datetime(2027, 1, 1, 8, 10, tzinfo=CST))
        assert res.verdict == "CLARIFY" and "AMBIGUOUS_MED_NAME" in res.reason_codes


def test_frame_debounce_gate_cooldown_boundary() -> None:
    gate = FrameDebounceGate(cooldown_seconds=8.0)
    assert gate.should_emit("dup_amlo", now_ts=100.0) is True
    assert gate.should_emit("dup_amlo", now_ts=107.9) is False
    assert gate.should_emit("dup_amlo", now_ts=108.0) is True

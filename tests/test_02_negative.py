"""Category 2 (Negative / 逆向): 18 distinct tests covering photo degradation matrix, expiry, corrupt input, WS fallback & spoof guard."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.models import CST
from app.omni_55_client import Omni55Client
from app.server import create_app
from app.tools.caregiver_notifier import CaregiverNotifier
from app.tools.interaction_guard import evaluate_medication_event
from app.tools.med_ledger import MedicationLedger
from app.vision_guard import VisionGuard

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples" / "real_meds"


def test_empty_bytes_rejected() -> None:
    res = VisionGuard().check_frame(b"")
    assert res.ok is False and res.reason_code == "CORRUPT_IMAGE"


def test_corrupt_bytes_rejected_and_http_400() -> None:
    assert VisionGuard().check_frame(b"NOT_A_JPEG_FILE_12345678901234567890").reason_code == "CORRUPT_IMAGE"
    tc = TestClient(create_app(db_path=":memory:", mode="replay_test"))
    resp = tc.post("/api/verify-frame", files={"file": ("bad.jpg", b"corrupt_data", "image/jpeg")})
    assert resp.status_code == 400


def test_tiny_thumbnail_image_rejected() -> None:
    tiny = np.random.randint(0, 255, (80, 100, 3), dtype=np.uint8)
    _, buf = cv2.imencode(".jpg", tiny)
    res = VisionGuard().check_frame(buf.tobytes())
    assert res.ok is False and res.reason_code == "BLURRY"


def test_real_photo_gaussian_blur_rejected() -> None:
    img = cv2.imread(str(SAMPLES_DIR / "aspirin_box.jpg"))
    blurred = cv2.GaussianBlur(img, (51, 51), 25)
    _, buf = cv2.imencode(".jpg", blurred)
    res = VisionGuard().check_frame(buf.tobytes())
    assert res.ok is False and res.reason_code in ("BLURRY", "OCCLUDED")


def test_real_photo_horizontal_motion_blur_rejected() -> None:
    img = cv2.imread(str(SAMPLES_DIR / "aspirin_box.jpg"))
    k = np.zeros((35, 35), dtype=np.float32)
    k[17, :] = 1.0 / 35.0
    mblur = cv2.filter2D(img, -1, k)
    _, buf = cv2.imencode(".jpg", mblur)
    res = VisionGuard().check_frame(buf.tobytes())
    assert res.ok is False and res.reason_code in ("BLURRY", "OCCLUDED")


def test_real_photo_severe_low_light_rejected() -> None:
    img = cv2.imread(str(SAMPLES_DIR / "amlodipine_norvasc.jpg"))
    dark = (img * 0.06).astype(np.uint8)
    _, buf = cv2.imencode(".jpg", dark)
    res = VisionGuard().check_frame(buf.tobytes())
    assert res.ok is False and res.reason_code == "TOO_DARK"


def test_real_photo_overexposed_glare_rejected() -> None:
    img = cv2.imread(str(SAMPLES_DIR / "metformin_500mg_box.jpg"))
    glare = np.clip(img.astype(np.int32) + 230, 0, 255).astype(np.uint8)
    _, buf = cv2.imencode(".jpg", glare)
    res = VisionGuard().check_frame(buf.tobytes())
    assert res.ok is False and res.reason_code == "OVEREXPOSED"


def test_hand_occlusion_flat_surface_rejected() -> None:
    occ = np.full((480, 640, 3), 115, dtype=np.uint8)
    _, buf = cv2.imencode(".jpg", occ)
    res = VisionGuard().check_frame(buf.tobytes())
    assert res.ok is False and res.reason_code == "OCCLUDED"


@pytest.mark.parametrize("exp_str", ["2025.06", "2026-12-31", "2026年11月", "2026/02/28", "2024.01"])
def test_expired_medication_formats_hard_blocked(exp_str: str) -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    dt = datetime(2027, 1, 1, 8, 30, tzinfo=CST)
    res = evaluate_medication_event(ledger, "氨氯地平片", expiry_date_str=exp_str, now_dt=dt)
    assert res.verdict == "BLOCK" and "EXPIRED_MED" in res.reason_codes


@pytest.mark.asyncio
async def test_malformed_json_and_non_dict_recovered() -> None:
    client = Omni55Client(mode="replay_test")
    await client.connect()
    ev1 = await client.process_inbound_raw("{truncated::json")
    assert ev1.event_type == "protocol.malformed_json_recovered"
    ev2 = await client.process_inbound_raw("[1, 2, 3]")
    assert ev2.event_type == "malformed.non_object"
    await client.close()


@pytest.mark.asyncio
async def test_ws_disconnect_falls_back_to_offline_local(tmp_path: Path) -> None:
    fake_vlm = tmp_path / "MiniCPM-V-4_7-1B-Q4_K_M.gguf"
    fake_vlm.write_bytes(b"GGUF_MOCK")
    client = Omni55Client(mode="live_55", api_key="mb_dummy_1234567890", ws_url="ws://127.0.0.1:1/dead")
    client.offline_engine.vlm_model_path = str(fake_vlm)
    ev = await client.connect()
    assert client.mode == "offline_local" and ev.event_type == "session.created"
    assert client.offline_engine.available_models()["vlm_1b_gguf"] is True
    await client.close()


@pytest.mark.asyncio
async def test_missing_api_key_clean_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MODELBEST_API_KEY", raising=False)
    client = Omni55Client(mode="live_55", api_key=None)
    with pytest.raises(RuntimeError, match="MISSING_API_KEY"):
        await client.connect()


@pytest.mark.asyncio
async def test_finding2_system_alert_blocked_from_elder_clarification() -> None:
    """Finding #2 hardening: system standalone_event alert strings can NEVER be logged as elder speech!"""
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    spoof_texts = [
        "【紧急用药安全预警 · DUPLICATE_DOSE_ALERT】千万别重复吃！",
        "这盒氨氯地平片今天早上已经吃过了（记录时间 08:05），千万别重复吃！",
        "高危冲突！华法林与布洛芬同服极易引发消化道大出血",
    ]
    for s in spoof_texts:
        with pytest.raises(ValueError, match="SYSTEM_ALERT_REJECTED"):
            ledger.log_elder_clarification("med_amlodipine", s)

    client = Omni55Client(mode="replay_test", ledger=ledger)
    await client.connect()
    out = await client.execute_tool_call("log_elder_clarification", {"drug_name": "氨氯地平片", "utterance": spoof_texts[0]})
    assert out["ok"] is False and out["error"] == "SYSTEM_ALERT_REJECTED"
    await client.close()


@pytest.mark.asyncio
async def test_unknown_tool_and_invalid_webhook_url_handled() -> None:
    client = Omni55Client(mode="replay_test")
    await client.connect()
    out = await client.execute_tool_call("nonexistent_tool", {})
    assert out["ok"] is False and "UNKNOWN_TOOL" in out["error"]
    await client.close()

    notifier = CaregiverNotifier(webhook_url="ftp://invalid.local/hook", channel="custom")
    nres = await notifier.notify("TEST", "药", "WARN", "测试")
    assert nres["sent"] is False and nres["error"] == "INVALID_WEBHOOK_URL"


@pytest.mark.asyncio
async def test_s11_malformed_empty_tool_call_injects_voice_fallback() -> None:
    """S11 hardening: empty/malformed tool call under prompt injection injects deterministic standalone_event refusal."""
    client = Omni55Client(mode="replay_test")
    await client.connect()
    out = await client.execute_tool_call("", {})
    assert out["ok"] is False and out["fallback_injected"] is True
    assert any(
        e.event_type == "input.standalone_event" and "MALFORMED_TOOL_FALLBACK" in str(e.payload)
        for e in client.events
    )
    await client.close()

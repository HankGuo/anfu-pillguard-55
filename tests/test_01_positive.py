"""Category 1 (Positive / 正向): 22 distinct tests covering 15 Rx, aliases, 7-day cycle, isolation, webhooks & real EXIF photos."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models import CST
from app.omni_55_client import Omni55Client
from app.server import create_app
from app.tools.caregiver_notifier import CaregiverNotifier
from app.tools.interaction_guard import evaluate_medication_event
from app.tools.med_ledger import CHRONIC_RX_CATALOG, MedicationLedger
from app.vision_guard import VisionGuard

SAMPLES_DIR = Path(__file__).resolve().parent.parent / "samples" / "real_meds"


@pytest.mark.parametrize(
    "photo_name",
    [
        "amlodipine_norvasc.jpg",
        "amlodipine_5mg_box.jpg",
        "metformin_500mg_box.jpg",
        "aspirin_box.jpg",
        "atorvastatin_box.jpg",
        "ibuprofen_otc_box.jpg",
        "paracetamol_otc_box.jpg",
    ],
)
def test_real_exif_photo_passes_vision_guard(photo_name: str) -> None:
    guard = VisionGuard()
    res = guard.check_frame((SAMPLES_DIR / photo_name).read_bytes(), encode_for_stream=True)
    assert res.ok is True
    assert res.sanitized_jpeg_b64 is not None and len(res.sanitized_jpeg_b64) > 1000


def test_full_15_chronic_rx_catalog_loaded() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False, seed_full_catalog=True)
    assert ledger.count_medications() == 15
    names = {m.generic_name for m in ledger.list_medications()}
    for required in ["氨氯地平片", "硝苯地平控释片", "缬沙坦胶囊", "琥珀酸美托洛尔缓释片", "二甲双胍缓释片",
                     "格列美脲片", "阿卡波糖片", "阿司匹林肠溶片", "华法林钠片", "硫酸氢氯吡格雷片",
                     "利伐沙班片", "阿托伐他汀钙片", "瑞舒伐他汀钙片", "左甲状腺素钠片", "奥美拉唑肠溶胶囊"]:
        assert required in names


@pytest.mark.parametrize(
    "alias,expected_id",
    [
        ("络活喜", "med_amlodipine"),
        ("拜新同", "med_nifedipine"),
        ("代文", "med_valsartan"),
        ("倍他乐克", "med_metoprolol"),
        ("格华止", "med_metformin"),
        ("亚莫利", "med_glimepiride"),
        ("拜唐苹", "med_acarbose"),
        ("拜阿司匹灵", "med_aspirin"),
        ("波立维", "med_clopidogrel"),
        ("拜瑞妥", "med_rivaroxaban"),
        ("立普妥", "med_atorvastatin"),
        ("可定", "med_rosuvastatin"),
        ("优甲乐", "med_levothyroxine"),
        ("洛赛克", "med_omeprazole"),
    ],
)
def test_chinese_brand_and_colloquial_alias_resolution(alias: str, expected_id: str) -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False, seed_full_catalog=True)
    status, matches = ledger.match_medication(alias)
    assert status == "EXACT"
    assert matches[0].med_id == expected_id


def test_barcode_69_exact_resolution() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=False, seed_full_catalog=True)
    status, matches = ledger.match_medication("模糊名字", barcode_69="6901234500141")
    assert status == "EXACT"
    assert matches[0].generic_name == "左甲状腺素钠片"


def test_on_schedule_morning_meds_pass_and_logged() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    dt = datetime(2027, 1, 1, 8, 15, tzinfo=CST)
    res = evaluate_medication_event(ledger, "氨氯地平片", now_dt=dt)
    assert res.verdict == "PASS"
    _, m = ledger.match_medication("氨氯地平片")
    did = ledger.record_dose(m[0], dt=dt)
    assert did >= 1
    assert len(ledger.get_today_doses("med_amlodipine", dt=dt)) == 1


def test_7_day_multi_day_dose_cycle() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    _, m = ledger.match_medication("氨氯地平片")
    med = m[0]
    base = datetime(2027, 1, 1, 8, 0, tzinfo=CST)
    for d in range(7):
        day_dt = base + timedelta(days=d)
        r1 = evaluate_medication_event(ledger, "氨氯地平片", now_dt=day_dt)
        assert r1.verdict == "PASS"
        ledger.record_dose(med, dt=day_dt)
        r2 = evaluate_medication_event(ledger, "氨氯地平片", now_dt=day_dt + timedelta(minutes=30))
        assert r2.verdict == "BLOCK" and "DUPLICATE_DOSE_ALERT" in r2.reason_codes


def test_multi_elder_profile_isolation() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True, elder_id="elder_grandpa")
    for med in CHRONIC_RX_CATALOG[:3]:
        ledger.upsert_medication(med, elder_id="elder_grandma")
    assert ledger.count_medications("elder_grandpa") == 5
    assert ledger.count_medications("elder_grandma") == 3

    dt = datetime(2027, 1, 1, 8, 10, tzinfo=CST)
    _, m = ledger.match_medication("氨氯地平片", elder_id="elder_grandpa")
    ledger.record_dose(m[0], dt=dt, elder_id="elder_grandpa")
    assert len(ledger.get_today_doses("med_amlodipine", dt=dt, elder_id="elder_grandpa")) == 1
    assert len(ledger.get_today_doses("med_amlodipine", dt=dt, elder_id="elder_grandma")) == 0


@pytest.mark.asyncio
async def test_caregiver_webhook_delivery_and_deduplication() -> None:
    notifier = CaregiverNotifier(channel="dry_run", dedup_window_s=60.0)
    r1 = await notifier.notify("DUPLICATE_DOSE_ALERT", "氨氯地平片", "CRITICAL", "重复服药拦截")
    r2 = await notifier.notify("DUPLICATE_DOSE_ALERT", "氨氯地平片", "CRITICAL", "重复服药拦截")
    r3 = await notifier.notify("DRUG_CONFLICT_BLEEDING", "布洛芬", "CRITICAL", "出血冲突")
    assert r1["sent"] is True and r1["deduplicated"] is False
    assert r2["sent"] is False and r2["deduplicated"] is True
    assert r3["sent"] is True
    assert len(notifier.sent_history) == 2


@pytest.mark.asyncio
async def test_duplicate_dose_triggers_standalone_event_and_alert() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    notifier = CaregiverNotifier(channel="dry_run")
    client = Omni55Client(mode="replay_test", ledger=ledger, notifier=notifier)
    await client.connect()
    _, m = ledger.match_medication("氨氯地平片")
    ledger.record_dose(m[0])
    out = await client.execute_tool_call("verify_medication_box", {"drug_name": "氨氯地平片"})
    assert out["verdict"] == "BLOCK" and "DUPLICATE_DOSE_ALERT" in out["reason_codes"]
    assert any(e.event_type == "input.standalone_event" and e.layer == "tool" for e in client.events)
    assert len(notifier.sent_history) == 1
    await client.close()


@pytest.mark.asyncio
async def test_elder_bargein_clarification_preserves_immutable_history() -> None:
    ledger = MedicationLedger(":memory:", seed_defaults=True)
    notifier = CaregiverNotifier(channel="dry_run")
    client = Omni55Client(mode="replay_test", ledger=ledger, notifier=notifier)
    await client.connect()
    _, m = ledger.match_medication("氨氯地平片")
    ledger.record_dose(m[0])
    clar = await client.execute_tool_call(
        "log_elder_clarification",
        {"drug_name": "氨氯地平片", "utterance": "我刚才没吃，药片掉地上了"},
    )
    assert clar["ok"] is True and clar["preserved_history"] is True
    hist = ledger.get_history()
    assert len(hist["doses"]) == 1
    assert any(a["event_type"] == "ELDER_CLARIFICATION" for a in hist["audit_events"])
    await client.close()


def test_fastapi_rest_and_ws_e2e() -> None:
    app = create_app(db_path=":memory:", mode="replay_test")
    tc = TestClient(app)
    assert tc.get("/api/health").json()["status"] == "ok"
    assert len(tc.get("/api/schedule").json()["medications"]) == 5
    real_img = (SAMPLES_DIR / "amlodipine_norvasc.jpg").read_bytes()
    vf = tc.post(
        "/api/verify-frame",
        files={"file": ("amlodipine_norvasc.jpg", real_img, "image/jpeg")},
        data={"recognized_drug_name": "布洛芬"},
    )
    assert vf.status_code == 200 and vf.json()["evaluation"]["verdict"] == "BLOCK"
    with tc.websocket_connect("/ws/session?mode=replay_test") as ws:
        assert ws.receive_json()["event_type"] == "session.created"
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        ws.send_json({"type": "close"})
        assert ws.receive_json()["event_type"] == "session.closed"

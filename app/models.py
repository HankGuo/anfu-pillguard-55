"""Shared data structures and 3-layer architecture event envelopes for PillGuard 5.5."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field

CST = timezone(timedelta(hours=8))

LayerTag = Literal["model", "app", "tool"]
SeverityTag = Literal["INFO", "WARN", "HIGH", "CRITICAL"]
TimeWindow = Literal["morning", "noon", "evening", "bedtime"]


def now_cst() -> datetime:
    return datetime.now(CST)


def now_cst_iso() -> str:
    return now_cst().isoformat(timespec="seconds")


class LayerEvent(BaseModel):
    """Every runtime event carries an explicit 3-layer tag per competition rules."""
    event_type: str
    layer: LayerTag
    timestamp: str = Field(default_factory=now_cst_iso)
    session_id: str = "default"
    severity: SeverityTag = "INFO"
    message: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


class VisionCheckResult(BaseModel):
    ok: bool
    reason_code: str  # OK | BLURRY | TOO_DARK | OVEREXPOSED | OCCLUDED | CORRUPT_IMAGE
    elder_prompt: str = ""
    sharpness_score: float = 0.0
    brightness_mean: float = 0.0
    contrast_std: float = 0.0
    width: int = 0
    height: int = 0
    barcodes: list[str] = Field(default_factory=list)
    pii_redacted_regions: int = 0
    elapsed_ms: float = 0.0
    sanitized_jpeg_b64: Optional[str] = None


class MedicationRule(BaseModel):
    med_id: str
    generic_name: str
    aliases: list[str] = Field(default_factory=list)
    active_ingredients: list[str] = Field(default_factory=list)
    dosage: str
    windows: list[TimeWindow]
    max_daily_doses: int = 1
    barcode_69: Optional[str] = None
    notes: str = ""


class SafetyEvaluationResult(BaseModel):
    verdict: Literal["PASS", "WARN", "BLOCK", "CLARIFY"]
    reason_codes: list[str] = Field(default_factory=list)
    severity: SeverityTag = "INFO"
    matched_med_id: Optional[str] = None
    matched_generic_name: Optional[str] = None
    elder_spoken_guidance: str
    caregiver_alert_needed: bool = False
    standalone_event_needed: bool = False
    disclaimer: str = "本提示仅依据您录入的医嘱台账与药品说明书公开成分进行核对，不构成医疗诊断或处方建议；如有身体不适请及时就医或咨询医师。"
    details: dict[str, Any] = Field(default_factory=dict)

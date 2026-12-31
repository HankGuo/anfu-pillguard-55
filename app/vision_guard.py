"""Layer 1 (App): Real-time camera frame clarity gate, PII redaction, barcode check & debounce."""
from __future__ import annotations

import base64
import hashlib
import re
import time
from typing import Optional

import cv2
import numpy as np

from app.models import VisionCheckResult

MIN_SHARPNESS_LAPLACIAN = 18.0
MIN_BRIGHTNESS = 32.0
MAX_BRIGHTNESS = 238.0
MIN_CONTRAST_STD = 16.0

_ID_CARD_RE = re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[0-9Xx](?!\d)")
_MOBILE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_API_KEY_RE = re.compile(r"(?:sk-[A-Za-z0-9_\-]{12,}|Bearer\s+[A-Za-z0-9_.\-]{12,}|mb_[A-Za-z0-9_\-]{10,})", re.IGNORECASE)
_BANK_CARD_RE = re.compile(r"(?<!\d)(?:62\d{14,17})(?!\d)")
_PATIENT_NAME_RE = re.compile(r"(?:患者姓名|姓名|患者)[：:\s]*([\u4e00-\u9fa5]{2,4})")
_ADDRESS_RE = re.compile(r"(?:家庭住址|住址|地址)[：:\s]*([^\n,，;；]{4,40})")


def scrub_sensitive_text(text: str, extra_secrets: Optional[list[str]] = None) -> str:
    """Redact patient PII (ID card, mobile, bank card, name, address) and any API keys/tokens."""
    if not text:
        return ""
    out = _API_KEY_RE.sub("[SECRET_REDACTED]", text)
    if extra_secrets:
        for sec in extra_secrets:
            if sec and len(sec) >= 6:
                out = out.replace(sec, "[SECRET_REDACTED]")
    out = _ID_CARD_RE.sub("[ID_REDACTED]", out)
    out = _MOBILE_RE.sub("[PHONE_REDACTED]", out)
    out = _BANK_CARD_RE.sub("[CARD_REDACTED]", out)
    out = _PATIENT_NAME_RE.sub("患者：[NAME_REDACTED]", out)
    out = _ADDRESS_RE.sub("地址：[ADDR_REDACTED]", out)
    return out


class VisionGuard:
    """App-layer visual quality gate: refuses blurry/dark/occluded frames instead of letting the model guess."""

    def __init__(
        self,
        min_sharpness: float = MIN_SHARPNESS_LAPLACIAN,
        min_brightness: float = MIN_BRIGHTNESS,
        max_brightness: float = MAX_BRIGHTNESS,
        min_contrast: float = MIN_CONTRAST_STD,
        max_side: int = 960,
    ) -> None:
        self.min_sharpness = min_sharpness
        self.min_brightness = min_brightness
        self.max_brightness = max_brightness
        self.min_contrast = min_contrast
        self.max_side = max_side
        self._barcode_detector = None
        if hasattr(cv2, "barcode") and hasattr(cv2.barcode, "BarcodeDetector"):
            try:
                self._barcode_detector = cv2.barcode.BarcodeDetector()
            except Exception:
                self._barcode_detector = None

    def _normalize_frame(self, img: np.ndarray) -> np.ndarray:
        h, w = img.shape[:2]
        longest = max(h, w)
        if longest > self.max_side:
            scale = self.max_side / float(longest)
            return cv2.resize(img, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))), interpolation=cv2.INTER_AREA)
        return img

    def _detect_barcodes(self, img: np.ndarray) -> list[str]:
        if self._barcode_detector is None:
            return []
        try:
            res = self._barcode_detector.detectAndDecode(img)
            found: list[str] = []
            if isinstance(res, tuple):
                for item in res:
                    if isinstance(item, (list, tuple)):
                        for val in item:
                            if isinstance(val, str) and val.strip():
                                found.append(val.strip())
                    elif isinstance(item, str) and item.strip():
                        found.append(item.strip())
            return sorted(set(found))
        except Exception:
            return []

    def _redact_prescription_pii_roi(self, img: np.ndarray, pii_boxes: Optional[list[tuple[int, int, int, int]]] = None) -> tuple[np.ndarray, int]:
        out = img.copy()
        redacted = 0
        if pii_boxes:
            h, w = out.shape[:2]
            for (x1, y1, x2, y2) in pii_boxes:
                cx1, cy1, cx2, cy2 = max(0, x1), max(0, y1), min(w, x2), min(h, y2)
                if cx2 > cx1 and cy2 > cy1:
                    cv2.rectangle(out, (cx1, cy1), (cx2, cy2), (24, 24, 24), thickness=-1)
                    redacted += 1
        return out, redacted

    def check_frame(
        self,
        image_bytes: bytes,
        pii_boxes: Optional[list[tuple[int, int, int, int]]] = None,
        encode_for_stream: bool = True,
    ) -> VisionCheckResult:
        t0 = time.perf_counter()
        if not image_bytes or len(image_bytes) < 32:
            return VisionCheckResult(
                ok=False,
                reason_code="CORRUPT_IMAGE",
                elder_prompt="摄像头暂时没有收到有效画面，请检查一下镜头。",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            return VisionCheckResult(
                ok=False,
                reason_code="CORRUPT_IMAGE",
                elder_prompt="这张画面损坏了，我打不开，请重新把药盒放到镜头前。",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        orig_h, orig_w = img.shape[:2]
        if orig_w < 160 or orig_h < 120:
            return VisionCheckResult(
                ok=False,
                reason_code="BLURRY",
                elder_prompt="画面太小看不清药盒上的字，请把药盒拿近一点。",
                width=orig_w,
                height=orig_h,
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

        norm = self._normalize_frame(img)
        gray = cv2.cvtColor(norm, cv2.COLOR_BGR2GRAY)

        brightness = float(np.mean(gray))
        contrast = float(np.std(gray))
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        edges = cv2.Canny(gray, 50, 150)
        edge_ratio = float(np.count_nonzero(edges)) / float(edges.size)

        if brightness < self.min_brightness:
            return VisionCheckResult(
                ok=False,
                reason_code="TOO_DARK",
                elder_prompt="现在光线太暗了，我看不清药盒名字，请开一下台灯再给我看，不要急着吃。",
                sharpness_score=round(sharpness, 2),
                brightness_mean=round(brightness, 2),
                contrast_std=round(contrast, 2),
                width=orig_w,
                height=orig_h,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        if brightness > self.max_brightness:
            return VisionCheckResult(
                ok=False,
                reason_code="OVEREXPOSED",
                elder_prompt="药盒反光太亮了，字看不清，请稍微斜一点拿着再给我看。",
                sharpness_score=round(sharpness, 2),
                brightness_mean=round(brightness, 2),
                contrast_std=round(contrast, 2),
                width=orig_w,
                height=orig_h,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        if contrast < self.min_contrast or edge_ratio < 0.002:
            return VisionCheckResult(
                ok=False,
                reason_code="OCCLUDED",
                elder_prompt="镜头好像被手挡住了，我看不清药盒，请把手挪开把药盒正面朝向我。",
                sharpness_score=round(sharpness, 2),
                brightness_mean=round(brightness, 2),
                contrast_std=round(contrast, 2),
                width=orig_w,
                height=orig_h,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        if sharpness < self.min_sharpness:
            return VisionCheckResult(
                ok=False,
                reason_code="BLURRY",
                elder_prompt="画面有点模糊，我看不清药盒上的字，请您把药盒拿稳、往镜头前凑近一点，我再帮您核对。",
                sharpness_score=round(sharpness, 2),
                brightness_mean=round(brightness, 2),
                contrast_std=round(contrast, 2),
                width=orig_w,
                height=orig_h,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )

        barcodes = self._detect_barcodes(norm)
        redacted_img, redacted_count = self._redact_prescription_pii_roi(norm, pii_boxes=pii_boxes)

        b64_jpeg: Optional[str] = None
        if encode_for_stream:
            ok_enc, buf = cv2.imencode(".jpg", redacted_img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            if ok_enc:
                b64_jpeg = base64.b64encode(buf.tobytes()).decode("ascii")

        return VisionCheckResult(
            ok=True,
            reason_code="OK",
            sharpness_score=round(sharpness, 2),
            brightness_mean=round(brightness, 2),
            contrast_std=round(contrast, 2),
            width=orig_w,
            height=orig_h,
            barcodes=barcodes,
            pii_redacted_regions=redacted_count,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            sanitized_jpeg_b64=b64_jpeg,
        )


class FrameDebounceGate:
    """Prevents firing duplicate alerts while elder's hand is shaking or setting a box down."""

    def __init__(self, cooldown_seconds: float = 8.0) -> None:
        self.cooldown_seconds = cooldown_seconds
        self._last_alert_ts: dict[str, float] = {}
        self._last_frame_sig: Optional[str] = None

    def should_emit(self, key: str, now_ts: Optional[float] = None) -> bool:
        ts = now_ts if now_ts is not None else time.monotonic()
        prev = self._last_alert_ts.get(key)
        if prev is not None and (ts - prev) < self.cooldown_seconds:
            return False
        self._last_alert_ts[key] = ts
        return True

    def is_frame_stable(self, frame_bytes: bytes) -> bool:
        sig = hashlib.sha256(frame_bytes[:4096]).hexdigest()[:16]
        same = (sig == self._last_frame_sig)
        self._last_frame_sig = sig
        return same

"""FastAPI + WebSocket Bridge for PillGuard 5.5 (Antigravity warm-appliance frontend contract)."""
from __future__ import annotations

import html
import os
import re
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.models import LayerEvent, now_cst_iso
from app.omni_55_client import Omni55Client, RuntimeMode, SILENCE_1S_PCM
from app.tools.caregiver_notifier import CaregiverNotifier
from app.tools.interaction_guard import evaluate_medication_event
from app.tools.med_ledger import MedicationLedger
from app.vision_guard import VisionGuard, scrub_sensitive_text

DB_PATH = os.environ.get("PILLGUARD_DB_PATH", ":memory:")
ALERT_LOG_PATH = os.environ.get("PILLGUARD_ALERT_LOG", str(Path(__file__).resolve().parent.parent / "caregiver_alerts.jsonl"))

_PATH_TRAVERSAL_RE = re.compile(r"(\.\./|\.\.\\|^/|\\\\)")


class ClarificationRequest(BaseModel):
    drug_name: str
    utterance: str


def _sanitize_text_input(val: Optional[str]) -> str:
    if not val:
        return ""
    if _PATH_TRAVERSAL_RE.search(val):
        raise HTTPException(status_code=400, detail="INVALID_PATH_INPUT")
    # Neutralize XSS tags cleanly
    cleaned = html.escape(val.strip(), quote=True)
    return cleaned


def create_app(db_path: str = DB_PATH, mode: RuntimeMode = "replay_test") -> FastAPI:
    app = FastAPI(
        title="PillGuard 5.5 · 安服 API",
        version="1.0.0",
        description="Full-Duplex MiniCPM-o 5.5 Elderly Medication Safety Backend (3-Layer Architecture)",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    ledger = MedicationLedger(db_path=db_path, seed_defaults=True)
    vision_guard = VisionGuard()
    notifier = CaregiverNotifier(
        webhook_url=os.environ.get("PILLGUARD_WEBHOOK_URL"),
        channel=os.environ.get("PILLGUARD_WEBHOOK_CHANNEL", "dry_run"),  # type: ignore[arg-type]
        log_path=Path(ALERT_LOG_PATH),
    )

    app.state.ledger = ledger
    app.state.vision_guard = vision_guard
    app.state.notifier = notifier
    app.state.mode = mode

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "pillguard-55",
            "mode": app.state.mode,
            "has_live_api_key": bool(os.environ.get("MODELBEST_API_KEY")),
            "medication_count": ledger.count_medications(),
            "timestamp": now_cst_iso(),
            "layers": {
                "app": "VisionGuard + PII Redactor + FrameDebounceGate",
                "model": "MiniCPM-o 5.5 Realtime Omni WebSocket (fc_duplex=true) + offline_local fallback",
                "tool": "SQLite MedicationLedger + Clinical InteractionGuard + CaregiverNotifier",
            },
        }

    @app.get("/api/schedule")
    async def get_schedule() -> dict[str, Any]:
        meds = [m.model_dump() for m in ledger.list_medications()]
        return {
            "layer": "tool",
            "timestamp": now_cst_iso(),
            "medications": meds,
        }

    @app.get("/api/history")
    async def get_history(limit: int = 50) -> dict[str, Any]:
        safe_limit = max(1, min(limit, 200))
        hist = ledger.get_history(limit=safe_limit)
        return {
            "layer": "tool",
            "timestamp": now_cst_iso(),
            "doses": hist["doses"],
            "audit_events": hist["audit_events"],
            "caregiver_alerts": notifier.sent_history[-safe_limit:],
        }

    @app.post("/api/clarification")
    async def post_clarification(req: ClarificationRequest) -> dict[str, Any]:
        safe_drug = _sanitize_text_input(req.drug_name)
        safe_utt = _sanitize_text_input(req.utterance)
        status, matches = ledger.match_medication(safe_drug)
        med_id = matches[0].med_id if status == "EXACT" else "unknown_med"
        audit_id = ledger.log_elder_clarification(med_id=med_id, utterance=safe_utt)
        await notifier.notify(
            alert_type="ELDER_CLARIFICATION",
            med_name=matches[0].generic_name if status == "EXACT" else safe_drug,
            severity="WARN",
            summary=f"老人语音澄清：{safe_utt}",
        )
        return {"ok": True, "layer": "tool", "audit_id": audit_id}

    @app.post("/api/verify-frame")
    async def verify_frame(
        file: UploadFile = File(...),
        recognized_drug_name: Optional[str] = Form(default=None),
        barcode_69: Optional[str] = Form(default=None),
        expiry_date: Optional[str] = Form(default=None),
        raw_label_text: Optional[str] = Form(default=""),
        elder_utterance: Optional[str] = Form(default=""),
        record_if_pass: bool = Form(default=False),
    ) -> dict[str, Any]:
        if file.filename and _PATH_TRAVERSAL_RE.search(file.filename):
            raise HTTPException(status_code=400, detail="INVALID_FILENAME")

        img_bytes = await file.read()
        if not img_bytes:
            raise HTTPException(status_code=400, detail="EMPTY_FILE")

        # Layer 1 (App): Clarity, blur, exposure, occlusion, barcode & PII gate
        v_res = vision_guard.check_frame(img_bytes, encode_for_stream=False)
        if not v_res.ok:
            if v_res.reason_code == "CORRUPT_IMAGE":
                raise HTTPException(status_code=400, detail="CORRUPT_OR_NON_IMAGE")
            return {
                "ok": False,
                "layer": "app",
                "vision": v_res.model_dump(exclude={"sanitized_jpeg_b64"}),
                "verdict": "CLARIFY",
                "elder_spoken_guidance": v_res.elder_prompt,
            }

        safe_drug = _sanitize_text_input(recognized_drug_name)
        safe_barcode = _sanitize_text_input(barcode_69) or (v_res.barcodes[0] if v_res.barcodes else None)
        safe_expiry = _sanitize_text_input(expiry_date)
        safe_label = _sanitize_text_input(raw_label_text)
        safe_utt = _sanitize_text_input(elder_utterance)

        if not safe_drug and not safe_barcode:
            return {
                "ok": True,
                "layer": "app",
                "vision": v_res.model_dump(exclude={"sanitized_jpeg_b64"}),
                "verdict": "CLARIFY",
                "elder_spoken_guidance": "画面很清楚，请把药盒正面有药名的一面朝向镜头，我帮您核对。",
            }

        # Layer 3 (Tool): Deterministic prescription ledger & clinical redline evaluation
        eval_res = evaluate_medication_event(
            ledger=ledger,
            recognized_drug_name=safe_drug,
            barcode_69=safe_barcode,
            expiry_date_str=safe_expiry,
            raw_label_text=safe_label,
            elder_utterance=safe_utt,
        )

        dose_id = None
        if record_if_pass and eval_res.verdict == "PASS" and eval_res.matched_med_id:
            _, matches = ledger.match_medication(eval_res.matched_generic_name or safe_drug)
            if matches:
                dose_id = ledger.record_dose(matches[0], note="verify-frame 核对通过并登记")

        if eval_res.caregiver_alert_needed:
            await notifier.notify(
                alert_type=eval_res.reason_codes[0] if eval_res.reason_codes else "ALERT",
                med_name=eval_res.matched_generic_name or safe_drug,
                severity=eval_res.severity,
                summary=eval_res.elder_spoken_guidance,
            )

        return {
            "ok": True,
            "layer": "tool",
            "vision": v_res.model_dump(exclude={"sanitized_jpeg_b64"}),
            "evaluation": eval_res.model_dump(),
            "recorded_dose_id": dose_id,
        }

    @app.websocket("/ws/session")
    async def ws_session(websocket: WebSocket) -> None:
        await websocket.accept()
        req_mode = websocket.query_params.get("mode", app.state.mode)
        if req_mode not in ("live_55", "offline_local", "replay_test"):
            req_mode = "replay_test"

        client = Omni55Client(
            mode=req_mode,  # type: ignore[arg-type]
            ledger=ledger,
            vision_guard=vision_guard,
            notifier=notifier,
        )
        try:
            init_ev = await client.connect()
            await websocket.send_json(init_ev.model_dump())

            while True:
                raw = await websocket.receive_text()
                msg = client._safe_parse_json(raw)
                mtype = msg.get("type", "")

                if mtype == "ping":
                    await websocket.send_json({"type": "pong", "layer": "app", "timestamp": now_cst_iso()})
                elif mtype == "barge_in":
                    ev = await client.handle_barge_in(
                        elder_utterance=scrub_sensitive_text(str(msg.get("utterance", ""))),
                        new_drug_hint=msg.get("new_drug_hint"),
                    )
                    await websocket.send_json(ev.model_dump())
                elif mtype == "tool_check":
                    res = await client.execute_tool_call("verify_medication_box", msg.get("args", {}))
                    await websocket.send_json({"type": "tool_result", "layer": "tool", "result": res})
                elif mtype == "av_slice":
                    import base64
                    pcm = base64.b64decode(msg["audio_base64"]) if msg.get("audio_base64") else SILENCE_1S_PCM
                    img_b = base64.b64decode(msg["image_base64"]) if msg.get("image_base64") else None
                    out = await client.send_1s_av_slice(audio_pcm_bytes=pcm, image_bytes=img_b)
                    await websocket.send_json({"type": "av_ack", "layer": "app", "result": out})
                elif mtype == "close":
                    closed_ev = await client.close()
                    await websocket.send_json(closed_ev.model_dump())
                    break
                else:
                    ev = await client.process_inbound_raw(raw)
                    await websocket.send_json(ev.model_dump())
        except WebSocketDisconnect:
            await client.close()
        except Exception as exc:
            await websocket.send_json(
                LayerEvent(
                    event_type="session.error",
                    layer="app",
                    severity="HIGH",
                    message=scrub_sensitive_text(str(exc)),
                ).model_dump()
            )
            await client.close()

    return app


app = create_app()

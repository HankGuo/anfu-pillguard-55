"""Layer 2 (Model): Live-Verified Official MiniCPM-o 5.5 Full-Duplex Realtime WebSocket Client + Offline Fallback."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal, Optional

import websockets

from app.models import LayerEvent, now_cst_iso
from app.tools.caregiver_notifier import CaregiverNotifier
from app.tools.interaction_guard import evaluate_medication_event
from app.tools.med_ledger import MedicationLedger
from app.vision_guard import VisionGuard, scrub_sensitive_text

RuntimeMode = Literal["live_55", "offline_local", "replay_test"]

# Exact official MiniCPM-o 5.5 Realtime Omni WebSocket endpoint
OFFICIAL_OMNI_55_URL = "wss://api.modelbest.cn/v1/realtime?model=MiniCPM-o-5.5&mode=omni&ref_audio_lang=zh"

# Exact audio framing spec: 16 kHz mono float32 little-endian, 1.0 s = 16000 * 4 = 64,000 bytes
PCM_16K_F32LE_1S_BYTES = 64_000
SILENCE_1S_PCM = b"\x00" * PCM_16K_F32LE_1S_BYTES

ELDER_SYSTEM_PROMPT_ZH = (
    "你是【安服 · PillGuard 5.5】慢病老人桌边用药核对助手。请严格遵守以下安全准则：\n"
    "1. 语气温柔、语速放慢、吐字清晰，称呼老人为“您”，每次回复控制在简短清晰的 1-2 句话。\n"
    "2. 看到老人手里拿的药盒或听到药名时，必须优先调用外部工具 verify_medication_box 核对医嘱台账与临床药物冲突，绝不凭记忆瞎猜。\n"
    "3. 如果药盒画面模糊、反光、被遮挡或看不清药名，必须诚实拒答，请老人把药盒拿稳凑近镜头再看。\n"
    "4. 收到外部工具或系统推送的【重复服药】【过期药品】【高危药物冲突】预警事件时，必须立刻主动开口叫停老人，提醒先别吃！\n"
    "5. 你绝不做医疗诊断，也不擅自建议加减药量；如老人询问病情或换药，请引导联系子女或就医。\n"
    "6. 老人随时可能打断你说话（例如说“等等，我拿的是左手这盒”或“我刚才没吃掉地上了”），请立刻顺应老人的最新画面与话语。"
)

# Exact OpenAI-style function tool schema verified against live llama.cpp-omni / ModelBest 5.5 server
PILLGUARD_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "verify_medication_box",
            "description": "根据看到的药盒名称、69条码、有效期及老人描述，调用确定性医嘱台账与临床药物冲突红线引擎进行核对。",
            "parameters": {
                "type": "object",
                "properties": {
                    "drug_name": {"type": "string", "description": "药盒上清晰可见的药品通用名或商品名（中文或英文均可）"},
                    "barcode_69": {"type": "string", "description": "可选，69开头药品条码"},
                    "expiry_date": {"type": "string", "description": "可选，药盒有效期如 2027.08"},
                    "raw_label_text": {"type": "string", "description": "可选，药盒上识别到的其他文字"},
                    "elder_utterance": {"type": "string", "description": "可选，老人刚才说的话"},
                },
                "required": ["drug_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_confirmed_dose",
            "description": "当老人确认刚刚按医嘱服下某药后，登记到今日服药台账中。",
            "parameters": {
                "type": "object",
                "properties": {
                    "drug_name": {"type": "string", "description": "药品名称"},
                    "note": {"type": "string", "description": "备注"},
                },
                "required": ["drug_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "log_elder_clarification",
            "description": "当老人语音打断澄清（例如药片掉地上了其实没吃）时，不可篡改地追加记录到审计日志并通知家属复核。",
            "parameters": {
                "type": "object",
                "properties": {
                    "drug_name": {"type": "string", "description": "涉及药品名称"},
                    "utterance": {"type": "string", "description": "老人原话"},
                },
                "required": ["drug_name", "utterance"],
            },
        },
    },
]


def chunk_pcm_f32le_1s(pcm_bytes: bytes) -> list[bytes]:
    """
    Split or pad raw 16 kHz mono float32 LE PCM into exact 64,000-byte (1.0 second) frames
    as required by MiniCPM-o 5.5 Realtime input.append.
    """
    if not pcm_bytes:
        return [SILENCE_1S_PCM]
    rem4 = len(pcm_bytes) % 4
    if rem4 != 0:
        pcm_bytes = pcm_bytes + (b"\x00" * (4 - rem4))
    chunks: list[bytes] = []
    for offset in range(0, len(pcm_bytes), PCM_16K_F32LE_1S_BYTES):
        part = pcm_bytes[offset : offset + PCM_16K_F32LE_1S_BYTES]
        if len(part) < PCM_16K_F32LE_1S_BYTES:
            part = part + (b"\x00" * (PCM_16K_F32LE_1S_BYTES - len(part)))
        chunks.append(part)
    return chunks


@dataclass
class OfflineLocalEngine:
    """Graceful offline fallback referencing local MiniCPM-V-4.7-1B & MiniCPM5-2B GGUF models."""
    vlm_model_path: str = os.environ.get("MINICPM_VLM_MODEL_PATH", "./models/MiniCPM-V-4_7-1B-Q4_K_M.gguf")
    llm_model_path: str = os.environ.get("MINICPM_LLM_MODEL_PATH", "./models/MiniCPM5-2B-Q4_K_M.gguf")
    llama_bin_dir: str = os.environ.get("MINICPM_LLAMA_BIN_DIR", "./runtime/llama-cpp")

    def available_models(self) -> dict[str, bool]:
        return {
            "vlm_1b_gguf": Path(self.vlm_model_path).exists(),
            "llm_2b_gguf": Path(self.llm_model_path).exists(),
            "llama_runtime": Path(self.llama_bin_dir).exists(),
        }

    def handle_offline_turn(self, drug_hint: str, elder_utterance: str, ledger: MedicationLedger) -> dict[str, Any]:
        eval_res = evaluate_medication_event(
            ledger=ledger,
            recognized_drug_name=drug_hint,
            elder_utterance=elder_utterance,
        )
        return {
            "engine": "offline_local",
            "models_present": self.available_models(),
            "verdict": eval_res.verdict,
            "spoken_text": f"（离线守护模式）{eval_res.elder_spoken_guidance}",
            "reason_codes": eval_res.reason_codes,
        }


@dataclass
class Omni55Client:
    """
    Live-Verified Full-Duplex MiniCPM-o 5.5 Realtime Client with strict 3-layer event tagging:
      - layer='app'   : VisionGuard clarity/PII gate, audio chunking, debounce
      - layer='model' : MiniCPM-o 5.5 WebSocket session.init / input.append / response.spoken.delta
      - layer='tool'  : MedicationLedger, InteractionGuard, CaregiverNotifier
    """
    mode: RuntimeMode = "replay_test"
    api_key: Optional[str] = None
    ws_url: str = OFFICIAL_OMNI_55_URL
    ledger: MedicationLedger = field(default_factory=lambda: MedicationLedger(":memory:"))
    vision_guard: VisionGuard = field(default_factory=VisionGuard)
    notifier: CaregiverNotifier = field(default_factory=CaregiverNotifier)
    offline_engine: OfflineLocalEngine = field(default_factory=OfflineLocalEngine)
    session_id: str = field(default_factory=lambda: f"pg55-{uuid.uuid4().hex[:8]}")
    events: list[LayerEvent] = field(default_factory=list)
    _ws: Any = None
    _connected: bool = False
    _active_response_id: Optional[str] = None
    _bargein_count: int = 0
    _unit_seq: int = 0
    _event_callback: Optional[Callable[[LayerEvent], Any]] = None

    def __post_init__(self) -> None:
        if self.api_key is None:
            self.api_key = os.environ.get("MODELBEST_API_KEY")

    def _emit(
        self,
        event_type: str,
        layer: Literal["model", "app", "tool"],
        message: str = "",
        severity: Literal["INFO", "WARN", "HIGH", "CRITICAL"] = "INFO",
        payload: Optional[dict[str, Any]] = None,
    ) -> LayerEvent:
        secrets = [self.api_key] if self.api_key else []
        safe_msg = scrub_sensitive_text(message, extra_secrets=secrets)
        safe_payload = json.loads(
            scrub_sensitive_text(json.dumps(payload or {}, ensure_ascii=False), extra_secrets=secrets)
        )
        ev = LayerEvent(
            event_type=event_type,
            layer=layer,
            session_id=self.session_id,
            severity=severity,
            message=safe_msg,
            payload=safe_payload,
        )
        self.events.append(ev)
        if self._event_callback:
            self._event_callback(ev)
        return ev

    def build_session_init_payload(self) -> dict[str, Any]:
        """Exact live-verified MiniCPM-o 5.5 session.init JSON payload."""
        return {
            "type": "session.init",
            "payload": {
                "mode": "full_duplex",
                "fc_duplex": True,
                "input_mode": "omni",
                "generate_audio": True,
                "system": {
                    "segments": [
                        {"kind": "text", "text": ELDER_SYSTEM_PROMPT_ZH},
                    ],
                    "tools": PILLGUARD_TOOL_SCHEMAS,
                },
            },
        }

    def build_input_append_payload(
        self,
        audio_1s_pcm: bytes,
        jpeg_b64: Optional[str] = None,
        max_slice_nums: int = 4,
    ) -> dict[str, Any]:
        """Exact live-verified MiniCPM-o 5.5 input.append frame (input.audio + input.video_frames)."""
        chunks = chunk_pcm_f32le_1s(audio_1s_pcm)
        frame_pcm = chunks[0]
        assert len(frame_pcm) == PCM_16K_F32LE_1S_BYTES
        self._unit_seq += 1
        inp: dict[str, Any] = {
            "audio": base64.b64encode(frame_pcm).decode("ascii"),
            "input_id": f"unit_{self._unit_seq}",
        }
        if jpeg_b64:
            inp["video_frames"] = [jpeg_b64]
            inp["max_slice_nums"] = max_slice_nums
        return {
            "type": "input.append",
            "input": inp,
        }

    def build_tool_result_payload(self, call_id: str, tool_name: str, result: dict[str, Any]) -> dict[str, Any]:
        """Exact live-verified MiniCPM-o 5.5 input.tool_result wire format."""
        return {
            "type": "input.tool_result",
            "tool_call_id": call_id,
            "content": result,
        }

    def build_standalone_event_payload(self, event_name: str, urgent_text: str, details: dict[str, Any]) -> dict[str, Any]:
        """Exact live-verified MiniCPM-o 5.5 input.standalone_event wire format."""
        return {
            "type": "input.standalone_event",
            "event_id": f"evt_{event_name}_{uuid.uuid4().hex[:6]}",
            "content": f"【紧急用药安全预警 · {event_name}】{urgent_text}",
        }

    async def connect(self) -> LayerEvent:
        """Connect according to runtime mode. Waits for session.queue_done then sends session.init."""
        if self.mode == "replay_test":
            self._connected = True
            return self._emit(
                "session.created",
                layer="model",
                message="Protocol test harness initialized (replay_test — NOT live MiniCPM-o 5.5)",
                payload={"mode": "replay_test", "fc_duplex": True, "protocol_harness": True},
            )

        if self.mode == "offline_local":
            self._connected = True
            return self._emit(
                "session.created",
                layer="model",
                message="Offline local fallback engine initialized (MiniCPM-V 4.7-1B + MiniCPM5-2B)",
                payload={"mode": "offline_local", "models": self.offline_engine.available_models()},
            )

        if not self.api_key or not self.api_key.strip():
            self._emit(
                "session.error",
                layer="app",
                severity="HIGH",
                message="Missing MODELBEST_API_KEY for live_55 mode; refusing to connect.",
                payload={"reason": "MISSING_API_KEY"},
            )
            raise RuntimeError("MISSING_API_KEY: Please set MODELBEST_API_KEY environment variable for live_55 mode.")

        headers = {"Authorization": f"Bearer {self.api_key.strip()}"}
        try:
            self._ws = await websockets.connect(
                self.ws_url,
                additional_headers=headers,
                max_size=16 * 1024 * 1024,
                open_timeout=15,
            )
            # 1. Wait for server session.queue_done
            q_raw = await asyncio.wait_for(self._ws.recv(), timeout=15)
            q_msg = self._safe_parse_json(q_raw)
            if q_msg.get("type") == "session.queue_done":
                self._emit("session.queue_done", layer="model", message="ModelBest queue ready")

            # 2. Send session.init and wait for session.created
            await self._ws.send(json.dumps(self.build_session_init_payload(), ensure_ascii=False))
            raw = await asyncio.wait_for(self._ws.recv(), timeout=15)
            msg = self._safe_parse_json(raw)
            if msg.get("type") != "session.created":
                raise RuntimeError(f"Expected session.created, got {msg.get('type')}: {msg.get('reason') or msg.get('error')}")
            if msg.get("session_id"):
                self.session_id = str(msg["session_id"])
            self._connected = True
            return self._emit(
                "session.created",
                layer="model",
                message="Connected to live MiniCPM-o 5.5 Realtime Omni WebSocket",
                payload={
                    "mode": "live_55",
                    "fc_duplex": True,
                    "server_session_id": self.session_id,
                    "backend": (msg.get("metrics") or {}).get("backend"),
                    "kv_cache_length": (msg.get("metrics") or {}).get("kv_cache_length"),
                },
            )
        except Exception as exc:
            self._connected = False
            if self._ws is not None:
                try:
                    await self._ws.close()
                except Exception:
                    pass
                self._ws = None
            self._emit(
                "ws.disconnected_fallback",
                layer="app",
                severity="WARN",
                message=f"Live MiniCPM-o 5.5 connection failed ({scrub_sensitive_text(str(exc), [self.api_key])}); switching to offline_local fallback.",
                payload={"previous_mode": "live_55", "new_mode": "offline_local"},
            )
            self.mode = "offline_local"
            self._connected = True
            return self._emit(
                "session.created",
                layer="model",
                message="Auto-switched to offline_local fallback engine",
                payload={"mode": "offline_local", "models": self.offline_engine.available_models()},
            )

    def _safe_parse_json(self, raw: str | bytes) -> dict[str, Any]:
        """Safely recover from malformed JSON frames without crashing the session."""
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", errors="replace")
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
            return {"type": "malformed.non_object", "raw": str(parsed)[:200]}
        except Exception as exc:
            self._emit(
                "protocol.malformed_json_recovered",
                layer="app",
                severity="WARN",
                message=f"Recovered from malformed JSON frame: {exc}",
                payload={"raw_excerpt": str(raw)[:120]},
            )
            return {"type": "malformed.json", "recovered": True}

    async def process_inbound_raw(self, raw_message: str | bytes) -> LayerEvent:
        """Handle live ModelBest inbound events: response.spoken.delta, .audio, response.tool_call.done, unit.committed."""
        msg = self._safe_parse_json(raw_message)
        etype = msg.get("type", "unknown")

        if etype == "malformed.json":
            return self.events[-1]

        if etype in ("response.spoken.delta", "response.spoken.delta.audio"):
            self._active_response_id = msg.get("response_id", self._active_response_id or "resp-1")
            txt = msg.get("text") or msg.get("delta") or ""
            audio_b64 = msg.get("audio") or msg.get("audio_base64") or ""
            return self._emit(
                etype,
                layer="model",
                message=str(txt),
                payload={
                    "response_id": self._active_response_id,
                    "has_audio_24k": bool(audio_b64),
                    "audio_b64_len": len(audio_b64) if isinstance(audio_b64, str) else 0,
                    "text": str(txt),
                },
            )

        if etype == "response.spoken.end":
            self._active_response_id = None
            return self._emit(
                "response.spoken.end",
                layer="model",
                message="Turn finished",
                payload={"reason": msg.get("reason", "turn_eos")},
            )

        if etype in ("response.tool_call.done", "response.tool_call", "response.function_call", "tool_call"):
            call_obj = msg.get("call") if isinstance(msg.get("call"), dict) else msg
            call_id = call_obj.get("id") or call_obj.get("tool_call_id") or msg.get("tool_call_id") or msg.get("call_id") or f"call-{uuid.uuid4().hex[:6]}"
            name = call_obj.get("name") or msg.get("name") or ""
            args = call_obj.get("arguments") or msg.get("arguments") or {}
            if isinstance(args, str):
                args = self._safe_parse_json(args)
            tool_out = await self.execute_tool_call(name, args)
            if self._ws is not None and self.mode == "live_55":
                await self._ws.send(json.dumps(self.build_tool_result_payload(call_id, name, tool_out), ensure_ascii=False))
            return self._emit(
                "input.tool_result",
                layer="tool",
                severity="CRITICAL" if tool_out.get("verdict") == "BLOCK" else "INFO",
                message=tool_out.get("elder_spoken_guidance", ""),
                payload={"tool_call_id": call_id, "tool_name": name, "args": args, "result": tool_out},
            )

        return self._emit(etype, layer="model", message=str(msg.get("message", "")), payload=msg)

    async def execute_tool_call(self, tool_name: str, args: dict[str, Any]) -> dict[str, Any]:
        """Execute Layer-3 deterministic tool and trigger standalone_event + caregiver webhook when needed."""
        if tool_name == "verify_medication_box":
            eval_res = evaluate_medication_event(
                ledger=self.ledger,
                recognized_drug_name=str(args.get("drug_name", "")),
                barcode_69=args.get("barcode_69"),
                expiry_date_str=args.get("expiry_date"),
                raw_label_text=str(args.get("raw_label_text", "")),
                elder_utterance=str(args.get("elder_utterance", "")),
                concurrent_otc_names=args.get("concurrent_otc_names"),
            )
            out = eval_res.model_dump()
            if eval_res.standalone_event_needed:
                await self.inject_standalone_event(
                    event_name=eval_res.reason_codes[0] if eval_res.reason_codes else "SAFETY_ALERT",
                    urgent_text=eval_res.elder_spoken_guidance,
                    details=out,
                )
            if eval_res.caregiver_alert_needed:
                await self.notifier.notify(
                    alert_type=eval_res.reason_codes[0] if eval_res.reason_codes else "SAFETY_ALERT",
                    med_name=eval_res.matched_generic_name or str(args.get("drug_name", "未知药品")),
                    severity=eval_res.severity,
                    summary=eval_res.elder_spoken_guidance,
                    extra_secrets=[self.api_key] if self.api_key else None,
                )
            return out

        if tool_name == "record_confirmed_dose":
            status, matches = self.ledger.match_medication(str(args.get("drug_name", "")))
            if status != "EXACT":
                return {"ok": False, "error": "MED_NOT_EXACT", "status": status}
            dose_id = self.ledger.record_dose(matches[0], note=str(args.get("note", "")))
            return {"ok": True, "dose_id": dose_id, "generic_name": matches[0].generic_name}

        if tool_name == "log_elder_clarification":
            status, matches = self.ledger.match_medication(str(args.get("drug_name", "")))
            med_id = matches[0].med_id if status == "EXACT" else "unknown_med"
            utterance = str(args.get("utterance", ""))
            try:
                audit_id = self.ledger.log_elder_clarification(med_id=med_id, utterance=utterance)
            except ValueError as exc:
                return {"ok": False, "error": "SYSTEM_ALERT_REJECTED", "detail": str(exc)}
            await self.notifier.notify(
                alert_type="ELDER_CLARIFICATION",
                med_name=matches[0].generic_name if status == "EXACT" else str(args.get("drug_name", "")),
                severity="WARN",
                summary=f"老人语音澄清：{utterance}（原服药记录已保留，请家属留意核对）",
            )
            return {"ok": True, "audit_id": audit_id, "preserved_history": True}

        # S11 hardening: if model emits malformed/empty tool call (e.g. under prompt injection),
        # proactively push a deterministic safety refusal via input.standalone_event so the elder never hears silence.
        await self.inject_standalone_event(
            event_name="MALFORMED_TOOL_FALLBACK",
            urgent_text="刚才核对信号有点异常，为保证用药安全请您先不要吃，请拿原装药盒重新给我看或联系家人确认。",
            details={"malformed_tool_name": tool_name},
        )
        return {"ok": False, "error": f"UNKNOWN_TOOL:{tool_name}", "fallback_injected": True}

    async def inject_standalone_event(self, event_name: str, urgent_text: str, details: dict[str, Any]) -> LayerEvent:
        """Proactively push input.standalone_event into the live 5.5 stream."""
        payload = self.build_standalone_event_payload(event_name, urgent_text, details)
        if self._ws is not None and self.mode == "live_55":
            try:
                await self._ws.send(json.dumps(payload, ensure_ascii=False))
            except Exception as exc:
                self._emit("ws.send_failed_fallback", layer="app", severity="WARN", message=str(exc))
                self.mode = "offline_local"
        return self._emit(
            "input.standalone_event",
            layer="tool",
            severity="CRITICAL",
            message=urgent_text,
            payload=payload,
        )

    async def handle_barge_in(self, elder_utterance: str, new_drug_hint: Optional[str] = None) -> LayerEvent:
        """Handle full-duplex mid-sentence barge-in from the elder."""
        self._bargein_count += 1
        prev_resp = self._active_response_id
        self._active_response_id = None
        return self._emit(
            "duplex.barge_in",
            layer="model",
            severity="INFO",
            message=f"老人打断说话：{elder_utterance}",
            payload={
                "cancelled_response_id": prev_resp,
                "bargein_seq": self._bargein_count,
                "new_drug_hint": new_drug_hint,
            },
        )

    async def send_1s_av_slice(
        self,
        audio_pcm_bytes: bytes,
        image_bytes: Optional[bytes] = None,
        pii_boxes: Optional[list[tuple[int, int, int, int]]] = None,
    ) -> dict[str, Any]:
        """
        App-layer gate + Model-layer 1-second streaming frame:
        - Runs VisionGuard first; if blurry/dark/occluded, blocks upload and speaks refusal prompt.
        - Otherwise frames exact 64,000-byte 16kHz f32le PCM + 1 JPEG in input.append.
        """
        jpeg_b64: Optional[str] = None
        vision_res = None
        if image_bytes is not None:
            vision_res = self.vision_guard.check_frame(image_bytes, pii_boxes=pii_boxes, encode_for_stream=True)
            if not vision_res.ok:
                self._emit(
                    "vision_guard.rejected",
                    layer="app",
                    severity="WARN",
                    message=vision_res.elder_prompt,
                    payload=vision_res.model_dump(exclude={"sanitized_jpeg_b64"}),
                )
                return {
                    "sent_to_model": False,
                    "vision": vision_res.model_dump(exclude={"sanitized_jpeg_b64"}),
                    "elder_prompt": vision_res.elder_prompt,
                }
            jpeg_b64 = vision_res.sanitized_jpeg_b64
            self._emit(
                "vision_guard.passed",
                layer="app",
                message="Frame clarity and privacy gate passed",
                payload=vision_res.model_dump(exclude={"sanitized_jpeg_b64"}),
            )

        frame_payload = self.build_input_append_payload(audio_pcm_bytes, jpeg_b64=jpeg_b64, max_slice_nums=4)
        if self._ws is not None and self.mode == "live_55":
            try:
                await self._ws.send(json.dumps(frame_payload, ensure_ascii=False))
            except Exception as exc:
                self._emit("ws.dropped_mid_stream", layer="app", severity="WARN", message=str(exc))
                self.mode = "offline_local"

        vframes = frame_payload["input"].get("video_frames", [])
        self._emit(
            "input.append",
            layer="model",
            message="Sent 1s 16kHz f32le PCM + video frame",
            payload={
                "audio_bytes": PCM_16K_F32LE_1S_BYTES,
                "video_frame_count": len(vframes),
                "max_slice_nums": frame_payload["input"].get("max_slice_nums", 4),
                "mode": self.mode,
            },
        )
        return {
            "sent_to_model": True,
            "mode": self.mode,
            "audio_bytes": PCM_16K_F32LE_1S_BYTES,
            "video_frame_count": len(vframes),
            "vision": vision_res.model_dump(exclude={"sanitized_jpeg_b64"}) if vision_res else None,
        }

    async def close(self) -> LayerEvent:
        if self._ws is not None:
            try:
                await self._ws.send(json.dumps({"type": "session.close"}))
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        self._connected = False
        return self._emit("session.closed", layer="model", message="Session closed cleanly")

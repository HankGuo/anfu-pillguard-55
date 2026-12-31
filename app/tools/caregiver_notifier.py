"""Layer 3 (External Tool): Caregiver Webhook Notifier (WeCom / DingTalk / Feishu / Local Log)."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlparse

import httpx

from app.models import now_cst_iso
from app.vision_guard import scrub_sensitive_text

ChannelType = Literal["wecom", "dingtalk", "feishu", "custom", "dry_run"]


class CaregiverNotifier:
    """Delivers instant alerts to adult children with deduplication, retry, PII scrubbing, and dry-run log."""

    def __init__(
        self,
        webhook_url: Optional[str] = None,
        channel: ChannelType = "dry_run",
        dedup_window_s: float = 60.0,
        log_path: Optional[str | Path] = None,
        max_retries: int = 2,
    ) -> None:
        self.webhook_url = webhook_url
        self.channel: ChannelType = channel if webhook_url else "dry_run"
        self.dedup_window_s = dedup_window_s
        self.log_path = Path(log_path) if log_path else None
        self.max_retries = max_retries
        self._recent_hashes: dict[str, float] = {}
        self.sent_history: list[dict[str, Any]] = []

    @staticmethod
    def _validate_url(url: str) -> bool:
        try:
            u = urlparse(url)
            return u.scheme in ("https", "http") and bool(u.netloc)
        except Exception:
            return False

    def _build_payload(self, title: str, content: str) -> dict[str, Any]:
        safe_title = scrub_sensitive_text(title)
        safe_content = scrub_sensitive_text(content)
        if self.channel == "wecom":
            return {"msgtype": "markdown", "markdown": {"content": f"### {safe_title}\n{safe_content}"}}
        if self.channel == "dingtalk":
            return {"msgtype": "markdown", "markdown": {"title": safe_title, "text": f"### {safe_title}\n{safe_content}"}}
        if self.channel == "feishu":
            return {"msg_type": "text", "content": {"text": f"【{safe_title}】\n{safe_content}"}}
        return {"title": safe_title, "content": safe_content, "timestamp": now_cst_iso()}

    def _dedup_key(self, alert_type: str, med_name: str, severity: str) -> str:
        raw = f"{alert_type}|{med_name}|{severity}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    async def notify(
        self,
        alert_type: str,
        med_name: str,
        severity: str,
        summary: str,
        extra_secrets: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        now_m = time.monotonic()
        dkey = self._dedup_key(alert_type, med_name, severity)
        prev = self._recent_hashes.get(dkey)
        if prev is not None and (now_m - prev) < self.dedup_window_s:
            return {"sent": False, "deduplicated": True, "channel": self.channel}

        self._recent_hashes[dkey] = now_m
        clean_summary = scrub_sensitive_text(summary, extra_secrets=extra_secrets)
        title = f"安服 · {severity} 提醒（{alert_type}）"
        body = f"药品：{med_name}\n时间：{now_cst_iso()}\n详情：{clean_summary}"
        payload = self._build_payload(title, body)

        record = {
            "timestamp": now_cst_iso(),
            "channel": self.channel,
            "alert_type": alert_type,
            "med_name": med_name,
            "severity": severity,
            "payload": payload,
            "delivered": False,
        }

        if self.channel == "dry_run" or not self.webhook_url:
            record["delivered"] = True
            record["mode"] = "dry_run_local_log"
            self.sent_history.append(record)
            if self.log_path:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
            return {"sent": True, "deduplicated": False, "channel": "dry_run", "record": record}

        if not self._validate_url(self.webhook_url):
            record["error"] = "INVALID_WEBHOOK_URL"
            self.sent_history.append(record)
            return {"sent": False, "error": "INVALID_WEBHOOK_URL"}

        last_err = ""
        async with httpx.AsyncClient(timeout=8.0) as client:
            for attempt in range(self.max_retries + 1):
                try:
                    resp = await client.post(self.webhook_url, json=payload)
                    if 200 <= resp.status_code < 300:
                        record["delivered"] = True
                        record["status_code"] = resp.status_code
                        self.sent_history.append(record)
                        return {"sent": True, "deduplicated": False, "channel": self.channel, "status_code": resp.status_code}
                    last_err = f"HTTP_{resp.status_code}"
                except Exception as exc:
                    last_err = str(exc)
        record["error"] = last_err
        self.sent_history.append(record)
        return {"sent": False, "deduplicated": False, "channel": self.channel, "error": last_err}

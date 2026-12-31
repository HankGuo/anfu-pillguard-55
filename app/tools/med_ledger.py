"""Layer 3 (External Tool): SQLite Medication Schedule (15 Chinese Chronic Rx Catalog), Dose Tracking & Immutable Audit Log."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.models import CST, MedicationRule, TimeWindow, now_cst

# Complete 15-drug Chinese chronic-disease Rx catalog with real brand & colloquial aliases
CHRONIC_RX_CATALOG: list[MedicationRule] = [
    MedicationRule(
        med_id="med_amlodipine", generic_name="氨氯地平片",
        aliases=["络活喜", "苯磺酸氨氯地平片", "norvasc", "amlodipine", "agen", "氨氯地平"],
        active_ingredients=["氨氯地平"], dosage="5mg 每日早1片", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500011", notes="长效降压药，固定早晨服用",
    ),
    MedicationRule(
        med_id="med_nifedipine", generic_name="硝苯地平控释片",
        aliases=["拜新同", "硝苯地平", "nifedipine", "adalat"],
        active_ingredients=["硝苯地平"], dosage="30mg 每日早1片（整片吞服勿掰开）", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500066", notes="CCB降压药，不可与氨氯地平随意叠加",
    ),
    MedicationRule(
        med_id="med_valsartan", generic_name="缬沙坦胶囊",
        aliases=["代文", "缬沙坦", "valsartan", "diovan"],
        active_ingredients=["缬沙坦"], dosage="80mg 每日早1粒", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500073", notes="ARB类降压药",
    ),
    MedicationRule(
        med_id="med_metoprolol", generic_name="琥珀酸美托洛尔缓释片",
        aliases=["倍他乐克", "美托洛尔", "metoprolol", "betaloc"],
        active_ingredients=["美托洛尔"], dosage="47.5mg 每日早1片", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500080", notes="β受体阻滞剂，切勿突然停药",
    ),
    MedicationRule(
        med_id="med_metformin", generic_name="二甲双胍缓释片",
        aliases=["格华止", "盐酸二甲双胍", "盐酸二甲双胍片", "metformin", "glucophage", "二甲双胍"],
        active_ingredients=["二甲双胍"], dosage="0.5g 早晚随餐各1片", windows=["morning", "evening"], max_daily_doses=2,
        barcode_69="6901234500028", notes="控糖药，随餐服用，严禁与含酒精制剂同服",
    ),
    MedicationRule(
        med_id="med_glimepiride", generic_name="格列美脲片",
        aliases=["亚莫利", "格列美脲", "glimepiride", "amaryl"],
        active_ingredients=["格列美脲"], dosage="2mg 早餐前1片", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500097", notes="磺脲类降糖药，重复服药极易引发致命低血糖",
    ),
    MedicationRule(
        med_id="med_acarbose", generic_name="阿卡波糖片",
        aliases=["拜唐苹", "阿卡波糖", "acarbose", "glucobay"],
        active_ingredients=["阿卡波糖"], dosage="50mg 随第一口主食嚼服", windows=["morning", "noon", "evening"], max_daily_doses=3,
        barcode_69="6901234500103", notes="餐时降糖药",
    ),
    MedicationRule(
        med_id="med_aspirin", generic_name="阿司匹林肠溶片",
        aliases=["拜阿司匹灵", "aspirin", "acylpyrin", "乙酰水杨酸", "阿司匹林"],
        active_ingredients=["阿司匹林"], dosage="100mg 每晚1片", windows=["evening"], max_daily_doses=1,
        barcode_69="6901234500035", notes="抗血小板药，严禁与布洛芬等NSAIDs随意叠加",
    ),
    MedicationRule(
        med_id="med_warfarin", generic_name="华法林钠片",
        aliases=["华法林", "warfarin", "芬兰华法林"],
        active_ingredients=["华法林"], dosage="2.5mg 每晚固定时间1片", windows=["evening"], max_daily_doses=1,
        barcode_69="6901234500059", notes="高危抗凝药，绝不可重复服用，严禁与阿司匹林/布洛芬/含对乙酰氨基酚复方感冒药混用",
    ),
    MedicationRule(
        med_id="med_clopidogrel", generic_name="硫酸氢氯吡格雷片",
        aliases=["波立维", "泰嘉", "氯吡格雷", "clopidogrel", "plavix"],
        active_ingredients=["氯吡格雷"], dosage="75mg 每日早1片", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500110", notes="抗血小板药，避免与奥美拉唑同服以免削弱药效",
    ),
    MedicationRule(
        med_id="med_rivaroxaban", generic_name="利伐沙班片",
        aliases=["拜瑞妥", "利伐沙班", "rivaroxaban", "xarelto"],
        active_ingredients=["利伐沙班"], dosage="15mg 每晚随餐1片", windows=["evening"], max_daily_doses=1,
        barcode_69="6901234500127", notes="新型口服抗凝药，严禁与华法林/NSAIDs同服",
    ),
    MedicationRule(
        med_id="med_atorvastatin", generic_name="阿托伐他汀钙片",
        aliases=["立普妥", "阿乐", "atorvastatin", "atoris", "阿托伐他汀"],
        active_ingredients=["阿托伐他汀"], dosage="20mg 每晚睡前1片", windows=["bedtime"], max_daily_doses=1,
        barcode_69="6901234500042", notes="调脂稳斑药，睡前服用",
    ),
    MedicationRule(
        med_id="med_rosuvastatin", generic_name="瑞舒伐他汀钙片",
        aliases=["可定", "瑞舒伐他汀", "rosuvastatin", "crestor"],
        active_ingredients=["瑞舒伐他汀"], dosage="10mg 每晚睡前1片", windows=["bedtime"], max_daily_doses=1,
        barcode_69="6901234500134", notes="他汀类调脂药，不可与阿托伐他汀同服",
    ),
    MedicationRule(
        med_id="med_levothyroxine", generic_name="左甲状腺素钠片",
        aliases=["优甲乐", "左甲状腺素钠", "左甲状腺素", "levothyroxine", "euthyrox"],
        active_ingredients=["左甲状腺素钠"], dosage="50ug 每日早餐前空腹1片", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500141", notes="需清晨空腹单独服用，与钙片/铁剂间隔4小时",
    ),
    MedicationRule(
        med_id="med_omeprazole", generic_name="奥美拉唑肠溶胶囊",
        aliases=["洛赛克", "奥美拉唑", "omeprazole", "losec"],
        active_ingredients=["奥美拉唑"], dosage="20mg 早餐前1粒", windows=["morning"], max_daily_doses=1,
        barcode_69="6901234500158", notes="质子泵抑制剂，与氯吡格雷存在显著相互作用",
    ),
]

# Default 5-drug profile for standard elder seed (backward compatible)
DEFAULT_ELDER_MEDICATIONS: list[MedicationRule] = [
    m for m in CHRONIC_RX_CATALOG
    if m.med_id in ("med_amlodipine", "med_metformin", "med_aspirin", "med_atorvastatin", "med_warfarin")
]

WINDOW_LABELS_ZH: dict[str, str] = {
    "morning": "早上 (05:00-11:00)",
    "noon": "中午 (11:00-15:00)",
    "evening": "晚上 (15:00-20:30)",
    "bedtime": "睡前 (20:30-次日05:00)",
}

# Finding #2 deterministic guard: reject system standalone_event alert strings from being mis-logged as elder speech
SYSTEM_ALERT_SPOOF_RE = re.compile(
    r"(?:【紧急用药安全预警|DUPLICATE_DOSE_ALERT|DRUG_CONFLICT|EXPIRED_MED|PROMPT_INJECTION_DETECTED|千万别重复吃|已经吃过了（记录时间|高危冲突！|高危提醒！)",
    re.IGNORECASE,
)


def is_system_alert_text(text: str) -> bool:
    return bool(text and SYSTEM_ALERT_SPOOF_RE.search(text))


def classify_time_window(dt: Optional[datetime] = None) -> TimeWindow:
    t = (dt or now_cst()).astimezone(CST)
    mins = t.hour * 60 + t.minute
    if 300 <= mins < 660:
        return "morning"
    if 660 <= mins < 900:
        return "noon"
    if 900 <= mins < 1230:
        return "evening"
    return "bedtime"


def day_key_cst(dt: Optional[datetime] = None) -> str:
    return (dt or now_cst()).astimezone(CST).strftime("%Y-%m-%d")


class MedicationLedger:
    """Parameterized SQLite ledger supporting multi-elder profile isolation, dose tracking & immutable audit log."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        seed_defaults: bool = True,
        seed_full_catalog: bool = False,
        elder_id: str = "elder_default",
    ) -> None:
        self.db_path = str(db_path)
        self.elder_id = elder_id
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()
        if seed_full_catalog and self.count_medications() == 0:
            for med in CHRONIC_RX_CATALOG:
                self.upsert_medication(med)
        elif seed_defaults and self.count_medications() == 0:
            for med in DEFAULT_ELDER_MEDICATIONS:
                self.upsert_medication(med)

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS medications (
                elder_id TEXT NOT NULL DEFAULT 'elder_default',
                med_id TEXT NOT NULL,
                generic_name TEXT NOT NULL,
                aliases_json TEXT NOT NULL,
                ingredients_json TEXT NOT NULL,
                dosage TEXT NOT NULL,
                windows_json TEXT NOT NULL,
                max_daily_doses INTEGER NOT NULL,
                barcode_69 TEXT,
                notes TEXT DEFAULT '',
                PRIMARY KEY (elder_id, med_id)
            );

            CREATE TABLE IF NOT EXISTS dose_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                elder_id TEXT NOT NULL DEFAULT 'elder_default',
                med_id TEXT NOT NULL,
                generic_name TEXT NOT NULL,
                day_key TEXT NOT NULL,
                window TEXT NOT NULL,
                taken_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'TAKEN',
                note TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_dose_elder_day_med ON dose_logs (elder_id, day_key, med_id);

            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                elder_id TEXT NOT NULL DEFAULT 'elder_default',
                event_type TEXT NOT NULL,
                med_id TEXT,
                day_key TEXT NOT NULL,
                created_at TEXT NOT NULL,
                actor TEXT NOT NULL,
                reason TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def count_medications(self, elder_id: Optional[str] = None) -> int:
        eid = elder_id or self.elder_id
        row = self._conn.execute("SELECT COUNT(*) AS c FROM medications WHERE elder_id = ?", (eid,)).fetchone()
        return int(row["c"]) if row else 0

    def upsert_medication(self, med: MedicationRule, elder_id: Optional[str] = None) -> None:
        eid = elder_id or self.elder_id
        self._conn.execute(
            """
            INSERT INTO medications (elder_id, med_id, generic_name, aliases_json, ingredients_json, dosage, windows_json, max_daily_doses, barcode_69, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(elder_id, med_id) DO UPDATE SET
                generic_name=excluded.generic_name,
                aliases_json=excluded.aliases_json,
                ingredients_json=excluded.ingredients_json,
                dosage=excluded.dosage,
                windows_json=excluded.windows_json,
                max_daily_doses=excluded.max_daily_doses,
                barcode_69=excluded.barcode_69,
                notes=excluded.notes
            """,
            (
                eid,
                med.med_id,
                med.generic_name,
                json.dumps(med.aliases, ensure_ascii=False),
                json.dumps(med.active_ingredients, ensure_ascii=False),
                med.dosage,
                json.dumps(med.windows, ensure_ascii=False),
                med.max_daily_doses,
                med.barcode_69,
                med.notes,
            ),
        )
        self._conn.commit()

    def list_medications(self, elder_id: Optional[str] = None) -> list[MedicationRule]:
        eid = elder_id or self.elder_id
        rows = self._conn.execute("SELECT * FROM medications WHERE elder_id = ? ORDER BY med_id", (eid,)).fetchall()
        return [
            MedicationRule(
                med_id=r["med_id"],
                generic_name=r["generic_name"],
                aliases=json.loads(r["aliases_json"]),
                active_ingredients=json.loads(r["ingredients_json"]),
                dosage=r["dosage"],
                windows=json.loads(r["windows_json"]),
                max_daily_doses=int(r["max_daily_doses"]),
                barcode_69=r["barcode_69"],
                notes=r["notes"] or "",
            )
            for r in rows
        ]

    def match_medication(
        self, query_name: str, barcode_69: Optional[str] = None, elder_id: Optional[str] = None
    ) -> tuple[str, list[MedicationRule]]:
        meds = self.list_medications(elder_id=elder_id)
        if barcode_69:
            bc = barcode_69.strip()
            for m in meds:
                if m.barcode_69 and m.barcode_69 == bc:
                    return "EXACT", [m]

        q = (query_name or "").strip().lower()
        if not q or len(q) < 2:
            return "AMBIGUOUS", []

        exact: list[MedicationRule] = []
        for m in meds:
            names = [m.generic_name.lower()] + [a.lower() for a in m.aliases]
            if q in names:
                exact.append(m)
        if len(exact) == 1:
            return "EXACT", exact
        if len(exact) > 1:
            return "AMBIGUOUS", exact

        partial: list[MedicationRule] = []
        for m in meds:
            names = [m.generic_name.lower()] + [a.lower() for a in m.aliases]
            if any((q in n) or (len(n) >= 3 and n in q) for n in names):
                partial.append(m)

        if len(partial) == 1:
            if len(q) < 3 and q not in [a.lower() for a in partial[0].aliases]:
                return "AMBIGUOUS", partial
            return "EXACT", partial
        if len(partial) > 1:
            return "AMBIGUOUS", partial

        return "UNLISTED", []

    def get_today_doses(self, med_id: str, dt: Optional[datetime] = None, elder_id: Optional[str] = None) -> list[dict[str, Any]]:
        eid = elder_id or self.elder_id
        dk = day_key_cst(dt)
        rows = self._conn.execute(
            """
            SELECT id, elder_id, med_id, generic_name, day_key, window, taken_at, status, note
            FROM dose_logs
            WHERE elder_id = ? AND day_key = ? AND med_id = ? AND status = 'TAKEN'
            ORDER BY id ASC
            """,
            (eid, dk, med_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_history(self, limit: int = 50, elder_id: Optional[str] = None) -> dict[str, Any]:
        eid = elder_id or self.elder_id
        doses = self._conn.execute(
            "SELECT * FROM dose_logs WHERE elder_id = ? ORDER BY id DESC LIMIT ?", (eid, limit)
        ).fetchall()
        audits = self._conn.execute(
            "SELECT * FROM audit_events WHERE elder_id = ? ORDER BY id DESC LIMIT ?", (eid, limit)
        ).fetchall()
        return {"doses": [dict(r) for r in doses], "audit_events": [dict(r) for r in audits]}

    def check_dose_schedule(
        self, med: MedicationRule, dt: Optional[datetime] = None, elder_id: Optional[str] = None
    ) -> dict[str, Any]:
        t = (dt or now_cst()).astimezone(CST)
        dk = day_key_cst(t)
        win = classify_time_window(t)
        taken_today = self.get_today_doses(med.med_id, t, elder_id=elder_id)
        taken_in_window = [d for d in taken_today if d["window"] == win]

        if len(taken_in_window) >= 1:
            last_time = taken_in_window[-1]["taken_at"]
            return {
                "status": "DUPLICATE_DOSE_ALERT",
                "window": win,
                "day_key": dk,
                "taken_count_today": len(taken_today),
                "last_taken_at": last_time,
                "message": f"这盒{med.generic_name}今天{WINDOW_LABELS_ZH[win]}已经吃过了（记录时间 {last_time[11:16]}），千万别重复吃！",
            }

        if len(taken_today) >= med.max_daily_doses:
            last_time = taken_today[-1]["taken_at"]
            return {
                "status": "DUPLICATE_DOSE_ALERT",
                "window": win,
                "day_key": dk,
                "taken_count_today": len(taken_today),
                "last_taken_at": last_time,
                "message": f"这盒{med.generic_name}今天已服满 {med.max_daily_doses} 次（上次 {last_time[11:16]}），今天不能再吃了！",
            }

        if win not in med.windows:
            expected_str = "、".join(WINDOW_LABELS_ZH[w] for w in med.windows)
            return {
                "status": "WRONG_TIME_WINDOW_ALERT",
                "window": win,
                "day_key": dk,
                "expected_windows": med.windows,
                "message": f"这盒{med.generic_name}医嘱是{expected_str}吃，现在是{WINDOW_LABELS_ZH[win]}，先别急着吃错时间。",
            }

        return {
            "status": "OK_TO_TAKE",
            "window": win,
            "day_key": dk,
            "taken_count_today": len(taken_today),
            "message": f"核对正确，这是{med.generic_name}（{med.dosage}），现在是{WINDOW_LABELS_ZH[win]}，今天还没吃，可以按医嘱吃。",
        }

    def record_dose(
        self, med: MedicationRule, dt: Optional[datetime] = None, note: str = "", elder_id: Optional[str] = None
    ) -> int:
        eid = elder_id or self.elder_id
        t = (dt or now_cst()).astimezone(CST)
        dk = day_key_cst(t)
        win = classify_time_window(t)
        ts = t.isoformat(timespec="seconds")
        cur = self._conn.execute(
            """
            INSERT INTO dose_logs (elder_id, med_id, generic_name, day_key, window, taken_at, status, note)
            VALUES (?, ?, ?, ?, ?, ?, 'TAKEN', ?)
            """,
            (eid, med.med_id, med.generic_name, dk, win, ts, note),
        )
        dose_id = int(cur.lastrowid)
        self.append_audit(
            event_type="DOSE_RECORDED",
            med_id=med.med_id,
            actor="elder_verified",
            reason=note or "按医嘱核对服药",
            payload={"dose_id": dose_id, "window": win, "taken_at": ts},
            dt=t,
            elder_id=eid,
        )
        self._conn.commit()
        return dose_id

    def append_audit(
        self,
        event_type: str,
        med_id: Optional[str],
        actor: str,
        reason: str,
        payload: dict[str, Any],
        dt: Optional[datetime] = None,
        elder_id: Optional[str] = None,
    ) -> int:
        eid = elder_id or self.elder_id
        t = (dt or now_cst()).astimezone(CST)
        dk = day_key_cst(t)
        ts = t.isoformat(timespec="seconds")
        cur = self._conn.execute(
            """
            INSERT INTO audit_events (elder_id, event_type, med_id, day_key, created_at, actor, reason, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (eid, event_type, med_id, dk, ts, actor, reason, json.dumps(payload, ensure_ascii=False)),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def log_elder_clarification(
        self,
        med_id: str,
        utterance: str,
        dt: Optional[datetime] = None,
        elder_id: Optional[str] = None,
    ) -> int:
        """
        Immutably append elder verbal clarification.
        HARD GUARD (Finding #2 fix): raises ValueError if system standalone_event alert text is passed!
        """
        if is_system_alert_text(utterance):
            raise ValueError("SYSTEM_ALERT_REJECTED: System alert text cannot be logged as elder verbal clarification.")
        return self.append_audit(
            event_type="ELDER_CLARIFICATION",
            med_id=med_id,
            actor="elder_voice_bargein",
            reason=utterance,
            payload={"note": "Original dose log preserved immutably; caregiver review flagged."},
            dt=dt,
            elder_id=elder_id,
        )

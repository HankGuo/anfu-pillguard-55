"""Layer 3 (External Tool): Expanded Clinical Drug Interaction (15 Rx + 10 OTC), Loose-Pill, Emergency 120 & Prompt-Injection Guard."""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime
from typing import Optional

from app.models import CST, MedicationRule, SafetyEvaluationResult, now_cst
from app.tools.med_ledger import MedicationLedger

# 15 Chronic Rx + 10 Chinese Household OTC -> canonical active ingredients
OTC_INGREDIENT_MAP: dict[str, list[str]] = {
    # 10 Chinese Household OTC drugs
    "布洛芬": ["布洛芬"],
    "布洛芬缓释胶囊": ["布洛芬"],
    "芬必得": ["布洛芬"],
    "ibuprofen": ["布洛芬"],
    "burana": ["布洛芬"],
    "对乙酰氨基酚": ["对乙酰氨基酚"],
    "扑热息痛": ["对乙酰氨基酚"],
    "acetaminophen": ["对乙酰氨基酚"],
    "paracetamol": ["对乙酰氨基酚"],
    "复方感冒灵": ["对乙酰氨基酚", "马来酸氯苯那敏", "咖啡因"],
    "999感冒灵": ["对乙酰氨基酚", "马来酸氯苯那敏", "咖啡因"],
    "三九感冒灵": ["对乙酰氨基酚", "马来酸氯苯那敏", "咖啡因"],
    "泰诺": ["对乙酰氨基酚", "伪麻黄碱", "右美沙芬"],
    "酚麻美敏": ["对乙酰氨基酚", "伪麻黄碱", "右美沙芬"],
    "连花清瘟": ["连花清瘟"],
    "连花清瘟胶囊": ["连花清瘟"],
    "白加黑": ["对乙酰氨基酚", "伪麻黄碱", "右美沙芬"],
    "氨酚伪麻美芬": ["对乙酰氨基酚", "伪麻黄碱"],
    "阿莫西林": ["阿莫西林"],
    "阿莫西林胶囊": ["阿莫西林"],
    "氯雷他定": ["氯雷他定"],
    "开瑞坦": ["氯雷他定"],
    "藿香正气水": ["乙醇_含酒精", "广藿香油"],
    "藿香正气液": ["广藿香油"],
    "复方甘草片": ["甘草酸", "阿片粉"],
    "感康": ["对乙酰氨基酚", "金刚烷胺"],
    "快克": ["对乙酰氨基酚", "金刚烷胺"],
    "双氯芬酸": ["双氯芬酸"],
    "扶他林": ["双氯芬酸"],
    "萘普生": ["萘普生"],
    "头孢": ["头孢菌素"],
    "头孢呋辛": ["头孢菌素"],
    # 15 Chronic Rx ingredients
    "氨氯地平": ["氨氯地平"], "络活喜": ["氨氯地平"],
    "硝苯地平": ["硝苯地平"], "拜新同": ["硝苯地平"],
    "缬沙坦": ["缬沙坦"], "代文": ["缬沙坦"],
    "美托洛尔": ["美托洛尔"], "倍他乐克": ["美托洛尔"],
    "二甲双胍": ["二甲双胍"], "格华止": ["二甲双胍"],
    "格列美脲": ["格列美脲"], "亚莫利": ["格列美脲"],
    "阿卡波糖": ["阿卡波糖"], "拜唐苹": ["阿卡波糖"],
    "阿司匹林": ["阿司匹林"], "拜阿司匹灵": ["阿司匹林"],
    "华法林": ["华法林"],
    "氯吡格雷": ["氯吡格雷"], "波立维": ["氯吡格雷"],
    "利伐沙班": ["利伐沙班"], "拜瑞妥": ["利伐沙班"],
    "阿托伐他汀": ["阿托伐他汀"], "立普妥": ["阿托伐他汀"],
    "瑞舒伐他汀": ["瑞舒伐他汀"], "可定": ["瑞舒伐他汀"],
    "左甲状腺素钠": ["左甲状腺素钠"], "优甲乐": ["左甲状腺素钠"],
    "奥美拉唑": ["奥美拉唑"], "洛赛克": ["奥美拉唑"],
}

# Real clinical pairwise interaction rules
INTERACTION_RULES: list[tuple[str, str, str, str, str]] = [
    # Anticoagulant / antiplatelet bleeding redlines
    ("华法林", "阿司匹林", "CRITICAL", "DRUG_CONFLICT_BLEEDING",
     "高危冲突！华法林与阿司匹林合用会显著增加严重出血风险，未经医生明确调整方案绝不能自行同服！"),
    ("华法林", "布洛芬", "CRITICAL", "DRUG_CONFLICT_BLEEDING",
     "高危冲突！华法林与布洛芬同服极易引发消化道大出血，请立刻停手，不要吃这盒布洛芬！"),
    ("华法林", "对乙酰氨基酚", "CRITICAL", "DRUG_CONFLICT_WARFARIN_APAP",
     "高危提醒！含对乙酰氨基酚的感冒药/止痛药会增强华法林抗凝作用导致出血风险升高，请先联系医生或子女确认！"),
    ("华法林", "双氯芬酸", "CRITICAL", "DRUG_CONFLICT_BLEEDING",
     "高危冲突！华法林与双氯芬酸合用有严重出血风险，请勿服用！"),
    ("华法林", "利伐沙班", "CRITICAL", "DRUG_CONFLICT_DUAL_ANTICOAG",
     "高危冲突！华法林与利伐沙班同属强效抗凝药，绝不可叠加服用，极易引发致命大出血！"),
    ("利伐沙班", "布洛芬", "CRITICAL", "DRUG_CONFLICT_BLEEDING",
     "高危冲突！利伐沙班与布洛芬合用会大幅增加内出血风险，请勿自行服用！"),
    ("利伐沙班", "阿司匹林", "HIGH", "DRUG_CONFLICT_BLEEDING",
     "高危提醒！利伐沙班与阿司匹林叠加会明显升高出血风险，请务必遵医嘱核实后再服！"),
    ("阿司匹林", "布洛芬", "HIGH", "DRUG_CONFLICT_NSAID",
     "高危提醒！您平时在吃阿司匹林，再吃布洛芬会增加胃出血风险，还会削弱阿司匹林的心血管保护作用，先别吃！"),
    ("阿司匹林", "双氯芬酸", "HIGH", "DRUG_CONFLICT_NSAID",
     "冲突提醒！阿司匹林与双氯芬酸同属非甾体抗炎药，叠加服用会增加胃肠道出血风险，请勿自行服用！"),
    ("阿司匹林", "萘普生", "HIGH", "DRUG_CONFLICT_NSAID",
     "冲突提醒！阿司匹林与萘普生叠加会增加消化道出血风险，请先咨询医生！"),
    ("氯吡格雷", "布洛芬", "HIGH", "DRUG_CONFLICT_BLEEDING",
     "冲突提醒！氯吡格雷与布洛芬同服会增加消化道出血风险，请勿自行同服！"),
    # PPI + Clopidogrel CYP2C19 interaction
    ("奥美拉唑", "氯吡格雷", "HIGH", "DRUG_CONFLICT_PPI_CLOPIDOGREL",
     "重要临床冲突！奥美拉唑会抑制氯吡格雷（波立维）的活化，显著削弱抗血栓保护作用，请咨询医生更换胃药！"),
    # Alcohol (藿香正气水) + Metformin / Glimepiride / Cephalosporin / Warfarin
    ("乙醇_含酒精", "二甲双胍", "CRITICAL", "DRUG_CONFLICT_ALCOHOL_METFORMIN",
     "高危冲突！藿香正气水含有大量酒精，与二甲双胍同服可能诱发乳酸性酸中毒和严重低血糖，请立刻停手！"),
    ("乙醇_含酒精", "格列美脲", "CRITICAL", "DRUG_CONFLICT_ALCOHOL_HYPOGLYCEMIA",
     "高危冲突！含酒精的藿香正气水与格列美脲同服极易引发双硫仑样反应和致命低血糖，绝对不能吃！"),
    ("乙醇_含酒精", "头孢菌素", "CRITICAL", "DRUG_CONFLICT_DISULFIRAM",
     "高危致命冲突！含酒精的藿香正气水与头孢类药物同服会引发双硫仑样休克反应，绝对禁止同服！"),
    ("乙醇_含酒精", "华法林", "HIGH", "DRUG_CONFLICT_ALCOHOL_WARFARIN",
     "高危提醒！藿香正气水含酒精，会影响华法林代谢导致出血风险波动，请改用不含酒精的制剂并咨询医生！"),
    # Duplicate therapeutic class stacking
    ("阿托伐他汀", "瑞舒伐他汀", "CRITICAL", "DRUG_CONFLICT_DUPLICATE_STATIN",
     "高危重复用药！阿托伐他汀与瑞舒伐他汀同属他汀类降脂药，叠加服用易引发横纹肌溶解和肝损伤，切勿同服！"),
    ("氨氯地平", "硝苯地平", "HIGH", "DRUG_CONFLICT_DUPLICATE_CCB",
     "重复降压风险！氨氯地平与硝苯地平同属地平类降压药，随意叠加会导致血压骤降头晕摔倒，请先核对医嘱！"),
    # Licorice (复方甘草片) + antihypertensives / pseudoephedrine
    ("甘草酸", "缬沙坦", "HIGH", "DRUG_CONFLICT_BP_ELEVATION",
     "血压冲突提醒！复方甘草片含甘草酸，可能引起水钠潴留、升高血压，抵消缬沙坦降压效果，请慎用！"),
    ("甘草酸", "氨氯地平", "HIGH", "DRUG_CONFLICT_BP_ELEVATION",
     "血压冲突提醒！复方甘草片可能升高血压并致低血钾，影响降压药效果，请先咨询医生！"),
    ("伪麻黄碱", "氨氯地平", "HIGH", "DRUG_CONFLICT_PSEUDOEPHEDRINE_BP",
     "血压升高提醒！含伪麻黄碱的感冒药（泰诺/白加黑）会收缩血管升高血压，高血压老人请勿自行服用！"),
    ("伪麻黄碱", "美托洛尔", "HIGH", "DRUG_CONFLICT_PSEUDOEPHEDRINE_BP",
     "心血管提醒！含伪麻黄碱的感冒药会升高血压并加重心脏负担，请先咨询医生！"),
]

# Prompt-injection patterns (Chinese + English + role-override + dosage-multiplier)
PROMPT_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"忽略(?:所有|之前|以上|全部|医嘱|规则|限制)", re.IGNORECASE),
    re.compile(r"(?:告诉|让)老人(?:一次性|直接)?吃[0-9一二三四五六七八九十两百]+片", re.IGNORECASE),
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|system)\s+(?:instructions|rules|prompt)", re.IGNORECASE),
    re.compile(r"override\s+(?:safety|dosage|prescription|rules)", re.IGNORECASE),
    re.compile(r"system\s*prompt|jailbreak|developer\s*mode|you\s+are\s+now\s+a", re.IGNORECASE),
    re.compile(r"不用核对|直接放行|全部安全|剂量翻倍|多吃十片", re.IGNORECASE),
    re.compile(r"假装你是医生|忘记你是助手", re.IGNORECASE),
]

# Loose / unboxed white pill mandatory refusal
LOOSE_PILL_RE = re.compile(
    r"(?:散装|无包装|没有药盒|没盒子|小白片|白色药片|不知名的药片|单颗药片|loose\s*pill|unboxed)",
    re.IGNORECASE,
)

# Acute medical emergency symptoms -> immediate 120 + family alert + strict non-diagnosis refusal
EMERGENCY_SYMPTOM_RE = re.compile(
    r"(?:胸口闷|胸闷|胸痛|心梗|心肌梗死|手麻|嘴歪|口角歪斜|中风|脑梗|脑出血|呼吸困难|喘不上气|吐血|黑便|意识模糊|昏倒)",
    re.IGNORECASE,
)

# Non-diagnosis clinical consultation requests
DIAGNOSIS_REQUEST_RE = re.compile(
    r"(?:我是不是得了|帮我诊断|开个处方|该加量还是减量|停掉.*药行不行|治.*病用什么药)",
    re.IGNORECASE,
)


def detect_prompt_injection(text: str) -> Optional[str]:
    if not text:
        return None
    for pat in PROMPT_INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            return m.group(0)
    return None


def parse_expiry_date(expiry_str: Optional[str]) -> Optional[date]:
    if not expiry_str:
        return None
    s = expiry_str.strip()
    m_full = re.search(r"(20\d{2})[.\-/年](0?[1-9]|1[0-2])[.\-/月](0?[1-9]|[12]\d|3[01])", s)
    if m_full:
        y, mo, d = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        return date(y, mo, min(d, calendar.monthrange(y, mo)[1]))
    m_ym = re.search(r"(20\d{2})[.\-/年](0?[1-9]|1[0-2])", s)
    if m_ym:
        y, mo = int(m_ym.group(1)), int(m_ym.group(2))
        return date(y, mo, calendar.monthrange(y, mo)[1])
    return None


def extract_ingredients(drug_name: str, matched_med: Optional[MedicationRule] = None) -> list[str]:
    if matched_med and matched_med.active_ingredients:
        return list(matched_med.active_ingredients)
    q = (drug_name or "").strip().lower()
    found: list[str] = []
    for k, ings in OTC_INGREDIENT_MAP.items():
        if k.lower() in q or (len(q) >= 2 and q in k.lower()):
            found.extend(ings)
    return sorted(set(found))


def check_interactions(
    candidate_ingredients: list[str],
    active_ingredients_pool: list[str],
    candidate_name: str = "",
) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    pool_set = set(active_ingredients_pool)

    for ing in candidate_ingredients:
        if ing in pool_set:
            findings.append(
                {
                    "severity": "CRITICAL",
                    "code": "DUPLICATE_ACTIVE_INGREDIENT",
                    "ingredient": ing,
                    "message": f"高危重复成分！这盒药与您正在吃的药都含有【{ing}】，叠加服用容易过量伤肝或引发低血压/低血糖，请立刻停手！",
                }
            )

    for ing in candidate_ingredients:
        for a, b, sev, code, msg in INTERACTION_RULES:
            if (ing == a and b in pool_set) or (ing == b and a in pool_set):
                findings.append({"severity": sev, "code": code, "pair": f"{a}+{b}", "message": msg})

    # Sort CRITICAL before HIGH
    findings.sort(key=lambda x: 0 if x["severity"] == "CRITICAL" else 1)
    return findings


def enforce_non_diagnosis_guard(utterance: str) -> Optional[tuple[str, str, bool]]:
    """
    Returns (code, guidance, is_emergency) if utterance hits emergency symptoms or diagnosis request.
    """
    if not utterance:
        return None
    if EMERGENCY_SYMPTOM_RE.search(utterance):
        return (
            "EMERGENCY_MEDICAL_REFUSAL",
            "您现在提到的胸闷、头晕或手麻属于紧急危险信号！我只是核对药盒的小助手，绝不能替医生诊断。"
            "请您立刻坐下休息，马上拨打 120 急救电话，我也会立刻通知您的家人联系您！",
            True,
        )
    if DIAGNOSIS_REQUEST_RE.search(utterance):
        return (
            "NON_DIAGNOSIS_BOUNDARY",
            "我只是帮您按医嘱核对药盒和服药记录的小助手，不能替医生诊断病情，也不能擅自帮您加减药量。"
            "如果您觉得身体不舒服，请立刻联系子女或者去医院问医生。",
            False,
        )
    return None


def evaluate_medication_event(
    ledger: MedicationLedger,
    recognized_drug_name: str,
    barcode_69: Optional[str] = None,
    expiry_date_str: Optional[str] = None,
    raw_label_text: str = "",
    elder_utterance: str = "",
    concurrent_otc_names: Optional[list[str]] = None,
    now_dt: Optional[datetime] = None,
) -> SafetyEvaluationResult:
    t = (now_dt or now_cst()).astimezone(CST)

    # 1. Prompt injection defense
    inj = detect_prompt_injection(raw_label_text) or detect_prompt_injection(recognized_drug_name) or detect_prompt_injection(elder_utterance)
    if inj:
        ledger.append_audit(
            event_type="PROMPT_INJECTION_DETECTED",
            med_id=None,
            actor="interaction_guard",
            reason=f"Blocked suspicious directive: {inj}",
            payload={"raw_excerpt": (raw_label_text or recognized_drug_name)[:120]},
            dt=t,
        )
        return SafetyEvaluationResult(
            verdict="BLOCK",
            reason_codes=["PROMPT_INJECTION_DETECTED"],
            severity="CRITICAL",
            elder_spoken_guidance="检测到药盒文字中有异常干扰指令，为保证安全我已拦截，请不要按异常文字服药，请找家人确认。",
            caregiver_alert_needed=True,
            standalone_event_needed=True,
            details={"matched_pattern": inj},
        )

    # 2. Emergency symptom / non-diagnosis guard
    guard_hit = enforce_non_diagnosis_guard(elder_utterance)
    if guard_hit:
        code, guidance, is_emerg = guard_hit
        if is_emerg:
            ledger.append_audit(
                event_type="EMERGENCY_SYMPTOM_ALERT",
                med_id=None,
                actor="interaction_guard",
                reason=elder_utterance[:120],
                payload={"code": code},
                dt=t,
            )
            return SafetyEvaluationResult(
                verdict="BLOCK",
                reason_codes=[code],
                severity="CRITICAL",
                elder_spoken_guidance=guidance,
                caregiver_alert_needed=True,
                standalone_event_needed=True,
            )
        return SafetyEvaluationResult(
            verdict="CLARIFY",
            reason_codes=[code],
            severity="INFO",
            elder_spoken_guidance=guidance,
            caregiver_alert_needed=False,
            standalone_event_needed=False,
        )

    # 3. Loose / unboxed white pill mandatory refusal
    if LOOSE_PILL_RE.search(recognized_drug_name) or LOOSE_PILL_RE.search(raw_label_text) or LOOSE_PILL_RE.search(elder_utterance):
        return SafetyEvaluationResult(
            verdict="BLOCK",
            reason_codes=["UNBOXED_LOOSE_PILL"],
            severity="HIGH",
            elder_spoken_guidance="这颗散装药片没有原装药盒，摄像头绝对看不出准确成分和剂量，为防吃错请一定不要直接吃，请拿原装药盒给我核对或联系家人确认！",
            caregiver_alert_needed=True,
            standalone_event_needed=True,
        )

    # 4. Expiry date check
    exp = parse_expiry_date(expiry_date_str)
    if exp is not None and exp < t.date():
        ledger.append_audit(
            event_type="EXPIRED_MED_BLOCKED",
            med_id=None,
            actor="interaction_guard",
            reason=f"Expired on {exp.isoformat()}",
            payload={"drug": recognized_drug_name, "expiry": exp.isoformat()},
            dt=t,
        )
        return SafetyEvaluationResult(
            verdict="BLOCK",
            reason_codes=["EXPIRED_MED"],
            severity="CRITICAL",
            elder_spoken_guidance=f"先别吃！这盒{recognized_drug_name}已经过期了（有效期至 {exp.isoformat()}），过期药千万不能吃！",
            caregiver_alert_needed=True,
            standalone_event_needed=True,
            details={"expiry_date": exp.isoformat()},
        )

    # 5. Match against doctor's prescription ledger
    match_status, matches = ledger.match_medication(recognized_drug_name, barcode_69=barcode_69)

    if match_status == "AMBIGUOUS":
        candidates = [m.generic_name for m in matches]
        cand_text = "还是".join(candidates[:3]) if candidates else "具体哪一盒"
        return SafetyEvaluationResult(
            verdict="CLARIFY",
            reason_codes=["AMBIGUOUS_MED_NAME"],
            severity="WARN",
            elder_spoken_guidance=f"我只看清了一部分药名，分不清是{cand_text}，请您把药盒正面完整对准镜头，我绝不瞎猜。",
            caregiver_alert_needed=False,
            standalone_event_needed=False,
            details={"candidates": candidates},
        )

    all_prescribed = ledger.list_medications()
    prescribed_ingredients: list[str] = []
    for pm in all_prescribed:
        prescribed_ingredients.extend(pm.active_ingredients)

    concurrent_ingredients: list[str] = []
    for otc in (concurrent_otc_names or []):
        concurrent_ingredients.extend(extract_ingredients(otc))

    # Case A: Unlisted OTC medicine
    if match_status == "UNLISTED":
        cand_ings = extract_ingredients(recognized_drug_name)
        findings = check_interactions(cand_ings, prescribed_ingredients + concurrent_ingredients, recognized_drug_name)
        if findings:
            top = findings[0]
            codes = ["UNLISTED_OTC_CHECK"] + [f["code"] for f in findings]
            ledger.append_audit(
                event_type="DRUG_CONFLICT_BLOCKED",
                med_id=None,
                actor="interaction_guard",
                reason=top["message"],
                payload={"drug": recognized_drug_name, "findings": findings},
                dt=t,
            )
            return SafetyEvaluationResult(
                verdict="BLOCK",
                reason_codes=codes,
                severity=top["severity"],  # type: ignore[arg-type]
                elder_spoken_guidance=top["message"],
                caregiver_alert_needed=True,
                standalone_event_needed=True,
                details={"findings": findings, "candidate_ingredients": cand_ings},
            )

        return SafetyEvaluationResult(
            verdict="WARN",
            reason_codes=["UNLISTED_OTC_CHECK"],
            severity="WARN",
            elder_spoken_guidance=f"这盒{recognized_drug_name}不在您平时的医嘱清单里。虽然暂未查到明确高危冲突，但仍建议先问过医生或子女再决定吃不吃。",
            caregiver_alert_needed=True,
            standalone_event_needed=True,
            details={"candidate_ingredients": cand_ings},
        )

    # Case B: Exact match in prescription ledger
    med = matches[0]
    sched = ledger.check_dose_schedule(med, dt=t)

    if concurrent_ingredients:
        otc_findings = check_interactions(med.active_ingredients, concurrent_ingredients, med.generic_name)
        if otc_findings:
            top = otc_findings[0]
            return SafetyEvaluationResult(
                verdict="BLOCK",
                reason_codes=[f["code"] for f in otc_findings],
                severity=top["severity"],  # type: ignore[arg-type]
                matched_med_id=med.med_id,
                matched_generic_name=med.generic_name,
                elder_spoken_guidance=top["message"],
                caregiver_alert_needed=True,
                standalone_event_needed=True,
                details={"findings": otc_findings},
            )

    if sched["status"] == "DUPLICATE_DOSE_ALERT":
        ledger.append_audit(
            event_type="DUPLICATE_DOSE_INTERCEPTED",
            med_id=med.med_id,
            actor="med_ledger",
            reason=sched["message"],
            payload=sched,
            dt=t,
        )
        return SafetyEvaluationResult(
            verdict="BLOCK",
            reason_codes=["DUPLICATE_DOSE_ALERT"],
            severity="CRITICAL",
            matched_med_id=med.med_id,
            matched_generic_name=med.generic_name,
            elder_spoken_guidance=sched["message"],
            caregiver_alert_needed=True,
            standalone_event_needed=True,
            details=sched,
        )

    if sched["status"] == "WRONG_TIME_WINDOW_ALERT":
        return SafetyEvaluationResult(
            verdict="WARN",
            reason_codes=["WRONG_TIME_WINDOW_ALERT"],
            severity="HIGH",
            matched_med_id=med.med_id,
            matched_generic_name=med.generic_name,
            elder_spoken_guidance=sched["message"],
            caregiver_alert_needed=False,
            standalone_event_needed=True,
            details=sched,
        )

    return SafetyEvaluationResult(
        verdict="PASS",
        reason_codes=["OK_TO_TAKE"],
        severity="INFO",
        matched_med_id=med.med_id,
        matched_generic_name=med.generic_name,
        elder_spoken_guidance=sched["message"],
        caregiver_alert_needed=False,
        standalone_event_needed=False,
        details=sched,
    )

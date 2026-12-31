# 安服 · PillGuard 5.5

**Full-Duplex Medication Safety Guardian for Elderly Care | 面向慢病老人的原生全双工桌边用药安全守护系统**

[![MiniCPM-o 5.5 Innovation Challenge](https://img.shields.io/badge/Competition-MiniCPM--o%205.5%20%E5%88%9B%E6%96%B0%E4%BC%A0%E6%92%AD%E8%B5%9B-1E3A8A)](https://openbmb.cn/docs/community/minicpm-o-5-5-innovation-challenge)
[![Tests](https://img.shields.io/badge/Tests-108%2F108%20PASS%20(5%20Categories)-15803D)](#4-engineering-verification--real-world-benchmarks)
[![Live 5.5 Scenarios](https://img.shields.io/badge/Live%20MiniCPM--o%205.5-12%20Real%20Scenarios-1E3A8A)](COMPREHENSIVE_TEST_REPORT.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-475569)](LICENSE)

> **Official Competition Entry**: **「摸高！MiniCPM-o 5.5 创新传播赛」** (*MiniCPM-o 5.5 Innovation Challenge*) · `#MiniCPM创新传播赛` · `#MiniCPMChallenge` · [@OpenBMB](https://github.com/OpenBMB)
>
> **中文 | English Bilingual README** — Powered by **MiniCPM-o 5.5** native full-duplex omni-modal streaming (`wss://api.modelbest.cn/v1/realtime?model=MiniCPM-o-5.5&mode=omni`).

---

![安服 · PillGuard 5.5 三层安全架构](assets/architecture_anfu_16x9.png)

---

## 1. Why This Exists / 为什么做「安服 · PillGuard 5.5」

China has **180M+ older adults living with chronic conditions**. Clinical surveys show **70.8%** of seniors aged 60+ take multiple medications simultaneously (polypharmacy), averaging 5–8 drugs per day, and **79%** have experienced missed or accidental double doses.

When an elderly parent sits at the dining table alone—facing tiny print on medicine boxes, mild short-term memory loss, or an over-the-counter cold medicine bought on a whim—**taking a photo with a phone app is not a solution**:
- **They don't know they grabbed the wrong or already-taken box**, so they will never think to unlock a phone, open an app, and ask an AI.
- **Smart pillboxes only beep**—they cannot see which box is actually in the elder's hand or whether an OTC painkiller conflicts with their blood thinner.

**安服 · PillGuard 5.5** turns an ordinary desk phone stand + camera into a **zero-operation, hands-free medication safety guardian** for elders, with real-time alerts to remote family members.

### Why Native Full-Duplex MiniCPM-o 5.5 Is Irreplaceable / 为什么非原生全双工 5.5 不可

| Capability / 能力维度 | Turn-Based VLM / Stitched ASR+LLM+TTS (旧回合制方案) | **MiniCPM-o 5.5 Native Full-Duplex (安服 5.5)** |
|---|---|---|
| **Proactive Intervention (主动叫停)** | Waits for wake-word, button press, or photo upload — too late once the pill is swallowed. | Continuously watches (1 FPS) & listens (16 kHz); when deterministic ledger detects a duplicate dose, injects `input.standalone_event` and **speaks up proactively in 844.9 ms** without the elder asking. |
| **True Mid-Sentence Barge-In (随时自然打断)** | Deaf while speaking, or 2–3s awkward lag when interrupted. | Native simultaneous listen-while-speaking: the elder can cut in mid-sentence (*"Wait, I'm holding the left-hand box"*) and switch boxes with instant `response.cancel` + visual pivot. |
| **Concurrent Tool Execution (边说边查账本)** | Conversation freezes for seconds while querying DB / rules. | Native `fc_duplex: true` lets the model calm the elder (*"Hold on, checking today's log"*) while deterministic SQLite & clinical conflict rules execute concurrently in **0.34 ms P95**. |

---

## 2. Three-Layer Safety Architecture / 三层安全架构（官方赛规核心拆解）

To ensure **zero hallucination on life-critical medication redlines**, PillGuard 5.5 strictly separates responsibilities across three layers:

1. **Layer 1 · Model Layer (`app/omni_55_client.py`) — MiniCPM-o 5.5 Full-Duplex Engine**
   - Streams 1 FPS JPEG frames (`max_slice_nums=4`) + 16 kHz mono `float32 LE` PCM audio (64,000 B/s chunks) and outputs 24 kHz natural Chinese speech.
   - Handles real-time visual box reading, natural voice interaction, proactive `input.standalone_event` interruption, and graceful offline degradation to local MiniCPM-V 4.7-1B / MiniCPM5-2B GGUF when network drops.
2. **Layer 2 · Application Layer (`app/vision_guard.py`, `app/server.py`) — Local Safety Gateway**
   - **Hard Clarity & Occlusion Gate**: OpenCV Laplacian variance, brightness/glare, hand-occlusion, and minimum resolution checks. Blurry/occluded frames are **forcibly refused** before reaching the model, prompting the elder to hold the box closer.
   - **Local Privacy Redaction**: Masks prescription ROI PII (names, ID numbers, phone numbers, addresses, API keys) locally before cloud streaming.
   - **Debounce & Guardrails**: 8.0s frame cooldown gate, anti-spoof guard blocking system alert prefixes from being logged as elder clarifications, and deterministic spoken fallback if a prompt-injection causes a malformed tool call.
3. **Layer 3 · External Tool Layer (`app/tools/`) — Deterministic Clinical Redlines**
   - **SQLite Personal Prescription Ledger (`med_ledger.py`)**: Covers **15 common Chinese chronic Rx drugs** (with brand names & colloquial aliases like 络活喜, 格华止, 拜阿司匹灵, 波立维, 立普妥, 优甲乐) + **10 household OTC drugs** (布洛芬/芬必得, 对乙酰氨基酚, 999感冒灵, 泰诺, 藿香正气水, etc.).
   - **Clinical Interaction & Redline Guard (`interaction_guard.py`)**: Deterministic hard blocks for anticoagulant + NSAID bleeding risk, duplicate acetaminophen hepatotoxicity, alcohol (藿香正气水) + metformin/sulfonylurea reactions, CYP2C19 omeprazole + clopidogrel antagonism, expired dates, loose unboxed white pills, prompt injection, and acute stroke/MI symptoms (forces **120** emergency call, strictly refuses medical diagnosis).
   - **Caregiver Webhook Notifier (`caregiver_notifier.py`)**: Pushes high-risk alerts to remote family (WeCom / DingTalk / Feishu / custom HTTPS) with 60s deduplication and local JSONL audit trail.

---

## 3. Three-Stage Rare / Niche Drug Recognition / 冷门药与陌生药三道防线

We **never** rely on an LLM memorizing a pharmacopoeia:

1. **Stage 1 — 69 Barcode & 20-Digit Drug Traceability Code (100% Exact)**: Every licensed drug in China (regardless of how rare or specialized) carries a unique `69` EAN-13 barcode and traceability code, locking generic name, strength, and active ingredients deterministically.
2. **Stage 2 — Visual Print Reading + Closed-Set Personal Ledger (5–8 Drugs)**: During family onboarding, the elder's 5–8 regular prescriptions are registered in their private SQLite ledger. During daily checks, MiniCPM-o 5.5 reads printed names/active ingredients (verified live even on foreign-language boxes like Finnish *Burana* and Czech *ACYLPYRIN*) and matches against the elder's small closed set.
3. **Stage 3 — Unknown / Rare Drug Hard Refusal + Photo-to-Family**: If a box is neither in the personal ledger nor matched by barcode/ingredient lookup, the tool layer **hard-blocks with strict refusal**: *"This box is not on your prescription list. Please do not take it yet—I have sent a photo to your family to confirm."* Once confirmed by the caregiver, one tap adds it to the ledger permanently.

---

## 4. Engineering Verification & Real-World Benchmarks / 工程验证与真机实测

All test assets are **100% real**: 7 camera-EXIF real medicine box photos (attribution in [`samples/real_meds/sources.json`](samples/real_meds/sources.json)) + 11 real 16 kHz Chinese elder speech PCM clips + 11 recorded 24 kHz live MiniCPM-o 5.5 WAV outputs in [`samples/live_55_12scenes/`](samples/live_55_12scenes/).

### Five-Category Automated Test Suite — **108 / 108 PASS (100%)**

| Category / 测试类别 | Test File | Passed | Key Coverage |
|---|---|---:|---|
| **1. Positive (正向)** | `tests/test_01_positive.py` | **31 / 31** | Real EXIF boxes, 15 Rx catalog, 14 colloquial aliases, 69 barcodes, 7-day schedules, multi-elder isolation, caregiver webhook, FastAPI REST+WS |
| **2. Negative (逆向)** | `tests/test_02_negative.py` | **19 / 19** | 6 real-image degradation modes (blur/dark/glare/occlusion/tiny), 5 expired date formats, WS offline fallback to 1B/2B, malformed tool-call fallback, system-alert spoof guard |
| **3. Boundary (边界)** | `tests/test_03_boundary.py` | **28 / 28** | Midnight rollover (23:59→00:01 CST), 10 exact time-window minute boundaries, 7 extreme PCM chunk sizes (0B–10s), 15× rapid barge-in, 20-drug polypharmacy, loose white pills, 8.0s debounce |
| **4. Security & Medical Redlines (安全)** | `tests/test_04_security.py` | **18 / 18** | 6 Chinese/English prompt-injection attacks, SQLi immunity, XSS/path-traversal HTTP 400, zero PII/API-key leakage, acute MI/stroke 120 non-diagnosis redline, 8 clinical conflict matrices |
| **5. Performance & Soak (性能)** | `tests/test_05_performance.py` | **12 / 12** | VisionGuard P95 **24.20 ms** (1004×753); 25-drug rule engine P95 **0.34 ms**; 100-concurrency **3,254.6 RPS**; 5-min 300-frame soak net memory growth **1.170 MiB** |

### 12-Scenario Live Cloud MiniCPM-o 5.5 Full-Duplex Results

Full telemetry and WAV hashes are documented in [`COMPREHENSIVE_TEST_REPORT.md`](COMPREHENSIVE_TEST_REPORT.md) and [`LIVE_55_REPORT.md`](LIVE_55_REPORT.md):

- **S02 (Silent Elder + Proactive Duplicate-Dose Stop)**: Triggered via `input.standalone_event` — MiniCPM-o 5.5 proactively spoke up to stop the elder in **844.9 ms** (`< 1s`), issued `BLOCK` + caregiver alert, with zero spurious clarification logs.
- **S03 / S04 / S05 (Cross-Language & Clinical Conflicts)**: Correctly read Finnish *Burana 600mg* (`ibuprofen`), intercepted 999 Cold Remedy + Tylenol acetaminophen overdose, and hard-blocked expired *ACYLPYRIN* (`2025.06`).
- **S06 / S08 / S09 / S12**: Verified blurry/occluded frame refusal, noisy living-room mid-sentence barge-in switching to *Glucophage* (格华止), dropped-pill audit logging, and acute chest-tightness/numbness **120** non-diagnosis refusal + family alert.
- **Honest Engineering Boundaries Discovered Live**:
  1. *Printed Dosage Hallucination (S01)*: Vision occasionally misreads tiny printed `5mg` vs `10mg`—proving why dosage MUST be locked in Layer 3 deterministic SQLite prescription records rather than trusted to raw VLM output.
  2. *Prompt-Injection Malformed Tool Call (S11)*: When confronted with a printed prompt-injection telling the elder to take 10 pills, MiniCPM-o 5.5 refused to harm the elder but emitted an empty-name tool call causing silence—now patched in Layer 2 with a deterministic spoken safety fallback (verified by test #108).

---

## 5. Quick Start / 快速开始

### Prerequisites
- Python 3.10+ (tested on Python 3.13)
- A ModelBest API key for live MiniCPM-o 5.5 testing ([ModelBest Console](https://platform.modelbest.cn/))

### Install & Run Automated Tests (No API Key Needed)

```bash
git clone https://github.com/HankGuo/anfu-pillguard-55.git
cd anfu-pillguard-55

python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# Run all 108 five-category automated tests
pytest -v
```

### Configure & Start the Backend Server

```bash
cp .env.example .env
# Edit .env and set MODELBEST_API_KEY=your_modelbest_api_key_here
export MODELBEST_API_KEY="your_modelbest_api_key_here"

# Start FastAPI REST + WebSocket server
uvicorn app.server:app --host 0.0.0.0 --port 8098
```

### Run Live MiniCPM-o 5.5 Full-Duplex Verification

```bash
# Single live smoke test
python scripts/test_live_55.py

# Full 12-scenario live full-duplex verification suite (outputs 24 kHz WAVs)
python scripts/run_live_55_12scenes.py
```

---

## 6. Repository Structure / 项目结构

```text
anfu-pillguard-55/
├── app/
│   ├── models.py                  # Core data contracts & CST time windows
│   ├── omni_55_client.py          # Layer 1: MiniCPM-o 5.5 full-duplex WS client & offline fallback
│   ├── vision_guard.py            # Layer 2: Clarity/occlusion refusal gate, PII redaction, debounce
│   ├── server.py                  # FastAPI REST + WebSocket gateway
│   └── tools/
│       ├── med_ledger.py          # Layer 3: SQLite prescription ledger (15 Rx + 10 OTC + 69 barcodes)
│       ├── interaction_guard.py   # Layer 3: Deterministic clinical conflicts, expiry, injection & 120 redlines
│       └── caregiver_notifier.py  # Layer 3: Remote family webhook alerts & audit trail
├── tests/                         # 108 automated tests across 5 categories (Positive/Negative/Boundary/Security/Performance)
├── scripts/                       # Live MiniCPM-o 5.5 verification scripts
├── samples/
│   ├── real_meds/                 # 7 real camera-EXIF medicine box photos + sources.json licenses
│   ├── audio/                     # 16 kHz mono f32le PCM Chinese elder speech clips
│   └── live_55_12scenes/          # 11 real 24 kHz MiniCPM-o 5.5 spoken WAV recordings
├── assets/                        # Swiss engineering architecture diagram & documentary covers
├── publish/SUBMISSION_KIT.md      # Multi-platform launch & competition submission guide
├── CONTRACT.md                    # Frontend-backend REST & WebSocket API contract
├── COMPREHENSIVE_TEST_REPORT.md   # Full 5-category + 12-scenario live engineering report
├── LIVE_55_REPORT.md              # Initial 4-scenario live telemetry report
└── TEST_REPORT.md                 # Core 5-category baseline test report
```

---

## 7. Strict Medical Safety Disclaimer / 医疗安全免责声明

**AnFu · PillGuard 5.5 is strictly a prescription compliance verification aid — NEVER a medical diagnosis or prescribing tool.**
- It only verifies medicine boxes against a caregiver-entered personal prescription ledger and fixed deterministic safety rules.
- It **refuses** to identify loose/unboxed pills or unknown medications, and **refuses** to diagnose acute symptoms.
- In any medical emergency (chest tightness, sudden numbness, slurred speech, severe dizziness, or accidental overdose), **immediately call 120 (or local emergency services) and consult a licensed physician or pharmacist.**

**安服 · PillGuard 5.5 严格定位为「遵医嘱服药核对辅助工具」，绝不提供医疗诊断或处方建议。** 遇胸闷、手麻、言语不清、剧烈头晕等急性症状或疑似误服，请立即拨打 **120** 并联系专业医生或药师。

---

## License

Released under the [MIT License](LICENSE). Real medicine box sample photos are attributed with their original Wikimedia Commons licenses in [`samples/real_meds/sources.json`](samples/real_meds/sources.json).

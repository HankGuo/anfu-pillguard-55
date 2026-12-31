# 《安服 · PillGuard 5.5》五平台差异化参赛投稿包（SUBMISSION_KIT.md）

> 官方赛规入口：https://openbmb.cn/docs/community/minicpm-o-5-5-innovation-challenge
> 截稿与榜单锁定时间：**2027-01-25 23:59 (UTC+8)**
> **重要铁律**：所有平台发布**当天**必须把原帖链接提交至官方报名通道，方可计入排名与官方投流（初审通过即获基础投流，1K/10K/100K/1M 阶梯最高 ¥10,000）。

---

## 一、素材清单（全部位于 `publish/` 目录，开箱即发）

| 平台 | 成片 / 图文素材 | 推荐封面 | 时长与规格 |
|---|---|---|---|
| **B站（首攻主赛道）** | `publish/pillguard55_bilibili_16x9.mp4` | `publish/assets/cover_16x9.png` | 1920×1080 (16:9), ~2分36秒 |
| **抖音** | `publish/pillguard55_douyin_9x16.mp4` | `publish/assets/cover_9x16.png` | 1080×1920 (9:16), ~58秒 |
| **微信视频号** | `publish/pillguard55_douyin_9x16.mp4` | `publish/assets/cover_9x16.png` | 1080×1920 (9:16), ~58秒 |
| **微信公众号「算力白肉」** | 长文图文 + `publish/assets/cover_16x9.png` + `publish/assets/architecture_anfu_16x9.png` | `publish/assets/cover_16x9.png` | 深度一手实测文章（配视频号卡片） |
| **X (Twitter)** | `publish/pillguard55_x_en_45s.mp4` + `publish/assets/architecture_anfu_16x9.png` | `publish/assets/cover_16x9.png` | 1920×1080 (16:9), ~42秒英文高密版 |
| **即刻 / 小红书（加分扩散）** | `publish/pillguard55_douyin_9x16.mp4` 或封面+架构图图文 | `publish/assets/cover_9x16.png` | 轻量化共鸣帖 |

---

## 二、各平台差异化发布文案（严禁一稿通发）

### 1. B站（科技区 / 人工智能，硬核工程 + 社会温度）
- **标题（3 选 1，推荐第 1 条）**：
  1. `我用 MiniCPM-o 5.5 给慢病老人做了个“桌边吃药守护眼”：全程静音，0.84秒主动开口叫停重复服药！`
  2. `为什么拍照 AI 救不了吃错药的老人？原生全双工 MiniCPM-o 5.5 真实药盒 12 场景硬核实测`
  3. `【MiniCPM-o 5.5 创新传播赛】108项测试+12场真机实测：把端侧全双工真正放进1.8亿老人餐桌`
- **简介正文**：
  > 中国有超过 1.8 亿慢性病老人，70.8% 需要同时服用多种药物，79% 曾漏服或加倍误服。
  > 为什么手机拍照 OCR 和半双工语音助手都帮不上忙？因为**拿错药、重复吃药的老人根本不知道自己拿错了**，他不会主动解锁拍照问 AI。
  >
  > 本作品 **《安服 · PillGuard 5.5》** 基于面壁智能 **MiniCPM-o 5.5** 原生全双工（边看、边听、边说、随时打断、并发调工具）打造，严格按照大赛要求拆解三层架构：
  > - **模型层（MiniCPM-o 5.5）**：1 FPS 看桌面药盒 + 16 kHz 实时听声 + `fc_duplex` 全双工打断，全程静音下通过 `input.standalone_event` **844.9 ms 主动开口叫停重复服药**；
  > - **应用层（App）**：OpenCV 清晰度/暗光/手遮挡门禁（P95 24.20 ms，看不清强制拒答绝不瞎猜）+ 患者姓名/身份证/手机号/住址本地脱敏 + 断网自动降级本地 MiniCPM-V 4.7-1B / MiniCPM5-2B；
  > - **外部工具层（Tool）**：SQLite 医嘱台账（15 种中国慢病处方药 + 10 种家庭常备 OTC + 临床冲突/过期/散装白药片/Prompt 注入/120 急救非诊断红线，P95 0.34 ms）+ 异地子女微信/企微告警。
  >
  > 视频内全部为**真实相机 EXIF 药盒照片 + 云端真 MiniCPM-o 5.5 24 kHz 实时原声**，并诚实公开了视觉偶发剂量幻觉、注入静默边界等 3 项真机踩坑与工程兜底。
  >
  > 参与 **MiniCPM-o 5.5 创新传播赛**  #MiniCPM创新传播赛 @OpenBMB @面壁智能
- **标签**：`MiniCPM创新传播赛` `MiniCPM-o 5.5` `面壁智能` `OpenBMB` `AI养老` `科技向善` `全双工大模型`

---

### 2. 抖音（强痛点前 3 秒钩子 + 情感共鸣转发）
- **标题 / 文案**：
  > 爸妈一天吃 8 种药，刚吃过转头又拿起来怎么办？🤯
  > 拍照 AI 老人根本不会用，也不知道自己拿错了！
  > 用面壁智能 **MiniCPM-o 5.5** 全双工做了个桌边“吃药守护眼”：老人零按键、不说话，拿起吃过的降压药 **0.84 秒主动开口喊停**，还能拦住过期药和感冒药冲突，同步提醒异地子女！
  > 科技向善，转发给家里有慢病长辈的朋友 ❤️
  > #MiniCPM创新传播赛 #MiniCPM #AI养老 #科技向善 #慢性病老人用药 @OpenBMB @面壁智能

---

### 3. 微信视频号（家庭群裂变语境 + 克制温暖）
- **文案**：
  > 家里有高血压、糖尿病长辈的朋友一定要看。
  > 老人每天吃五六种药，最怕的不是忘吃，而是**转头忘了刚吃过、又加倍吃一次**，或者感冒顺手混吃冲突的 OTC。
  > 我们用 **MiniCPM-o 5.5** 原生全双工做了《安服 · PillGuard 5.5》：桌上架个镜头，老人零操作，看清药盒、对照医嘱账本，发现重复服药 **0.84 秒主动开口拦住**，看不清绝不瞎猜，胸闷手麻等急救信号严禁瞎诊断直接催拨 120。
  > 参与 **MiniCPM-o 5.5 创新传播赛** #MiniCPM创新传播赛 @OpenBMB @面壁智能

---

### 4. 微信公众号「算力白肉」（深度一手实测文章框架）
- **主标题**：`我用全双工 MiniCPM-o 5.5 给慢病老人做了个“桌边吃药守护眼”：108 项测试、12 场真机实录与 3 个诚实翻车点`
- **导语**：从中国 1.8 亿慢病老人 70.8% 多重用药的真实家庭痛点切入，讲透“为什么这件事普通大模型和拍照 OCR 根本干不了，非全双工 5.5 不可”。
- **正文结构**：
  1. 痛点与一性原理：老人不知道自己拿错了药
  2. 三层架构拆解（嵌入 `publish/assets/architecture_anfu_16x9.png`）：为什么剂量和冲突绝不能交给大模型
  3. 12 场景云端真机实测硬数据（重点放 **844.9 ms** 静音主动叫停、跨语种读芬兰版布洛芬与捷克版过期阿司匹林、室内粉红底噪打断换格华止、胸闷手麻 120 拒诊）
  4. 诚实踩坑录（视觉偶发 5mg/10mg 幻觉、系统预警误触日志工具已根治、提示词注入静默兜底）
  5. 108/108 五大类自动化测试与 5 分钟长稳内存曲线（1.17 MiB）
- **文末必填**：`本文参与「MiniCPM-o 5.5 创新传播赛」 #MiniCPM创新传播赛 @OpenBMB @面壁智能`（内嵌同日发布的视频号原片卡片）。

---

### 5. X / Twitter（英文高密度技术 Thread，主攻海外开发者与 @OpenBMB 转发）
- **Tweet 1 (附 `pillguard55_x_en_45s.mp4`)**:
  > Turn-based vision AI can't save an elderly parent from double-dosing—because they don't know they grabbed the wrong box.
  >
  > Meet **PillGuard 5.5**, a hands-free full-duplex medication guardian built on **MiniCPM-o 5.5** (`fc_duplex=true`).
  >
  > Zero buttons. Zero wake word. **844.9 ms** proactive spoken stop via `input.standalone_event` when a duplicate dose is picked up.
  >
  > Built for the MiniCPM-o 5.5 Innovation Challenge #MiniCPMChallenge @OpenBMB 🧵👇
- **Tweet 2 (附 `architecture_anfu_16x9.png`)**:
  > Clean 3-layer separation — because LLMs should NEVER guess life-critical dosages:
  > 1️⃣ **App Layer**: OpenCV blur/dark/occlusion gate (P95 24.20ms, refuses blurry frames) + PII scrubbing + offline 1B/2B fallback
  > 2️⃣ **Model Layer**: MiniCPM-o 5.5 Realtime Omni WS (1 FPS video + 64,000B 16kHz f32le PCM + mid-sentence barge-in)
  > 3️⃣ **External Tools**: Deterministic SQLite prescription ledger (15 Rx + 10 OTC clinical redlines, P95 0.34ms) + caregiver webhook
- **Tweet 3 (Honest Engineering)**:
  > Real numbers, zero fake demos:
  > ✅ **108/108** 5-category automated tests (Positive / Negative / Boundary / Security / 5-min Soak @ 1.17 MiB growth)
  > ✅ **12** live MiniCPM-o 5.5 scenarios on real EXIF medicine photos
  > ✅ Honest findings: caught occasional 5mg/10mg VLM hallucination (proving Layer 3 SQLite is essential) + hardened malformed tool-call fallback under prompt injection.
  >
  > #MiniCPMChallenge @OpenBMB

---

## 三、发布当天提交流程清单（Checklist）
- [ ] **1. 首发 B站**：上传 `pillguard55_bilibili_16x9.mp4` + `cover_16x9.png`，核对标题/简介含 `MiniCPM-o 5.5 创新传播赛` 与 `#MiniCPM创新传播赛` 并 `@OpenBMB @面壁智能`。
- [ ] **2. 同步抖音 & 视频号**：上传 `pillguard55_douyin_9x16.mp4` + `cover_9x16.png`，带 `#MiniCPM创新传播赛`。
- [ ] **3. 同步公众号「算力白肉」**：插入视频号卡片 + `architecture_anfu_16x9.png`。
- [ ] **4. 同步 X (Twitter)**：发布 3 连 Thread，主帖附 `pillguard55_x_en_45s.mp4`，带 `#MiniCPMChallenge @OpenBMB`。
- [ ] **5. 当天登记官方链接**：立刻打开 `https://openbmb.cn/docs/community/minicpm-o-5-5-innovation-challenge` 提交各平台原帖链接，解锁官方初审投流！

# PillGuard 5.5 · 前后端协作契约（CONTRACT.md）

> 给 Antigravity 前端工程团队的接口与视觉规范文档。

## 一、视觉红线（最高优先级）
- **严禁 Tailwind CSS 廉价 AI 模板风**：禁止圆角卡片堆砌、禁止彩色小胶囊标签（pill badges）、禁止通用 SaaS 仪表盘/侧边栏/数据看板风格。
- **推荐视觉语言**：**温暖适老化实体桌面硬件屏 / 纸质药历台灯风**——暖米白纸面底色（`#F7F3EA`）、深墨棕高对比大号字体（`#1F1B16`，关键提示字号 ≥ 28px）、实体状态灯（绿=按嘱可服 / 琥珀=需确认 / 朱红=立刻停手）、大面积实时镜头取景框 + 底部极简语音波形与大号字幕条。

## 二、后端启动方式
```bash
cd .
uvicorn app.server:app --host 0.0.0.0 --port 8098
```

## 三、REST 接口清单

### 1. `GET /api/health`
返回当前运行模式（`live_55` / `offline_local` / `replay_test`）、密钥就绪状态、医嘱药品数及三层架构摘要。

### 2. `GET /api/schedule`
返回老人今日医嘱清单（`medications[]`）：含 `med_id`, `generic_name`, `aliases`, `dosage`, `windows`, `max_daily_doses`, `barcode_69`, `notes`。

### 3. `GET /api/history?limit=50`
返回 `doses[]`（今日及历史服药记录）、`audit_events[]`（不可篡改审计与打断澄清日志）、`caregiver_alerts[]`（家属告警记录）。

### 4. `POST /api/verify-frame`（`multipart/form-data`）
- 字段：`file`（JPEG/PNG 图像，必填）、`recognized_drug_name`、`barcode_69`、`expiry_date`、`raw_label_text`、`elder_utterance`、`record_if_pass`（bool）。
- 返回：`layer`（`"app"` 或 `"tool"`）、`vision`（清晰度/曝光/条码结果）、`evaluation`（`verdict: PASS | WARN | BLOCK | CLARIFY`、`reason_codes`、`elder_spoken_guidance`、`disclaimer`）。

### 5. `POST /api/clarification`（`application/json`）
- 请求体：`{"drug_name": "氨氯地平片", "utterance": "我刚才没吃，药片掉地上了"}`
- 作用：不可篡改追加 `ELDER_CLARIFICATION` 审计记录并向异地子女发送温和复核提醒。

## 四、全双工 WebSocket 协议（`WS /ws/session?mode=live_55|offline_local|replay_test`）

### 客户端发送（JSON）
- 1 秒音视频切片：`{"type": "av_slice", "audio_base64": "<64,000B 16kHz f32le PCM base64>", "image_base64": "<JPEG base64>"}`
- 语音打断：`{"type": "barge_in", "utterance": "等等，我拿的是左手这盒", "new_drug_hint": "..."}`
- 触发工具核对：`{"type": "tool_check", "args": {"drug_name": "布洛芬"}}`
- 心跳 / 关闭：`{"type": "ping"}` / `{"type": "close"}`

### 服务端推送（JSON，每条必带 `layer: "model" | "app" | "tool"`）
- `session.created`（`layer: "model"`）
- `vision_guard.passed` / `vision_guard.rejected`（`layer: "app"`）
- `response.spoken.delta` / `response.spoken.end`（`layer: "model"`）
- `input.standalone_event`（`layer: "tool"`，重复服药或高危冲突主动插嘴预警）
- `duplex.barge_in`（`layer: "model"`）

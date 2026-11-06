# 计量与计费

## 一句话模型

**定价用元，余额用积分；`points_per_yuan` 只在「元 ↔ 积分」的兑换时刻生效。**

| 时刻 | 比例 | 动作 | 余额（积分） |
|---|---|---|---|
| t1 | 20 | 充 10 元 | +200 → 200 |
| t2 | 20 | 消费 1 元 | −20 → 180 |
| t3 | 30（已改） | 消费 1 元 | −30 → 150 |

余额本身不随比例变化；比例变化只影响「同样 1 元要扣多少积分」，以及余额的元价值。
每一笔用量与充值都会写入当时的 `ratio_snapshot`，历史账可原样还原。

## 价格项

| kind | 单位 | 说明 |
|---|---|---|
| `image` | `image`（张） | 生图 |
| `text` | `mtoken`（百万 token） | 大纲、提示词 |
| `audio` | `second`（秒） | 语音合成 |

后台「价格设置」只填 **元**，页面会按当前比例显示「约合积分」。

## 系统设置

| 键 | 默认 | 范围 |
|---|---|---|
| `points_per_yuan` | 100 | 1 – 1 000 000（**必须 > 0**） |
| `audio_cost_yuan_per_second` | 0.01667 | 0 – 100 |
| `audio_concurrency` | 5 | 1 – 64 |
| `audio_min_seconds` | 2 | 0 – 120 |
| `image_concurrency` | 3 | 1 – 64 |

改比例时后台会二次确认，并提示对余额元价值的影响。

> 按 `page` / `call` 计价的旧条目会在启动时自动删除；接口写入这两种单位会被拒绝（400）。

## 结算公式

```
effective = max(实际秒数, audio_min_seconds)      # 仅语音
points    = ceil(effective × 元单价 × points_per_yuan)
cost_yuan = 实际秒数 × audio_cost_yuan_per_second  # 仅语音，按真实秒数
```

- 语音时长取上游 `original_duration`（Seed-Audio 的计费依据），倍速不影响
- 语音按「段」各记一条 `ai_usage_ledger`
- 文本与图片仍以 new-api 日志的 quota 结算，`price_yuan` 仅作快照

## 账本字段

`ai_usage_ledger`：`unit`、`price_yuan`、`ratio_snapshot`、`cost_yuan`、`cost_points`
`wallet_txns`：`ratio_snapshot`、`amount_yuan`

后台「用量统计」显示：数量 + 单位、单价（元）、扣积分、成本（元）。

## 语音出口

`TTS_PROVIDER=mock|newapi|doubao`（未设置时按 `MOCK_PROVIDERS` 决定）。

豆包直连（Seed-Audio 1.0）：

| 变量 | 默认 |
|---|---|
| `DOUBAO_API_KEY` | 空（必填） |
| `DOUBAO_AUDIO_BASE_URL` | `https://openspeech.bytedance.com` |
| `DOUBAO_AUDIO_MODEL` | `seed-audio-1.0` |
| `DOUBAO_TIMEOUT_SECONDS` | 180 |

- 纯文本：只传 `text_prompt`
- 参考音频：Task payload 传 `references: [{audio_url|audio_data}]`
- 已有音色：`voice_ref` 会转成 `references: [{speaker}]`
- 业务错误是 `HTTP 200 + code != 0`，会被判为失败并退款

## 并发

任务队列本身单 worker 串行；`audio_concurrency` / `image_concurrency` 分别限制
「同一条任务内同时在飞的请求数」。

- 语音默认 5，与豆包 Seed-Audio 的默认并发一致；超出需要向豆包购买并发包。
- 图片默认 3，生图是重请求，过大容易触发上游限流。

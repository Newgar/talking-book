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
| `voice_create_cost_yuan` | 0.01 | 0 – 100 |
| `bailian_tts_input_yuan_per_mtoken` | 1.5 | 0 – 100 000 |
| `bailian_tts_output_yuan_per_mtoken` | 12 | 0 – 100 000 |

改比例时后台会二次确认，并提示对余额元价值的影响。

> 按 `page` / `call` 计价的旧条目会在启动时自动删除；接口写入这两种单位会被拒绝（400）。

## 结算公式

```
effective = max(实际秒数, audio_min_seconds)      # 仅语音
points    = ceil(effective × 元单价 × points_per_yuan)
cost_yuan = 实际秒数 × audio_cost_yuan_per_second  # 豆包
cost_yuan = (输入 token × 1.5 + 输出 token × 12) / 1e6  # 百炼，覆盖上一行
```

- 豆包语音时长取上游 `original_duration`（Seed-Audio 的计费依据），倍速不影响
- 百炼语音时长从返回的 WAV 头解析，成本按上游 `task-finished` 里的 token 用量实算
- 语音按「段」各记一条 `ai_usage_ledger`
- 文本与图片的用户扣费仍以 new-api 日志的 quota 结算，`price_yuan` 仅作快照；上游成本另按牌价计算

### 成本 vs 扣费

**用户扣费只看 new-api 日志的 `quota`**（真实模式）：

```
points = ceil(quota / quota_per_unit / NEWAPI_PRICE_PER_UNIT × points_per_yuan)
```

**上游成本只按 `/api/pricing` 的牌价计算，和 quota 完全无关**：

```
按次（表达式含 fixed 或按次定价）：cost_yuan = 请求次数 × 牌价
按 token：                         cost_yuan = p / 1e6 × 输入牌价 + c / 1e6 × 输出牌价
```

- 按次图片模型：一次调用就是一次请求，`fixed(1)` = 1 元/次，成本 = 请求条数 × 1 元。
- 按 token 文本模型：`p` 是输入 token 数、`c` 是输出 token 数，分别乘对应牌价再除以 `1e6`。
- cache 归一化：**只有表达式显式引用 `cr` 时**，才把 cache token 从 `p` 中扣除；否则 `p` 使用完整 prompt token 数。
- 拿不到牌价或解析失败时，成本记 **0**，**不回退 quota**。

`billing_expr` 的常见写法与含义：

| 表达式 | 含义 | 示例 |
|---|---|---|
| `fixed(1)` | 按次 | 1.00 元/次 |
| `p * 2 + c * 8` | 输入 2 元/百万 token、输出 8 元/百万 token | 输入 1000、输出 500 → `(1000×2 + 500×8) / 1e6 = 0.006` 元 |
| `u("images_up_to_1_5k") * 0.12` | 按任务用量直接取结果 | 1K 图 0.12 元/张 |

- 表达式支持 `tier` / `fixed` / `u` / `cr`、加减乘除、三元、比较，以及 `max/min/abs/ceil/floor`；服务端做安全求值，不使用 `eval`
- 表达式含 `u(` 时按任务用量直接取结果，否则结果 ÷ `1e6`
- 图片会按请求 `size` 和是否有参考图填入 `images_up_to_1_5k` / `images_above_1_5k` / `input_images`
- 没有 `billing_expr` 的旧字段：`model_price` 按次；`model_ratio + completion_ratio` 按输入/输出 token
- new-api 牌价以美元标价，本项目**直接当人民币 1:1 使用，不做汇率换算**
- `/api/pricing` 进程内缓存 60 秒；取不到或解析失败时成本记 0，**不回退 quota**
- `quota` 只用于用户扣积分和记录 `upstream_quota`，**不参与成本计算**
- `price_yuan` 只是配置的用户单价快照，**不决定真实扣费**；真实扣费始终按 quota

## 账本字段

`ai_usage_ledger`：`unit`、`price_yuan`、`ratio_snapshot`、`cost_yuan`、`cost_points`
`wallet_txns`：`ratio_snapshot`、`amount_yuan`

`cost_yuan` / `cost_points` 只来自牌价，拿不到牌价时记 0；`points` 来自 quota；
`upstream_quota` 只保存上游 quota 原值，不参与成本；
`price_yuan` 只记录下单时的用户单价快照。

后台「用量统计」显示：数量 + 单位、单价（元）、扣积分、成本（元）。

## 语音出口

后台「系统设置 → 语音出口」可以直接切换并保存，**写入数据库后立即生效，不需要重启**：
`mock | newapi | doubao | bailian`。环境变量 `TTS_PROVIDER` 仍可作为兜底默认值。

单个任务可用 `payload.provider` 覆盖，优先级：

**payload > 数据库 > 环境变量 > mock 开关**

后台同时可以保存这些配置（同样写库并立即生效）：

| 键 | 说明 |
|---|---|
| `doubao_api_key` | 豆包 API Key |
| `bailian_api_key` | 百炼 API Key |
| `bailian_workspace_id` | 业务空间 ID，可空 |
| `bailian_region` | `beijing` / `singapore` |

百炼模型固定为 `qwen-audio-3.1-tts-flash`，后台不提供切换：plus 按字符计价，和当前的 token 成本模型不兼容。

读取设置时只返回 `doubao_api_key_configured` / `bailian_api_key_configured`，**不回显明文**；
提交时留空表示不修改，提交空串（后台的「清除」按钮）才会删除。

> 密钥以明文存入 `system_flags`，数据库文件需要按敏感数据保护。

### 豆包直连（Seed-Audio 1.0）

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

### 百炼直连（qwen-audio-3.1-tts-flash）

| 变量 | 默认 |
|---|---|
| `BAILIAN_API_KEY` | 空（必填） |
| `BAILIAN_WORKSPACE_ID` | 空（为空时用旧域名） |
| `BAILIAN_REGION` | `beijing`（`beijing` / `singapore`） |
| `BAILIAN_TIMEOUT_SECONDS` | 60（建音色 HTTP） |
| `BAILIAN_WS_TIMEOUT_SECONDS` | 120（合成 WebSocket） |
| `BAILIAN_VOICE_SAMPLE_MAX_BYTES` | 10 MB |
| `VOICE_DIR` | `data/voices`（参考音频落盘目录，不受任务资源 TTL 清理） |
| `VOICE_CLEANUP_INTERVAL_SECONDS` | 86400（孤儿音色清理间隔） |
| `VOICE_CLEANUP_DRY_RUN` | `true`（先只记录不删） |

和豆包的关键差别：

- **音色必须先注册**：百炼只认 `voice_id`，不能每次直接传参考音频
- **合成只有 WebSocket 流式**：`run-task → task-started → continue-task → finish-task → task-finished`
- **成本按 token 实算**：`task-finished.payload.usage` 直接给 `input_tokens` / `output_tokens`
- **用户侧仍按秒**：`audio` 价格项不变，只是成本被 token 公式覆盖

#### 音色注册

```
POST /api/v1/voices
{ "sample": "data:audio/wav;base64,...", "provider": "bailian" }
→ { "voice": {...}, "charged": 1, "balance": 900 }
```

`GET /api/v1/voices` 返回当前用户的音色列表。

参考音频在创建成功后会落盘到 `VOICE_DIR/<user_id>/<sha256>.<ext>`，用于上游音色失效后的重建；
落盘失败只记日志，已创建的音色仍然可用，只是无法自动重建。

合成时如果上游返回「音色不存在」类错误，服务端会把该音色标为 `failed`（失败计数清零），
任务失败并退款，同时提示用户重建。

```
POST /api/v1/voices/{voice_key}/rebuild
{ "sample": "可选；不传则用已落盘的样本" }
→ { "voice": {...}, "charged": 1, "balance": 900 }
```

- 音色正常（`status=ok`）时是空操作：不扣费、不调上游
- 模型固定为 `qwen-audio-3.1-tts-flash`，重建也只会用这个模型
- 并发重建只会创建一次、扣一次费（行锁 + `create_seq` 幂等引用）

#### 音色预览（新建角色第 3 步）

```
POST /api/v1/voices/preview
{ "name_cn": "佩奇", "traits": "爱笑", "ref_audio_b64": "可选" }
→ { voice_key, voice_prompt, preview_text, preview_audio_b64, seed, charged_points }
```

- 无参考音频：文本模型生成 `voice_prompt` → 声音设计 `create_voice` → 直接返回试音
- 有参考音频：复刻 `create_voice` → 再合成标准试音文本
- 计费：建音色 0.01 + 试音按秒 + 文本 token

```
POST /api/v1/voices/{voice_key}/preview
{ "seed": 12345 }   // 可空，空则随机
→ 同音色重抽，只收合成费
```

#### 绑定同步与孤儿回收

win_py 在启动、创建角色、删除角色后调用：

```
POST /api/v1/voices/sync
{ "voice_keys": ["bv_1", "bv_7"] }
```

云端按用户整体替换 `bound` 状态。每日任务选出：

```
bound = 0
AND status != 'deleted'
AND voice_id IS NOT NULL
AND created_at <= now - 1 天
AND (last_used_at IS NULL OR last_used_at <= now - 3 天)
```

删除上游音色后把行标成 `status='deleted'`、`deleted_at=now`，**行保留**。
`VOICE_CLEANUP_DRY_RUN=true` 时只写日志。

管理规则：

| 规则 | 说明 |
|---|---|
| 寻址 | `sha256(user_id + 参考音频)` + `target_model` 唯一 |
| 幂等 | 同一用户同一样本只建一次；并发由进程内锁 + 唯一约束兜底 |
| 收费 | 只有真正触发上游创建才收 `voice_create_cost_yuan`（默认 0.01 元） |
| 不删除 | 音色只增不减；数量没有硬上限，每次创建 0.01 元（超出免费额度后按量计费） |
| 超时 | 创建超时用 `prefix` 反查认领孤儿音色，避免重复扣费 |
| 模型绑定 | 音色绑定 `target_model`；换模型必须重建（`/rebuild` 会自动切到当前模型） |
| 失效 | 上游音色丢失时标记 `failed`，用落盘样本重建 |

合成时 `payload.voice_ref` 传 `bv_<id>`，服务端在主线程解析成上游 `voice_id` 后再并发合成。

## 并发

任务队列本身单 worker 串行；`audio_concurrency` / `image_concurrency` 分别限制
「同一条任务内同时在飞的请求数」。

- 语音默认 5，与豆包 Seed-Audio 的默认并发一致；超出需要向豆包购买并发包。
- 百炼单模型 RPM 180，5 并发远低于限流；超时受 `BAILIAN_WS_TIMEOUT_SECONDS` 控制。
- 图片默认 3，生图是重请求，过大容易触发上游限流。

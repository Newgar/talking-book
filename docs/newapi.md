# 接入 new-api（唯一需要你做的事）

整个平台已经跑通：设备码自动开户 → 建项目 → 生成大纲 → 生图 → 配音 → 导出 docx。
现在只差把 mock 换成真实模型。

## 0. 账户与令牌（自动）

- 首次启动按主板 + 系统盘序列号开户，无需注册登录；
- 每个用户有 16 位 `user_id`（形如 `xxxx-xxxx-xxxx-xxxx`），它同时是 new-api 令牌名称；
- 服务端会为每个用户自动创建/补建 new-api 令牌，取明文 key 后**只存服务端**，桌面端永远拿不到；
- 模型调用使用该用户的令牌，用量天然按用户归集；
- 结算优先读 new-api 的真实用量（`/api/log/`、`/api/log/stat`、`/api/status` 的 `quota_per_unit`），拿不到才按预扣额。

### 系统访问令牌（管理接口）

new-api v1.0.0-rc.41 起停用了旧版访问令牌，调用管理接口会返回
`ACCESS_TOKEN_LEGACY_RETIRED`。需要到 new-api「个人设置 → 安全设置 → 访问令牌」
重新生成一枚**系统访问令牌**（不是模型调用用的 API Key）。

拿到后在后台「系统设置 → 模型 → new-api 连接」填写：

- **地址**：new-api 网关地址，末尾不要带 `/v1`；
- **访问令牌**：上一步生成的系统访问令牌；
- **管理员 ID**：new-api 管理员的数字 ID，默认 `1`。

服务端调用管理接口（建用户令牌、查用量日志等）时会同时带：

```http
Authorization: Bearer <系统访问令牌>
New-Api-User: <管理员数字ID>
```

注意：`NEWAPI_KEY` 是**模型调用密钥**，不能当系统访问令牌使用；管理接口用的是
`NEWAPI_ADMIN_TOKEN`（或后台保存的值）。

## 1. 在 new-api 里准备三类渠道

| 用途 | new-api 需要的接口 | 说明 |
|---|---|---|
| 大纲 / 提示词 | `POST /v1/chat/completions` | 任意能稳定输出 JSON 的对话模型 |
| 生图 | `POST /v1/images/generations` 和 `POST /v1/images/edits` | 有参考图走 edits，没有走 generations |
| 配音 | `POST /v1/audio/speech` | 返回音频字节；`voice` 由角色库的 `voice_preset` 决定 |

此外还需要一枚**系统访问令牌**（new-api 管理员身份）用于建用户令牌、查日志，
环境变量写法为：

```ini
NEWAPI_ADMIN_TOKEN=你的-new-api-系统访问令牌
```

## 2. 配置

```powershell
cd E:\Media\点读书\program
copy server\.env.example server\.env
notepad server\.env
```

```ini
MOCK_PROVIDERS=0
# 可选：后台「系统设置 → 模型」优先，这里仅作环境变量兜底
NEWAPI_BASE_URL=http://127.0.0.1:3000
NEWAPI_KEY=sk-你的-token
# 可选：后台「系统设置 → 模型」优先，这里仅作环境变量兜底
NEWAPI_ADMIN_TOKEN=你的系统访问令牌
# 可选：new-api 管理员数字 ID（管理接口 New-Api-User）；后台设置优先，这里仅作兜底
NEWAPI_ADMIN_USER_ID=1
NEWAPI_TTS_MODEL=tts-1

# 计费换算（可选）
POINTS_PER_YUAN=100
NEWAPI_QUOTA_PER_UNIT=500000
NEWAPI_PRICE_PER_UNIT=1.0
INITIAL_POINTS=1000
```

- `NEWAPI_BASE_URL` **不要**带 `/v1`，代码会自己拼；
- 模型名必须和 new-api 里配置的模型名完全一致；
- `MOCK_PROVIDERS=1`（默认）时完全不联网，适合演示和测试。

### 在后台配置 new-api 与模型

启动后在后台「系统设置 → 模型」里填写：

- **new-api 地址**：new-api 网关地址，**不要**带 `/v1`，代码会自己拼；
- **访问令牌**：new-api 系统访问令牌（不是 `NEWAPI_KEY`），用于建用户令牌、查用量日志；只写不读，任何接口都不会回显；
- **管理员 ID**：new-api 管理员数字 ID，默认 `1`，用于管理接口的 `New-Api-User` 请求头；
- **文本模型 / 图片模型**：填 new-api 里实际的模型名，必须与价目表完全一致。

取值顺序为「数据库 → 环境变量 → 空」，后台保存的值优先，环境变量 `NEWAPI_BASE_URL`、`NEWAPI_ADMIN_TOKEN`、`NEWAPI_ADMIN_USER_ID` 仅作启动兜底。

- 文本模型与图片模型没有默认值，留空表示未配置；未配置时生成大纲、生图会直接报中文错误；
- 保存时会用当前/本次提交的地址调用 new-api 的 `GET /api/pricing`（免凭证）核对 `data[].model_name`，只有模型名发生变化才校验；
- 未配置地址会直接提示「未配置 new-api 地址」；名字在价目表里找不到会提示「new-api 中找不到模型：xxx」；
- 地址不对或 new-api 未启动会提示「无法连接 new-api 价目表接口：<地址>」；
- 校验在写库之前完成，失败时同一次请求里的其它设置也不会落库；保存成功后运行时立即生效。

### 用户令牌与额度

- 每个用户都有 16 位 `user_id`（`xxxx-xxxx-xxxx-xxxx`），new-api 令牌名称就是它；令牌 key 由 new-api 生成，只保存在 server 数据库（`users.newapi_token_key`），不下发客户端；
- 创建设备用户/后台用户时会立即尝试建令牌；失败只记日志、不影响开户，任务开始时再补建；
- 老版本的 `pb-{user.id}` 令牌会在下次任务时先按 `user_id` 搜索，找不到再回退找到旧令牌并**原地改名**，不重建；
- 积分每次变化（预扣/结算/退款/充值/管理员调整）后，都会按 `points_balance` 反算 `remain_quota` 并同步到令牌；失败只记日志，不阻塞本地积分，下次任务或积分变动会重试；
- 初始化额度按当前积分反算：`quota = ceil(points / points_per_yuan × NEWAPI_PRICE_PER_UNIT × quota_per_unit)`；`quota_per_unit` 优先取 `/api/status`，取不到时使用 `NEWAPI_QUOTA_PER_UNIT`。

### 成本与牌价

- **用户扣费按日志的 `quota`**，**上游成本只按 `/api/pricing` 的 `billing_expr` 牌价**，两者完全独立，成本与 quota 无关；
- 三种典型写法：
  - `fixed(1)`：按次 1 元/次；
  - `p * 2 + c * 8`：输入 2 元/百万 token、输出 8 元/百万 token；
  - `u("images_up_to_1_5k") * 0.12`：1K 图 0.12 元/张；
- 成本公式：
  - 按次：`cost_yuan = 请求次数 × 牌价`；单次调用就是一次请求，`fixed(1)` = 1 元/次；
  - 按 token：`cost_yuan = p / 1e6 × 输入牌价 + c / 1e6 × 输出牌价`；
  - cache 归一化：只有表达式显式引用 `cr` 时，才把 cache token 从 `p` 扣除；否则 `p` 用完整 prompt；
- 表达式含 `u(` 时按任务用量直接取结果，否则结果 ÷ `1e6`；图片会按请求 `size` 和是否有参考图填入 `images_up_to_1_5k` / `images_above_1_5k` / `input_images`；
- 牌价以美元标价，但本项目**直接当人民币 1:1 使用，不做汇率换算**；
- `/api/pricing` 缓存 60 秒；**无牌价或解析失败时成本记 0，不回退 quota**；
- `quota` 只用于用户扣积分和 `upstream_quota` 记录，**不参与成本**；
- 无 `billing_expr` 的旧模型按 `model_price`（按次）或 `model_ratio + completion_ratio`（按 token）计算。

## 3. 重启

```powershell
.\stop_dev.ps1
.\start_dev.ps1
```

启动后云端 `/api/v1/health` 里 `mock_providers` 会变成 `false`，说明已切到真实渠道。

## 4. 验证一张真图 + 一段真音

1. 打开 `http://127.0.0.1:5173`，用 `admin / admin123` 登录后台（环境变量可改）；
2. 桌面端首次启动已按硬件码自动开户，后台"用户"页可看到该设备账号；
3. 给账号充值积分（后台"用户"页 → 调整积分）；
4. 新建 3 页绘本，向导里点"生成故事大纲"，编辑器里点"整本生图""整本配音"；
5. 生成完成后导出 docx；"账户"页可看到积分变化、用量明细与钱包流水。

## 常见问题

| 现象 | 原因 |
|---|---|
| `云端模型服务返回错误（HTTP 401）` | `NEWAPI_KEY` 不对，或 new-api 里没有对应渠道 |
| 保存模型名时提示「new-api 中找不到模型」 | 名字与 new-api 价目表（`data[].model_name`）不一致 |
| `云端模型服务返回错误（HTTP 404）：<模型名>` | 地址或路径不对（例如地址里带了 `/v1`），或该模型名在 new-api 里不存在；地址、令牌、模型名都在后台「系统设置 → 模型」配置 |
| 「模型名称校验失败」/「无法连接 new-api 价目表接口：<地址>」 | 地址不对或 new-api 未启动；未配置地址时保存模型名会直接提示「未配置 new-api 地址」 |
| 生图失败，提示 edits 相关 | 渠道不支持 `images/edits`；没有参考图时应走 `generations` |
| 配音是英文口音 / 声音不对 | 在角色库把 `voice_preset` 设成该渠道支持的音色名 |
| `ACCESS_TOKEN_LEGACY_RETIRED` | 系统访问令牌是旧版或未重新生成；到 new-api「个人设置 → 安全设置 → 访问令牌」重新生成后填到后台 |
| 管理接口 HTTP 401，且提示 `New-Api-User` 相关 | 管理员 ID 不对；在后台「系统设置 → 模型」把管理员 ID 改成 new-api 管理员的数字 ID |
| 建令牌返回 HTTP 401 | 后台填的是 `NEWAPI_KEY`（模型调用密钥）而不是系统访问令牌 |
| 余额被扣但没产物 | 查 `server\data\tmp\<task_id>\` 与任务详情；失败会自动退款 |

## 备注

- 计费按任务单位：大纲=页数、生图=张数、配音=条数，单价在后台"价目表"里改；
- 图片/音频只做 24 小时中转，不落对象存储，下载后存到本地项目目录；
- 角色一致性靠"角色卡 + 提示词固定约束段"，与模型能力有关，接真模型后建议先跑一本 3 页的试效果。

# 接入 new-api（唯一需要你做的事）

整个平台已经跑通：设备码自动开户 → 建项目 → 生成大纲 → 生图 → 配音 → 导出 docx。
现在只差把 mock 换成真实模型。

## 0. 账户与令牌（自动）

- 首次启动按主板 + 系统盘序列号开户，无需注册登录；
- 服务端会为每个用户自动创建一个 new-api 令牌 `pb-{user_id}`，取明文 key 后**只存服务端**，桌面端永远拿不到；
- 模型调用使用该用户的令牌，用量天然按用户归集；
- 结算优先读 new-api 的真实用量（`/api/log/`、`/api/log/stat`、`/api/status` 的 `quota_per_unit`），拿不到才按预扣额。

## 1. 在 new-api 里准备三类渠道

| 用途 | new-api 需要的接口 | 说明 |
|---|---|---|
| 大纲 / 提示词 | `POST /v1/chat/completions` | 任意能稳定输出 JSON 的对话模型 |
| 生图 | `POST /v1/images/generations` 和 `POST /v1/images/edits` | 有参考图走 edits，没有走 generations |
| 配音 | `POST /v1/audio/speech` | 返回音频字节；`voice` 由角色库的 `voice_preset` 决定 |

此外还需要一个**管理令牌**（admin 角色）用于建用户令牌、查日志：

```ini
NEWAPI_ADMIN_TOKEN=你的-new-api-管理令牌
```

## 2. 配置

```powershell
cd E:\Media\点读书\program
copy server\.env.example server\.env
notepad server\.env
```

```ini
MOCK_PROVIDERS=0
NEWAPI_BASE_URL=http://127.0.0.1:3000
NEWAPI_KEY=sk-你的-token
NEWAPI_ADMIN_TOKEN=你的管理令牌
NEWAPI_CHAT_MODEL=gpt-4o-mini
NEWAPI_IMAGE_MODEL=gpt-image-1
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
| `HTTP 404` + 模型名 | `NEWAPI_*_MODEL` 与 new-api 上的模型名不一致 |
| 生图失败，提示 edits 相关 | 渠道不支持 `images/edits`；没有参考图时应走 `generations` |
| 配音是英文口音 / 声音不对 | 在角色库把 `voice_preset` 设成该渠道支持的音色名 |
| 余额被扣但没产物 | 查 `server\data\tmp\<task_id>\` 与任务详情；失败会自动退款 |

## 备注

- 计费按任务单位：大纲=页数、生图=张数、配音=条数，单价在后台"价目表"里改；
- 图片/音频只做 24 小时中转，不落对象存储，下载后存到本地项目目录；
- 角色一致性靠"角色卡 + 提示词固定约束段"，与模型能力有关，接真模型后建议先跑一本 3 页的试效果。

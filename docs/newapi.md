# 接入 new-api（唯一需要你做的事）

整个平台已经跑通：建项目 → 生成大纲 → 生图 → 配音 → 导出 docx。
现在只差把 mock 换成真实模型。

## 1. 在 new-api 里准备三类渠道

| 用途 | new-api 需要的接口 | 说明 |
|---|---|---|
| 大纲 / 提示词 | `POST /v1/chat/completions` | 任意能稳定输出 JSON 的对话模型 |
| 生图 | `POST /v1/images/generations` 和 `POST /v1/images/edits` | 有参考图走 edits，没有走 generations |
| 配音 | `POST /v1/audio/speech` | 返回音频字节；`voice` 由角色库的 `voice_preset` 决定 |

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
NEWAPI_CHAT_MODEL=gpt-4o-mini
NEWAPI_IMAGE_MODEL=gpt-image-1
NEWAPI_TTS_MODEL=tts-1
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

1. 打开 `http://127.0.0.1:5173`，注册的第一个账号就是管理员；
2. 给账号充值（后台"用户"页）；
3. 桌面端登录云端，新建 3 页绘本；
4. 向导里点"生成故事大纲"，进入编辑器后点"整本生图""整本配音"；
5. 生成完成后导出 docx。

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

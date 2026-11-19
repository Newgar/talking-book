# standalone（单用户本地服务）

`standalone` 是面向 `win_app` 的**单用户本地服务**：

- 数据接口与 `win_py` 完全一致（直接复用 `win_py` 的 projects / generation /
  characters / templates / export 路由与项目库、角色库、模板、docx 导出能力）；
- 不连接 `server`，没有账号、注册、积分、云端设置；
- 文本 / 图片 / 语音直接调用用户在本机配置的模型；
- 数据全部落在本机，`api_key` 用 Windows DPAPI 加密保存。

## 启动

```powershell
cd E:\Media\点读书\program\standalone
..\.venv\Scripts\python.exe -m standalone
# 默认监听 127.0.0.1:8766，可用 STANDALONE_PORT 或 --port 覆盖
..\.venv\Scripts\python.exe -m standalone --port 8766 --data-dir .\data
```

`python -m standalone --help` 可查看全部参数。

`data_dir` 默认 `<本目录>/data`，模板默认 `program/templates`，可用
`STANDALONE_DATA_DIR` / `STANDALONE_TEMPLATES` 覆盖。

## 复用 win_py

`standalone/paths.py` 在导入 `app.*` 之前把 `program/win_py` 插入 `sys.path`；
`standalone/app.py` 只 include 以下路由：

- `app.routers.projects` / `generation` / `characters`（含 `/styles`）/
  `templates` / `export`

账户、云端 tasks、云端 settings 路由**不会**注册。本地自行实现：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 公开健康检查 |
| GET | `/system/info` | `mode=local`、能力开关 |
| GET/PUT | `/settings` | 本地设置；`registered=true`、`points_balance=null`、`cloud_base_url=""` |
| GET/PUT | `/model-settings` | 文本 / 图片 / 语音模型配置（key 只回 `has_key`） |
| POST | `/model-settings/test` | `{"kind":"chat\|image\|tts"}` 轻量连通性测试 |

除 `/health` 外都需要请求头 `X-Local-Token`，token 首次启动自动生成在
`<data_dir>/local_token`。

## 模型配置

配置文件：`<data_dir>/model_settings.json`。

```json
{
  "chat":  {"base_url": "", "model": "", "timeout": 120, "has_key": false},
  "image": {"base_url": "", "model": "", "size": "1024x1024", "timeout": 120, "has_key": false},
  "tts":   {"provider": "bailian", "base_url": "", "model": "qwen-audio-3.1-tts-flash", "voice": "", "has_key": false},
  "concurrency": 4
}
```

- `api_key` 只在 PUT 时提交；落盘字段为 `api_key_enc`（DPAPI + Base64）；
- 传 `""` 或 `"****"` 表示保持原 key；
- 非 Windows / DPAPI 失败会返回中文错误；
- `base_url` 填到 `/v1` 或站点根都可，程序会正确拼 `/v1/chat/completions`
  与 `/v1/images/{edits,generations}`；
- TTS 走百炼 WebSocket，`base_url` 留空时用
  `wss://dashscope.aliyuncs.com/api-ws/v1/inference`。

## 本地任务

`win_py` 的生成链路通过 `cloud_client_factory` 拿到 `LocalClient`，
`LocalClient.create_task` 直接交给 `LocalTasks`（后台线程执行）。
按需求「不 include 云端 tasks 路由」，`standalone` **不注册** `win_py` 的
`/tasks` HTTP 路由；任务只通过下面的客户端接口使用：

- `create_task(task_type, payload)` → `{task_id, id}`
- `get_task(task_id)` → `{id,status,progress,assets:[{name,size,media_type}],error}`
- `get_asset(task_id, name)` → `(bytes, media_type)`

`win_py` 的生成任务轮询（`/jobs/*`、`/projects/{id}/generate/*`）照常可用。

- 图片任务：`pages[]`，字段 `number / image_prompt / size / character_refs /
  ref_image_b64`；资产名 `001.png` 起；
- 语音任务：`items[]` 或 `texts[]`；资产名 `001.wav` 起；
- 任务结束（含失败）后资源在内存保留 30 分钟；
- 本阶段**不计费、不扣余额**。

## 音色（下一阶段）

本阶段 `preview_voice` / `reroll_voice` 使用「模型配置」里的默认音色合成试音，
并用固定文本返回 `preview_audio_b64`；`sync_voices` 恒为 `{"synced":0}`。

**待办**：接入参考音频 enrollment（音色复刻 / 试音），代码中已在
`local_client.py` 与 `tasks.py` 标注 `enrollment` 位置。

## 测试

```powershell
cd E:\Media\点读书\program\standalone
..\.venv\Scripts\python.exe -m pytest tests -q
```

测试不联网：文本用 fake `ChatProvider`，图片 / 语音用 fake provider，
DPAPI 用例可在 Windows 上真实往返。

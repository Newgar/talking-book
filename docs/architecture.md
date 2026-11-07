# 架构

## 1. 分层

```
win_app（Electron 渲染层 / 主进程）
   │  HTTP + X-Local-Token（只连 win_py）
win_py（本地 Python sidecar）
   │  HTTPS + JWT（转发云端能力）
云端 API（FastAPI）── Admin（Vue3 + Element Plus）
   │  服务端 key，唯一模型出口
new-api（LLM / 图片）+ 百炼（音色 / TTS）
```

| 能力 | win_app | win_py | 云端 |
|---|---|---|---|
| 本地文件、docx 拼版、音频拼接 | 展示 | ✅ | ❌ |
| 调模型 | ❌ | ❌ 只转发 | ✅ |
| 积分扣减 | ❌ | ❌ | ✅ |
| 上游 key | ❌ | ❌ | ✅ |
| 模板文件 | 展示 | 本地缓存/渲染 | 仅元数据 |
| 大纲、提示词、音色内容 | 展示/编辑 | 落盘/转发 | 生成/校验 |

## 5. 硬边界

1. win_app 只和 win_py 通信，不直连云端、new-api、百炼、豆包。
2. 需要云端能力时由 win_py 转发；win_app 不保存云端地址和令牌。
3. new-api / 百炼 / 豆包 key 只存在于 server，不下发 win_app 或 win_py。
4. 计费只在 server 完成。

## 2. 为什么这样切

- 版式与音频处理是本项目的核心竞争力，且重依赖本地文件系统，放本地；
- 模型 key、计费、用户体系天然属于服务端，放云端；
- 本地只持 JWT，泄露一台机器不会泄露 key。

## 3. 数据流

1. 新建绘本：win_app 收集标题、页数、模板、角色和**插画风格** → win_py → 云端大纲。LLM 输出每页 `word_cn` / `word_en` / `character_ids`（1–3 个）/ `visual_description` / `image_prompt`（只写画面主体）/ `transcript_cn`；程序再把 `meta.art_style` 的画风、本页全部角色的外形一致性描述和固定约束注入，拼成最终 `image_prompt` 写回 `book.json`；
2. 编辑画面描述：保存 `visual_description` 不触发云端；只有点「重新生成提示词」时才调用 `POST /api/v1/books/page` 的 `mode=prompt`，让文本模型只重写该页主体句，画风、角色一致性和固定约束仍由程序拼接；
3. 单页重写/换页：`POST /api/v1/books/page` 支持 `mode=content`（换页，`specified` 按指定中文单词重写，`random` 换一个同主题单词）和 `mode=prompt`（只重写 `image_prompt`）。两种模式都按文本生成计费：提交时预扣、成功后按实际 token 结算、失败退款；`mode=prompt` 不改其它字段，也不会自动生图；
4. 确认后批量生图：win_py 按页 `character_ids` 读取最多 3 张角色形象图，随任务发 `character_refs`；豆包/Seedream 等支持多图参考的渠道直接传多图，GPT 等其它渠道把参考图合成一张带 1/2/3 序号的图再走 `images/edits`；渠道不支持或调用失败时回退合成图，完全没有参考图时降级为文生图。图片经云端 24h 中转缓存 → win_py 下载落盘；
5. 配音：朗读文本固定为「中文单词，英文单词，中文台词」，不再有英文台词；音色取本页 `character_ids` 的第一个角色（`voice_id`，旧角色回退 `voice_preset`），云端合成 → win_py 保存；
6. 新建绘本角色：win_app 三步（资料 → 形象 → 音色）；已有角色上传一张图即形象，原创角色生成多视角绘本角色参考表；角色图用于后续每页插图的参考，明确是儿童绘本角色而非真人或游戏角色设定；音色由云端生成并返回试音，win_py 落草稿，保存时复制进角色目录；整本生图会带角色形象图作为参考；
7. win_py 启动/角色增删时上报本机音色集合，云端据此清理未被绑定的孤儿音色；
8. 拼版：完全本地完成（docx 模板 + 图片），不联网。

## 4. 关键约束

- **图片/音频不上 OSS**：云端只做 24h 中转，取件即删；
- **账号一机一码**：`sha256(硬盘序列号 + 主板序列号 + 盐)`，只上送哈希；
- **用户令牌按 `user_id` 归集**：每个用户有 16 位 `user_id`（`xxxx-xxxx-xxxx-xxxx`），作为 new-api 令牌名；创建用户时预建令牌，积分变动后同步令牌额度；老 `pb-{id}` 令牌在下次任务时原地改名迁移；
- **编排无状态**：项目数据只在本地，云端每次拿完整上下文算完即返回；
- **模板本地化**：随安装包分发，书里锁定版本，升级不追溯。

## 5. 错误与重试

- 每个生成任务有幂等键 `task_id`，客户端重试不会重复扣费；
- 积分：`reserve → settle / refund`，流水只追加；
- 生图"重新生成"保留历史 `001_v1.png / v2 / v3`，由用户挑选采用。

## 6. 技术选型

| 层 | 选型 | 理由 |
|---|---|---|
| docx | lxml 直接操作 OOXML | python-docx 不支持浮动组合图形与裁剪线 |
| 图片 | Pillow | 尺寸校验、白页占位、字体度量 |
| 音频 | ffmpeg | 拼接、转码、时长 |
| 任务 | Redis + 轮询/SSE | 简单可控，不引 Celery |
| 打包 | PyInstaller + electron-builder | Windows 单机分发 |

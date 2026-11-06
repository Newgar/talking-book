# 角色音色生成与孤儿音色回收 实现计划

> **面向 AI 代理的工作者：** 必需子技能：executing-plans（本会话内联执行）。步骤使用复选框跟踪。

**目标：** 新建角色增加第 3 步音色生成（设计/复刻 + 试音 + 重抽），并回收未被角色绑定的云端音色。

**架构：** 云端提供同步的 `/voices/preview` 编排接口；win_py 只转发和落盘；win_app 只调 win_py。密钥只在 server，计费只在 server。

**技术栈：** React + FastAPI（win_py / server）+ 百炼 `qwen-audio-3.1-tts-flash`

**规格：** `docs/superpowers/specs/2026-11-06-character-voice-design.md`

## 全局约束

- `AGENTS.md` 第五节：win_app 只连 win_py；上游 key 不下发 win_app / win_py；计费只在 server。
- 先写测试并确认变红，再实现。
- 每完成一个任务跑对应测试；最后跑 `scripts/run_all_tests.py`。
- 百炼模型固定 `qwen-audio-3.1-tts-flash`。
- 标准试音文本由 server 持有，win_app / win_py 不重复定义。

---

### 任务 1：server 音色预览核心（设计 + 复刻 + 重抽）

**文件：**
- 修改 `server/app/providers/bailian_voices.py`
- 修改 `server/app/providers/bailian_tts.py`（`synthesize` 增加 keyword-only `seed`）
- 新增 `server/app/voice_preview.py`
- 测试 `server/tests/test_voice_preview.py`

- [ ] 步骤 1：测试
  - `test_design_voice_posts_voice_prompt_and_returns_preview`
  - `test_clone_preview_synthesizes_standard_text`
  - `test_reroll_reuses_voice_and_changes_seed`

- [ ] 步骤 2：实现
  - `bailian_voices.design_voice(db, user_id, voice_prompt, preview_text) -> (row, bytes)`
    - 随机 fingerprint、`prefix = "d" + base36(id)`、`voice_prompt` 落库
    - `create_voice` 带 `voice_prompt` + `preview_text` + `prefix` + `language_hints`
    - 读 `output.voice_id`、`output.preview_audio.data`
    - 轮询 `query_voice` 到 `OK`
  - `bailian_voices.delete_voice(voice_id)`（任务 3 用）
  - `bailian_tts.BailianTtsProvider.synthesize(..., seed=...)`，`seed` 非空时写入 `parameters.seed`
  - `voice_preview.PREVIEW_TEXT` / `SYSTEM_PROMPT` / `FALLBACK_PROMPT`
  - `voice_preview.build_voice_prompt(chat, name, traits) -> str`
  - `voice_preview.preview(db, user, name, traits, ref_audio) -> dict`
  - `voice_preview.reroll(db, user, voice_key) -> dict`

- [ ] 步骤 3：验证
  `python -m pytest server/tests/test_voice_preview.py -q`

---

### 任务 2：server 预览接口与计费

**文件：**
- 修改 `server/app/routers/voices.py`
- 测试 `server/tests/test_voice_preview_api.py`

- [ ] 步骤 1：测试
  - `test_preview_design_charges_voice_and_text`
  - `test_preview_clone_charges_voice_and_seconds`
  - `test_reroll_charges_only_synthesis`
  - `test_preview_rejects_short_text` / `test_preview_requires_login`

- [ ] 步骤 2：实现
  - `POST /api/v1/voices/preview` body `{name_cn, traits, ref_audio_b64?}`
  - `POST /api/v1/voices/{voice_key}/preview` body `{seed?}`
  - 预扣 = 建音色 + 试音估算 + 文本估算；成功按实际结算
  - 建音色成功但试音失败：只结算建音色，返回带 `voice_key` 的错误
  - 其它失败：全额退款
  - 响应不出现任何 key

- [ ] 步骤 3：验证
  `python -m pytest server/tests/test_voice_preview_api.py -q`

---

### 任务 3：server 绑定同步 + 孤儿回收

**文件：**
- 修改 `server/app/models.py`（`voice_prompt/bound/bound_at/deleted_at`）
- 修改 `server/app/db.py`（SQLite 迁移）
- 修改 `server/app/providers/bailian_voices.py`
- 修改 `server/app/routers/voices.py`（`/sync`）
- 新增 `server/app/voice_cleanup.py`
- 修改 `server/app/main.py`（每日任务）
- 修改 `server/app/config.py`
- 测试 `server/tests/test_voice_cleanup.py`

- [ ] 步骤 1：测试
  - `test_sync_replaces_bindings`
  - `test_cleanup_deletes_only_unbound_old_voices`
  - `test_cleanup_dry_run_keeps_voice`
  - `test_cleanup_soft_deletes_row`

- [ ] 步骤 2：实现
  - `sync_bindings(db, user_id, keys) -> dict`
  - `cleanup_orphans(db, dry_run) -> dict`
  - `run_voice_cleanup()` + lifespan 定时任务
  - 配置 `VOICE_CLEANUP_INTERVAL_SECONDS=86400`、`VOICE_CLEANUP_DRY_RUN=true`

- [ ] 步骤 3：验证
  `python -m pytest server/tests/test_voice_cleanup.py -q`

---

### 任务 4：win_py 转发 + 草稿 + 角色字段 + 同步

**文件：**
- 修改 `win_py/app/services/cloud.py`
- 修改 `win_py/app/services/library.py`
- 修改 `win_py/app/routers/characters.py`
- 修改 `win_py/app/models.py`
- 修改 `win_py/app/services/generation.py`（`_voice_for`）
- 测试 `win_py/tests/test_character_voice.py`

- [ ] 步骤 1：测试
  - `test_preview_proxy_saves_draft_audio`
  - `test_create_character_requires_voice`
  - `test_voice_for_prefers_voice_id`
  - `test_sync_posts_character_voice_ids`

- [ ] 步骤 2：实现
  - `CloudClient.preview_voice / reroll_voice / sync_voices`
  - `POST /characters/voice/preview`、`POST /characters/voice/reroll`
  - 草稿：`characters/_drafts/voice/<draft_id>.wav` + `.json`
  - `CharacterIn` 增加 `voice_id/voice_prompt/voice_preview/voice_seed`
  - 保存时复制试音到 `characters/<id>/voice/preview.wav` 并校验必填
  - `_voice_for`：`voice_id` > `voice_preset` > character_id
  - 启动 / 创建 / 删除后同步绑定；失败只记日志

- [ ] 步骤 3：验证
  `python -m pytest win_py/tests/test_character_voice.py -q`

---

### 任务 5：win_app 三步弹窗

**文件：**
- 修改 `win_app/src/renderer/components/CharacterDialog.tsx`
- 修改 `win_app/src/renderer/pages/Characters.tsx`
- 修改 `win_app/src/renderer/api/local.ts`
- 修改 `win_app/src/shared/types.ts`
- 测试 `win_app/src/renderer/lib/characterVoice.test.ts`

- [ ] 步骤 1：测试
  - `test_standard_preview_text_is_within_design_limit`
  - `test_step3_requires_voice_and_preview`
  - `test_ref_image_can_be_cleared`

- [ ] 步骤 2：实现
  - 3 步状态、第 3 步 UI、试音 `<audio>`、重抽
  - 参考图删除按钮
  - 移除遮罩关闭
  - 隐藏编辑入口
  - 类型与 API 透传

- [ ] 步骤 3：验证
  `cd win_app && npm test -- --run`

---

### 任务 6：文档与全量验证

- [ ] 更新 `docs/billing.md` / `docs/architecture.md`（三步流程、`/voices/preview`、绑定与清理）
- [ ] `python scripts/run_all_tests.py` 退出码 0
- [ ] `cd admin_web && npx vue-tsc --noEmit`
- [ ] Commit

---

## 自检

- 规格覆盖：UI（任务 5）、设计/复刻/重抽（任务 1/2）、绑定与回收（任务 3）、win_py（任务 4）、文档（任务 6）。
- 类型一致：`voice_key` 全链路都是 `bv_<id>`；server 返回 `preview_audio_b64`；win_py 返回 `audio_path`。
- 架构边界：所有新响应都不含 key；win_app 不直连 server。

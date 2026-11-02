# 开发计划

## 已定决策

| # | 决策 |
|---|---|
| 1 | docx 里的字不需要在 Word 里编辑 → 走「docx 模板替换」，文字保持矢量 |
| 2 | 页面上只放单词（`Elephant` / `大象`），整句只进配音 |
| 3 | 角色库全局共享，书里只存 `character_id` |
| 4 | 封面独立模板，一套版式可挂多个封面模板 |
| 5 | 页数 3–30 自由输入 |
| 6 | 重新生成 = 原提示词重发；历史版本保留，用户挑一张采用 |
| 7 | 先出大纲、人工确认文本，再批量生图 |
| 8 | 云端编排无状态，项目数据只在本地 |
| 9 | 图片/音频不上 OSS，云端 24h 中转 |
| 10 | 一账号绑定一台机器（硬盘 + 主板） |
| 11 | 模板放本地，随 Electron 版本更新 |

## 里程碑

### M0 docx 拼版导出（已完成）

- [x] 摸清 `final.docx` 结构：横向 A4 拼版，每张纸左右两页，封面单页
- [x] `core/docx_template.py`：从成品 docx 反推版式（无需占位符）
- [x] `core/docx_writer.py`：复制页、换图、换字、重编号、重打包
- [x] `core/text_fit.py`：自动缩放兜底
- [x] `scripts/export_docx.py`：CLI
- [x] `scripts/validate_docx.py`：结构自检（关系/ID/内容类型）
- [x] 与 `final.docx` 转 PDF 逐页比对：11 页全部 0.000% 结构差异
- [x] 适配新版模板 `final - 副本.docx`（单节 + 新裁剪辅助线）：同样 0.000%
- [x] 显式跳过模板里的空段落，并对多余原型 / 空段落给出提示
- [x] `scripts/extract_template.py`：清洗出 2 页干净模板（4.0 MB → 2.0 MB）
- [x] 单元测试 6 条（偶数页 / 奇数页补白 / 长单词 / 清洗结构 / 渲染一致 / 告警）
- [x] 样式可配：边框颜色/线型/线宽 + 中英文字体字号 + 字间距 + 行间距
- [x] 套用相同样式为像素级 no-op（11 页 0.000% 差异）；改样式实测生效
- [x] 单元测试 16 条全绿

**已知环境问题**：本机 Word COM 在连续自动化后卡死（连原始 `final.docx` 都返回
`RPC_E_CALL_REJECTED`），所以 PDF 比对改用 WPS COM 完成。Word 打开验证待人工确认。

**验收**：页数、页面尺寸、图片裁切、裁剪线位置一致；文字逐字配色保留；
Word/WPS 打开无修复提示（WPS 已验证，Word 待人工）。

### M1 本地流水线

- 生图 / 配音 / 重画 / 历史版本，先直连 key
- `book.json` v2 + 旧 `content.json` 迁移
- 角色库 CRUD（参考图、参考音色、voice_id 缓存）

### M2 云端 API

- 用户/JWT/机器码绑定
- 积分：预扣/结算/退款/流水
- 任务队列 + 24h 中转缓存
- new-api 接入（唯一出口）
- 本地改为走云端

### M3 Admin

- 用户、积分充值、价目表、任务审计、模板元数据

### M4 Electron 界面

- 绘本列表 / 新建向导 / 页编辑器 / 角色库 / 任务中心 / 设置

### M5 收尾

- 多版式、点读映射导出、安装包与自动更新

## Phase 2 平台 MVP（已完成）

计划：`docs/superpowers/plans/2026-11-02-platform-mvp.md`

| 任务 | 交付 | 验证 |
|---|---|---|
| T0 契约 | `shared/schema/*.json`（book/template/style） | 24 tests |
| T1 云端 | `server/`：JWT+机码绑定、积分三段式、任务队列、24h 中转、new-api provider | 21 tests |
| T2 本地 | `win_py/app`：项目库、角色库、模板、导出、云端客户端 | 30 tests（含 M0 16 条） |
| T3 后台 | `admin_web/`：登录、用户、积分、价目、模板 | 9 tests + build |
| T4 桌面 | `win_app/`：Electron 壳 + sidecar + 5 个界面 | 15 tests + tsc + build |
| T5 集成 | `scripts/integration_test.py` | 8/8，6 秒，无外网 |

一键验证：

```powershell
python scripts/run_all_tests.py     # 5 个模块分开跑（同名 app 包不能同进程）
python scripts/integration_test.py  # 端到端 8 项
```

## Phase 2 关键决策（Ruling）

- **首个注册用户自动成为管理员**（`765740b`）：否则 `admin_web` 无账号可用。代价：若部署时先被陌生人注册，需手动清库。
- **`server/app` 与 `win_py/app` 同名包**：同一 pytest 进程会互相覆盖，改为分进程运行（`scripts/run_all_tests.py`）。代价：失去单次全量收集。
- **`book.json` 最少 3 页**（schema 约束）：集成测试用 3 页项目验证。
- **桌面端测试跳过 Electron 二进制下载**（`ELECTRON_SKIP_BINARY_DOWNLOAD=1`）：CI 可跑，但窗口/协议未实机联调。

## 待办提醒

- `program` 建议 `git init`（`output/`、`*.docx`、`*.mp3` 已忽略）
- 模板升级时用 `template_version` 锁住老书
- 生图接口基本不支持 seed，一致性靠「参考图 + 角色卡 + 固定风格串」

## Phase 3 生成链路（已完成）

目标：**除接入 new-api 与配置模型名外，全流程可用**。

| 步骤 | 契约 | 状态 |
|---|---|---|
| 大纲 | `POST /projects/{id}/generate/outline` → 写 `book.json` | ✅ |
| 生图 | `POST /projects/{id}/generate/images` → 云端 image 任务 → 落 `pages/NNN.png` | ✅ |
| 配音 | `POST /projects/{id}/generate/audio` → 云端 tts 任务 → 落 `audio/NNN.wav` | ✅ |
| 进度 | `GET /jobs/{id}` → status/progress/pages_done | ✅ |
| 角色参考图 | `POST /characters/{id}/ref` | ✅ |
| 界面 | 向导生成大纲、编辑器单页/整本生成、角色参考图上传 | ✅ |
| 云端 | tts `items:[{number,text,voice}]`、image `size` | ✅ |
| 真实模式 | `server\.env` + `MOCK_PROVIDERS=0`，见 `docs/newapi.md` | ✅ |

验收：集成测试 14 步全绿（建项目→大纲→生图→配音→导出），mock 模式下约 10 秒。
接真模型只需改 `server\.env` 里的 `NEWAPI_*`。

## Phase 4 ???? + ?????????

?? `F:/project/LocalMiniDrama-main/miniDramaApp`???? new-api ?? + ?????? + ????

### ??
- ????/?????????????
  - ??????? + ?????? ? `sha256` ? `POST /device/register` ? ??????????? `session.json` ?? device_id?
  - ?????????????? ? `POST /device/token` ? JWT?
  - `GET /userinfo` ??????????
- ?????? `POST /admin/login`???????????

### ??
- ?????? new-api ???`pb-{user_id}`?????????? key?key ??????
- ??????? key?????? key???????????
- ????? new-api ????? quota?`/api/log/`?`/api/log/stat`?`/api/status` ? `quota_per_unit`???????????
- ????
  - `wallet_txns`?recharge / consume / adjust?? points_after?
  - `ai_usage_ledger`?task_id?modality?model?qty?points?upstream_quota?tokens?request_id?
- ???`GET /usage`?`GET /wallet/ledger`??? `/admin/usage|wallet|usage/stats`?

### ??
`POINTS_PER_YUAN=100`?`NEWAPI_QUOTA_PER_UNIT=500000`?`INITIAL_POINTS=1000`?`NEWAPI_ADMIN_TOKEN`?

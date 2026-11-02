# 平台化 MVP 实现计划（server / admin_web / win_app / win_py M1）

> **面向 AI 代理的工作者：** 必需子技能：使用 subagent-driven-development 逐任务实现此计划。
> 步骤使用复选框（`- [ ]`）跟踪。每个任务结束必须跑通本任务的测试命令。

**目标：** 在 M0（docx 拼版）之上，把点读书做成"云端计费 + 本地生产"的平台：云端管用户/积分/编排/模型出口，本地管文件/排版/音频，后台可运营。

**架构：** 三层——桌面端（Electron + 本地 FastAPI sidecar）→ 云端 FastAPI（JWT / 积分账本 / 任务 / new-api 出口）→ Admin（Vue3）。本地只持 JWT，不持模型 key；图片音频走云端 24h 中转缓存，不落对象存储。

**技术栈：** Python 3.14 + FastAPI + SQLAlchemy + SQLite（生产可切 MySQL）+ pytest；Vue3 + Element Plus + Vite + Vitest；Electron + React + TS + Vite；JSON Schema 作为跨端契约。

**规格：** `docs/architecture.md`、`docs/plan.md`、`docs/templates.md`（M0 已实现部分以代码为准）。

## 全局约束

- 模型 key 只允许出现在 `server/`；`win_py`、`win_app`、`admin_web` 代码中不得出现 `sk-`（CI 用 grep 断言）。
- 云端编排**无状态**：项目数据只在本地，云端收完整上下文、算完即返回，不落库。
- 积分三段式：`reserve → settle / refund`；流水只追加；同一 `task_id` 幂等。
- 图片/音频不落 OSS：云端只做 24 小时中转缓存（`data/tmp/<task_id>/`），过期清理。
- 一账号一机：`machine_hash = sha256(硬盘序列号 + 主板序列号 + salt)`，只上送哈希。
- `book.json` 必带 `schema_version`；模板带 `template_id + version + sha256`。
- 默认开发模式：SQLite + `MOCK_PROVIDERS=1`（不联网、可测试）；生产用环境变量切换。
- 前端只在 `win_app/`、`admin_web/` 内；不得改动 `win_py/core/docx_*.py` 的既有行为（M0 有 16 条测试守着）。
- 所有 Python 包导入路径以各自目录为根（`server/app/...`、`win_py/core/...`）。

## 审查重点（Review Focus）

1. 积分并发与失败：两个任务同时扣费不得出现负余额；失败必须全额退回；重试不得重复扣费。
2. 机器码换机：同一账号第二台机器登录必须被拒绝（409），且错误信息不泄露哈希。
3. 上传/下载体积：20 张图并发下载不得整包进内存；单文件 > 20MB 要拒绝并给中文错误。
4. 路径穿越：`book.json` 里的 `image`/`audio` 相对路径不得逃出项目目录（`..`、绝对路径）。
5. 离线/未登录：云端不可达时本地必须能打开已有项目并导出 docx，不能白屏或崩。

---

## 依赖图与编写顺序

```
T0 契约（shared/）──┬── T1 server（含 new-api provider / 积分 / 任务）
                     ├── T2 win_py M1（项目库 / 角色库 / 本地 API / 导出）
                     └── T3 admin_web（消费 T1 的 /admin/* 契约）
                                   T2 + T1 ── T4 win_app（Electron 壳 + 三个主界面）
                                                  T5 整体集成测试（server + win_py + 导出）
```

- **T0 必须先做**（其余任务读它的 JSON Schema）。
- **T1 / T2 / T3 可并行**（契约已固定，互不写同一文件）。
- **T4 依赖 T1+T2**（要调两边的真实接口）。
- **T5 最后**，跑端到端。

---

### 任务 0：跨端契约 `shared/`

**文件：**
- 创建：`shared/schema/book.schema.json`、`shared/schema/template.schema.json`、`shared/schema/style.schema.json`
- 创建：`shared/README.md`
- 测试：`shared/tests/test_schemas.py`

- [ ] **步骤 1：写失败测试** —— 用 `jsonschema` 校验三份 schema 本身合法，并校验一组样例数据（合法/非法各一）。
- [ ] **步骤 2：运行确认失败** —— `python -m pytest shared/tests -q`，预期 `FileNotFoundError`。
- [ ] **步骤 3：实现三份 schema**

  `book.schema.json` 顶层：
  ```json
  { "schema_version": 2,
    "meta": { "id": "uuid", "title_cn": "", "title_en": "", "page_count": 20,
              "template_id": "peppa-zoo", "template_version": 1,
              "style_id": "default", "created_at": "ISO8601" },
    "style": { "border": {...}, "page": {...}, "cover": {...} },
    "characters": [ { "id": "peppa", "name_cn": "佩奇", "name_en": "Peppa" } ],
    "pages": [ { "number": 1, "character_id": "peppa",
                 "animal_cn": "大象", "animal_en": "Elephant",
                 "visual_description": "", "image_prompt": "",
                 "transcript_cn": "", "transcript_en": "",
                 "image": "pages/001.png", "audio": "audio/001.mp3",
                 "status": { "script": "done", "image": "done", "audio": "pending" } } ] }
  ```
  约束：`page_count` 3–30；`number` 从 1 连续；`image`/`audio` 必须是项目内相对路径（禁止 `..` 与绝对路径）。

  `template.schema.json`：`{ id, name, version, sha256, page_template, cover_templates[], style_id }`。
  `style.schema.json`：与 `templates/peppa-zoo/style.json` 同构（border + page/cover × en/cn，含 `letter_spacing_pt`、`line_spacing`）。

- [ ] **步骤 4：运行通过** —— `python -m pytest shared/tests -q` 全绿。
- [ ] **步骤 5：Commit** —— `feat(shared): book/template/style json schemas`

**验收：** 三份 schema 能被 `jsonschema.Draft202012Validator.check_schema` 接受；非法样例（缺 `schema_version`、绝对路径图片、page_count=2）被拒绝。

---

### 任务 1：云端 API `server/`

**文件：**
- 创建：`server/app/{main,config,db,models,security}.py`
- 创建：`server/app/routers/{auth,me,tasks,credits,books,admin}.py`
- 创建：`server/app/billing/credits.py`、`server/app/providers/{base,mock,newapi}.py`
- 创建：`server/app/tasks/{queue,store}.py`、`server/app/orchestrator/{outline,prompt}.py`
- 测试：`server/tests/*.py`、`server/requirements.txt`、`server/pytest.ini`

- [ ] **步骤 1：失败测试**（每个路由一条最小用例，用 `TestClient` + 临时 SQLite）

  | 用例 | 断言 |
  |---|---|
  | `test_register_login` | 注册返回 token；登录返回同一 user id |
  | `test_machine_binding` | 同账号不同 `machine_code` 登录 → 409 |
  | `test_credits_reserve_settle` | 余额 100，任务预扣 30 → 70；完成后结算实际 20 → 退回 10；流水 3 条 |
  | `test_credits_insufficient` | 余额 10 建 30 的任务 → 402，余额不变 |
  | `test_task_idempotent` | 同 `task_id` 重复结算只记一次 |
  | `test_outline_mock` | `MOCK_PROVIDERS=1` 时大纲返回 `page_count` 页、字段齐全 |
  | `test_asset_cache_ttl` | 写入的临时资源超过 TTL 后被清理 |
  | `test_admin_requires_role` | 普通用户访问 `/admin/*` → 403 |

- [ ] **步骤 2：确认失败** —— `python -m pytest server/tests -q`。
- [ ] **步骤 3：实现**

  - `config.py`：`DATABASE_URL`（默认 `sqlite:///./data/app.db`）、`JWT_SECRET`、`MOCK_PROVIDERS`（默认 1）、`NEWAPI_BASE_URL`、`NEWAPI_KEY`、`ASSET_TTL_HOURS=24`、`MACHINE_SALT`。
  - `models.py`：`User(id,email,password_hash,role,balance,machine_hash,created_at)`、`CreditLedger(id,user_id,task_id,kind,amount,balance_after,reason,created_at)`、`Task(id,user_id,type,status,progress,payload_json,result_json,error,reserved,settled,created_at,updated_at)`、`Price(id,kind,unit,unit_price,active)`、`TemplateMeta(id,name,version,sha256,kind,active)`。
  - `billing/credits.py`：`reserve(user, amount, task_id)`、`settle(user, task_id, actual)`、`refund(user, task_id)`，全部在事务内 `SELECT ... FOR UPDATE`（SQLite 用 `BEGIN IMMEDIATE`），余额不得为负，`task_id` 唯一索引保证幂等。
  - `providers/base.py`：`ChatProvider.complete(messages) -> str`、`ImageProvider.edit(image, prompt, size) -> bytes`、`TtsProvider.synthesize(text, voice_ref) -> bytes`。
  - `providers/mock.py`：确定性输出（大纲返回合法 JSON；图片返回一张 64×64 白色 PNG；TTS 返回 1 秒静音 WAV）。
  - `providers/newapi.py`：`httpx` 调 `{base}/v1/chat/completions`、`/v1/images/edits`、`/v1/audio/speech`，超时 120s，非 2xx 抛 `ProviderError(message)`。
  - `orchestrator/outline.py`：输入 `{theme, page_count, characters[], style}`，输出符合 `book.schema.json` 的 `pages[]`（提示词里强制 JSON、去重动作、白底+禁止文字+特征隔离）。
  - `orchestrator/prompt.py`：`rebuild_prompt(page, style, character)` —— 固定约束段由程序拼接，LLM 只产出主体句。
  - `routers/*`：接口按下表（全部 `/api/v1` 前缀，除 register/login 外都要 Bearer）。

  | 方法 | 路径 | 说明 |
  |---|---|---|
  | POST | `/auth/register` | `{email,password}` → `{token,user}` |
  | POST | `/auth/login` | `{email,password,machine_code}` → `{token,user}`；首登绑定，换机 409 |
  | GET | `/me` | 用户 + 余额 |
  | GET | `/prices` | 价目表 |
  | POST | `/books/outline` | 同步生成大纲（内部走 task 计费） |
  | POST | `/books/prompt` | 单页提示词重算 |
  | POST | `/tasks` | `{type,payload}` → `{task_id,reserved}` |
  | GET | `/tasks/{id}` | 状态 + 结果摘要 |
  | GET | `/tasks/{id}/assets/{name}` | 流式返回二进制（`StreamingResponse`） |
  | POST | `/tasks/{id}/cancel` | 取消并退款 |
  | GET | `/credits/ledger` | 最近 50 条流水 |
  | GET/POST | `/admin/users`、`/admin/users/{id}/credits`、`/admin/prices`、`/admin/templates`、`/admin/ledger` | 需 `role=admin` |

  - `tasks/queue.py`：`asyncio` 后台任务（`BackgroundTasks` 或 `asyncio.create_task`），状态机 `pending → running → done|failed|cancelled`，进度 0-100。
  - `tasks/store.py`：临时资源 `data/tmp/{task_id}/`，`cleanup_expired(hours)` 启动时执行 + 每小时一次。

- [ ] **步骤 4：运行通过** —— `python -m pytest server/tests -q` 全绿（≥ 8 条）。
- [ ] **步骤 5：Commit** —— `feat(server): auth, credits, tasks, orchestrator, new-api providers`

**验收：** `uvicorn app.main:app` 可启动；`/docs` 可访问；上述用例全绿；`grep -r "sk-" server/app` 只在 config 读取处出现变量名。

---

### 任务 2：本地后端 `win_py` M1

**文件：**
- 创建：`win_py/app/main.py`、`win_py/app/routers/{projects,characters,templates,export,tasks,settings}.py`
- 创建：`win_py/app/services/{store,library,cloud,render}.py`
- 创建：`win_py/app/models.py`（pydantic，读 `shared/schema/book.schema.json`）
- 测试：`win_py/tests/test_projects.py`、`test_characters.py`、`test_export_api.py`、`test_migrate.py`

- [ ] **步骤 1：失败测试**

  | 用例 | 断言 |
  |---|---|
  | `test_create_project` | 创建后磁盘出现 `books/<id>/book.json`，符合 schema v2 |
  | `test_migrate_v1` | 旧 `content.json` 迁移成 v2，页数/台词一致 |
  | `test_path_traversal_rejected` | `image: "../../etc/passwd"` → 400 |
  | `test_character_crud` | 建/查/改/删 + 参考音频保存到 `characters/<id>/voice/` |
  | `test_export_via_api` | 用模板导出 docx，返回真实路径且 `validate_docx` 通过 |
  | `test_offline_export` | 云端不可达时导出仍成功（不调云） |
  | `test_local_token_required` | 缺 `X-Local-Token` → 401 |

- [ ] **步骤 2：确认失败** —— `python -m pytest win_py/tests -q`。
- [ ] **步骤 3：实现**

  - `main.py`：FastAPI，绑定 `127.0.0.1`，端口 `WINPY_PORT`（默认 8765）；启动时生成/读取本地 token（`data/local_token`），所有路由依赖 `X-Local-Token`。
  - `services/store.py`：`LibraryStore(root)` —— 项目 CRUD、`book.json` 读写、原子写（临时文件 + `os.replace`）、路径校验（`resolve()` 必须在项目根内）。
  - `services/library.py`：角色库 CRUD（`characters/<id>/character.json` + `ref/` + `voice/`）。
  - `services/cloud.py`：`CloudClient(base_url, token)` 用 `httpx` 调 T1 接口；超时/错误转中文 `CloudError`。
  - `services/render.py`：包一层现有 `core.docx_writer.render`，输入 `book.json` + 图片目录 + 模板 + 样式，输出 docx；**不得修改 M0 core 的行为**。
  - 路由：

  | 方法 | 路径 | 说明 |
  |---|---|---|
  | GET/POST | `/projects` | 列表 / 新建（`title_cn,title_en,page_count`） |
  | GET/PUT/DELETE | `/projects/{id}` | 详情 / 更新元数据 / 删除 |
  | PUT | `/projects/{id}/pages/{n}` | 改单页字段（描述/台词/动物） |
  | POST | `/projects/{id}/import` | 迁移旧 `content.json` |
  | POST | `/projects/{id}/export` | 导出 docx，返回 `{path,pages}` |
  | GET/POST/PUT/DELETE | `/characters`、`/characters/{id}` | 角色库 |
  | POST | `/characters/{id}/voice` | 上传参考音频（≤20MB，mp3/wav） |
  | GET | `/templates` | 扫描 `templates/*/template*.docx` + `style.json` |
  | POST | `/cloud/login` | 代理登录，token 存本地 `data/session.json` |
  | GET | `/settings`、`PUT /settings` | 云地址、并发、默认模板 |

- [ ] **步骤 4：运行通过** —— `python -m pytest win_py/tests -q`（含既有 16 条 docx 测试）。
- [ ] **步骤 5：Commit** —— `feat(win_py): local api, book store, character library, cloud client`

**验收：** `python -m uvicorn app.main:app --app-dir win_py --port 8765` 可启动；上述用例全绿；旧 `content.json` 可一键迁移。

---

### 任务 3：Admin 后台 `admin_web/`

**文件：**
- 创建：`admin_web/package.json`、`vite.config.ts`、`tsconfig.json`、`index.html`
- 创建：`admin_web/src/{main.ts,App.vue,router.ts,api/client.ts,stores/auth.ts}`
- 创建：`admin_web/src/views/{Login,Users,Credits,Prices,Templates}.vue`
- 测试：`admin_web/src/api/client.test.ts`、`admin_web/src/stores/auth.test.ts`、`admin_web/vitest.config.ts`

- [ ] **步骤 1：失败测试** —— `client.test.ts` 用 `vi.fn()` 模拟 fetch，断言：自动带 Bearer、401 跳登录、错误转中文；`auth.test.ts` 断言 token 持久化到 localStorage。
- [ ] **步骤 2：确认失败** —— `npm test -- --run`。
- [ ] **步骤 3：实现** —— Vue3 + Element Plus + Pinia + Vue Router；页面：登录、用户列表（改余额）、积分流水、价目表、模板列表；`VITE_API_BASE` 默认 `http://127.0.0.1:8000/api/v1`。
- [ ] **步骤 4：验证** —— `npm test -- --run` 通过；`npm run build` 成功（产物在 `dist/`）。
- [ ] **步骤 5：Commit** —— `feat(admin): vue3 element-plus admin mvp`

**验收：** 单测全绿、构建成功、`grep -r "sk-" src` 为空。

---

### 任务 4：桌面端 `win_app/`

**文件：**
- 创建：`win_app/package.json`、`electron.vite.config.ts`、`tsconfig.json`
- 创建：`win_app/src/main/{index.ts,sidecar.ts,ipc.ts}`
- 创建：`win_app/src/preload/index.ts`
- 创建：`win_app/src/renderer/{index.html,main.tsx,App.tsx,router.tsx}`
- 创建：`win_app/src/renderer/pages/{Books,Wizard,Editor,Characters,Settings}.tsx`
- 创建：`win_app/src/renderer/api/{local.ts,cloud.ts}`
- 测试：`win_app/src/renderer/api/local.test.ts`、`win_app/src/main/sidecar.test.ts`

- [ ] **步骤 1：失败测试** —— `local.test.ts` 断言请求带 `X-Local-Token`；`sidecar.test.ts` 断言端口/健康检查/退出清理逻辑（注入假 spawn）。
- [ ] **步骤 2：确认失败** —— `npm test -- --run`。
- [ ] **步骤 3：实现**

  - `main/sidecar.ts`：开发模式连 `http://127.0.0.1:8765`；生产模式 `spawn` 打包好的 `win_py.exe`，随机空闲端口，`stdout` 里读 token，退出时 kill。
  - `preload`：`window.api = { local: {...}, cloud: {...}, onProgress(cb) }`，`contextIsolation: true`。
  - 渲染层页面：绘本列表（卡片+进度）、新建向导（主题/页数/角色/模板）、编辑器（页网格：图/文/音、单页重跑、改描述）、角色库、设置。
  - 无后端时显示中文空态，不白屏。
  - 安装依赖时设置 `ELECTRON_SKIP_BINARY_DOWNLOAD=1`（CI 与本地测试不需要真实二进制）。

- [ ] **步骤 4：验证** —— `npm test -- --run` 通过；`npx tsc --noEmit` 通过；`npm run build` 成功。
- [ ] **步骤 5：Commit** —— `feat(win_app): electron shell, sidecar manager, main screens`

**验收：** 单测 + 类型检查 + 构建全绿；渲染层无 `sk-`；`window.api` 只有白名单方法。

---

### 任务 5：整体集成测试

**文件：**
- 创建：`scripts/integration_test.py`
- 创建：`scripts/fixtures/`（2 页样例 + 1 张角色参考图 + 1 段 1 秒静音 wav）

- [ ] **步骤 1：写测试** —— 脚本流程：
  1. 临时目录启动 server（`MOCK_PROVIDERS=1`，SQLite 临时库），TestClient 亦可；
  2. 注册 → 登录（带 machine_code）→ 查余额；
  3. 调 `/books/outline` 生成 4 页大纲 → 断言 schema 合法、动作不重复；
  4. 建 `image` 任务（mock）→ 轮询到 done → 流式下载资源 → 断言 PNG 头；
  5. 建 `tts` 任务 → 下载 → 断言 WAV 头；
  6. 用同账号跑完整流程后核对积分流水（预扣/结算各一条）；
  7. 启动 win_py（临时根目录）→ 创建项目 → 写入大纲 → 调用 `/projects/{id}/export`（用 `templates/peppa-zoo/template_clean.docx` + fixtures 图）→ `validate_docx` 通过；
  8. 换机登录断言 409；余额不足断言 402。
- [ ] **步骤 2：确认失败**（脚本先跑，报未实现）→ **步骤 3：补齐 glue 代码**。
- [ ] **步骤 4：运行** —— `python scripts/integration_test.py`，输出 8 个 `[OK]` 且退出码 0。
- [ ] **步骤 5：Commit** —— `test: end-to-end integration across server and win_py`

**验收：** 一条命令跑完，≤ 60 秒，无网络依赖。

---

## 提交与验收

- 每个任务一个 commit，message 用 `feat(scope): ...` / `test: ...`。
- 每个任务完成后由控制者亲自跑该任务的测试命令，输出贴进账本。
- 全部任务完成后跑：`python -m pytest shared/tests server/tests win_py/tests -q` + `python scripts/integration_test.py` + `npm test --prefix admin_web -- --run` + `npm test --prefix win_app -- --run`。

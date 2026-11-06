# 点读书工坊（Picture Book Workshop）

把「主题 → 故事 → 生图 → 配音 → 拼版 docx」这条手工流水线做成桌面软件。

## 目录

| 目录 | 作用 | 技术栈 |
|---|---|---|
| `win_app/` | 桌面客户端 | Electron + React + TypeScript |
| `win_py/` | 本地后端（sidecar） | Python 3.12+ / FastAPI |
| `server/` | 云端 API | FastAPI + MySQL + Redis |
| `admin_web/` | 运营后台 | Vue3 + Element Plus |
| `shared/` | 跨端契约（schema / openapi） | JSON Schema |
| `docs/` | 架构、计划、模板约定 | Markdown |

## M0 已可用：docx 拼版导出

```powershell
cd E:\Media\点读书\program
pip install -r win_py\requirements.txt

python win_py\scripts\export_docx.py `
  --content "E:\Media\点读书\佩奇一家去动物园\content.json" `
  --images  "E:\Media\点读书\佩奇一家去动物园\无字图" `
  --template "templates\peppa-zoo\template.docx" `
  --out     "E:\Media\点读书\program\output\final_newtpl.docx"
```

自检与测试：

```powershell
python win_py\scripts\validate_docx.py output\final_newtpl.docx
python -m unittest discover -s win_py\tests -v
```

模板清洗（把手动编辑过的成品洗成干净模板）：

```powershell
python win_py\scripts\extract_template.py --src "...\final - 副本.docx" --out "templates\peppa-zoo\template_clean.docx"
```

样式（边框颜色/线型/线宽、中英文字体/字号/字距/行距）：

```powershell
python win_py\scripts\export_docx.py ... --style "templates\peppa-zoo\style.json"
# 或临时覆盖
python win_py\scripts\export_docx.py ... --border-color "#C00000" --border-dash dash `
  --font-cn "微软雅黑" --spacing-cn 1 --line-cn 1.4
```

已验证两套模板（旧 `final.docx` / 新 `final - 副本.docx`）都能生成 11 页，与各自原件转 PDF 逐页比对均为 **0.000% 结构差异**。当前默认模板：`templates\peppa-zoo\template.docx`，清洗版：`template_clean.docx`。

## 平台 MVP 快速开始

**两个脚本搞定**

```powershell
.\install.ps1     # 首次：创建 .venv + 装 Python/npm 依赖 + Electron 运行时
.\start_dev.ps1   # 启动全部：云端 + 本地后端 + 运营后台 + 桌面端
.\stop_dev.ps1    # 停止全部
```

- Python 依赖装在仓库根的 **`.venv`**，不污染全局环境；`start_dev.ps1` 会自动用 `.venv\Scripts\python.exe`
- 云端 / 本地后端各自开一个**独立 PowerShell 窗口**，实时看日志；关掉窗口即停服务
- 运营后台 / 桌面端的日志在 `.run\logs\*.out.log`
- 跑测试也走 venv：`.\.venv\Scripts\python scripts\run_all_tests.py`

**账户与计费**

- 无需注册登录：首次启动读取主板 + 系统盘序列号，生成设备码并自动开户（服务端赠 `INITIAL_POINTS`，默认 1000）
- 之后每次启动重读真实硬件码，换取 JWT；本地 `win_py\data\session.json` 备份设备码
- 后端为每个用户创建并绑定独立的 new-api 令牌（`pb-{user_id}`），模型调用走该令牌，用量可归集
- 双账本：钱包流水（`/wallet/ledger`）+ AI 用量明细（`/usage`）；桌面端"账户"页可查看
- 运营后台：`http://127.0.0.1:5173`，默认账号 `admin` / `admin123`（环境变量 `ADMIN_USERNAME`/`ADMIN_PASSWORD`）

**接入真实模型**：默认走 mock（不联网）。复制 `server\.env.example` 为 `server\.env`，填 `NEWAPI_*`（含 `NEWAPI_ADMIN_TOKEN`）并设 `MOCK_PROVIDERS=0`，重启即可；也可以启动后在后台「系统设置 → 模型」填写 new-api 地址、访问令牌、文本/图片模型。详见 `docs\newapi.md`。

- 云端 `http://127.0.0.1:18080/docs`（默认 SQLite + mock 模型，不联网）
- 本地后端 `http://127.0.0.1:8765`（token 在 `win_py\data\local_token`）
- 运营后台 `http://127.0.0.1:5173`（首个注册账号自动成为管理员）
- 桌面端未安装 Electron 时会自动跳过并提示
- 端口被占用会直接报错；重复运行 `start_dev.ps1` 会先停上一次
- 为什么是 18080：本机 8000 落在 Windows 保留端口区间，绑不上

**手动启动（可选）**

```powershell
python -m uvicorn app.main:app --app-dir server --port 18080
python -m uvicorn app.main:app --app-dir win_py --port 8765
npm --prefix admin_web run dev
npm --prefix win_app run dev
```

一键验证：

```powershell
python scripts/run_all_tests.py     # 5 个模块（分开进程）
python scripts/integration_test.py  # 端到端 8 项
```

## 约定

- 模型 key 只允许出现在 `server/`，`win_py` / `win_app` 不得持有 `sk-`；
- 所有生成动作都是一个"任务"，有 `task_id`；
- `book.json` 带 `schema_version`，模板带 `template_id + version + sha256`；
- 生成结果先落本地，云端只做 24 小时中转。

模板约定见 `docs/templates.md`：**任意一份排好的 docx** 都能当模板（封面 1 页 + 内页 1 页），不需要占位符。

## 计划

见 `docs/plan.md`（M0–M5 分期）。

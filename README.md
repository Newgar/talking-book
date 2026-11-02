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

**一键启动（推荐）**

```powershell
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 -Install -WithAdmin
```

- 默认启动：云端 `http://127.0.0.1:18080`（`/docs` 可看接口）+ 本地后端 `http://127.0.0.1:8765`
- `-WithAdmin` 额外启动后台 `http://127.0.0.1:5173`；`-WithApp` 启动桌面端（需 electron 二进制）
- `-Only server,winpy` 只启动指定服务；`-ServerPort/-WinPyPort/-AdminPort` 改端口
- 停止：`scripts\dev-stop.ps1`；日志：`.run\logs\*.out.log`
- 为什么默认 18080：本机 8000 落在 Windows 保留端口区间（`netsh interface ipv4 show excludedportrange protocol=tcp`），绑不上

**手动启动**

```powershell
# 云端（默认 SQLite + mock provider）
python -m uvicorn app.main:app --app-dir server --port 18080

# 本地后端
python -m uvicorn app.main:app --app-dir win_py --port 8765

# 运营后台
npm --prefix admin_web run dev

# 桌面端（先 npm install）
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

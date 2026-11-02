# 集成与运维脚本

## `integration_test.py`

server（云端）与 win_py（本地服务）的端到端集成测试，对应
`docs/superpowers/plans/2026-11-02-platform-mvp.md` 的任务 5。

```powershell
python scripts/integration_test.py
```

- 全离线：`MOCK_PROVIDERS=1`，不访问外网；两个 uvicorn 都绑定 `127.0.0.1` 的随机空闲端口。
- 全隔离：SQLite、临时资源、win_py 数据目录都放在系统临时目录，结束时（含失败）终止两个子进程并删除临时目录。
- 覆盖 8 步：注册（首个用户自动成为 admin）/登录/余额、换机 409、4 页大纲、image 任务与 PNG 校验、tts 任务与 WAV 校验、积分流水与余额一致、普通用户访问 `/admin/*` 返回 403 / 余额不足 402、win_py 建项目/写大纲/docx 导出（含云端不可达时离线导出）。
- 成功输出 `INTEGRATION OK (8/8)` 且退出码为 0；任一步失败输出 `[FAIL] ...` 并退出 1。
- 依赖：标准库 + 已安装的 `httpx` / `uvicorn` / `lxml`（`validate_docx` 需要）。

实现说明：

1. `POST /auth/register` 在空库时把第一个注册用户设为管理员（bootstrap admin），
   之后注册的用户都是普通用户。脚本直接用首个用户的 token 调
   `POST /admin/users/{id}/credits` 充值，并断言第二个用户访问 `/admin/users` 返回 403。
   注册本身不给初始积分，充值仍走真实管理接口。
2. `book.schema.json` 要求 3–30 页，所以 win_py 项目按最小 3 页创建，
   写入大纲的前 2 页后用 `scripts/fixtures/` 的图片导出。
3. 参考音色使用 `scripts/fixtures/voice.wav`，通过 win_py 的
   `POST /characters/{id}/voice` 上传。

## 目录内容

- `integration_test.py`：本端到端测试。
- `fixtures/`：测试用封面 `cover.png`、页面图 `pages/1.png`、`pages/2.png` 与 1 秒静音 `voice.wav`。

docx 相关脚本在 `win_py/scripts/`（`export_docx.py`、`extract_template.py`、`validate_docx.py`）。

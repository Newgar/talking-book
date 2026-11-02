# 点读书云端 API（server）

FastAPI + SQLAlchemy 2.x + SQLite 的云端服务，负责账号、积分账本、任务编排与模型出口。
默认 `MOCK_PROVIDERS=1`，完全离线即可运行与跑测试。

## 快速开始

```bash
cd server
pip install -r requirements.txt
uvicorn app.main:app --reload
```

默认监听 `http://127.0.0.1:8000`，接口前缀为 `/api/v1`，文档在 `/docs`。

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/app.db` | SQLAlchemy 连接串 |
| `JWT_SECRET` | 开发用默认值 | JWT 签名密钥，生产必须替换 |
| `MOCK_PROVIDERS` | `1` | `1` 时使用确定性 mock，不联网 |
| `NEWAPI_BASE_URL` | 开发占位地址 | new-api 网关地址 |
| `NEWAPI_KEY` | 空 | 模型访问密钥，仅由环境注入 |
| `ASSET_TTL_HOURS` | `24` | 临时资源保留小时数 |
| `MACHINE_SALT` | 开发用默认值 | 机器码哈希盐，生产必须替换 |
| `ASSET_DIR` | `data/tmp` | 任务临时资源目录 |

## 管理员引导规则

- **系统空库中第一个成功注册的账号会自动获得 `role=admin`**；之后注册的账号一律为 `role=user`。
- 判定与创建在同一个事务内完成：SQLite 使用 `BEGIN IMMEDIATE` 获取写锁，其他数据库锁定
  `system_flags` 中的 `bootstrap_admin` 引导标记。并发注册也只会产生一个自动管理员。
- 首个管理员登录后即可访问 `/api/v1/admin/*`，为其他账号充值或调整余额。
- 管理员可通过 `POST /api/v1/admin/users` 直接创建指定角色的账号。

## 测试

```bash
python -m pytest server/tests -q
```

每个用例使用独立的临时空库，因此“首个注册用户为管理员”的规则可以被稳定验证。

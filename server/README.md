# 点读书云端 API（server）

FastAPI + SQLAlchemy 2.x + SQLite 的云端服务，负责设备开户、积分/用量账本、任务编排与模型出口。
默认 `MOCK_PROVIDERS=1`，完全离线即可运行与跑测试。

## 快速开始

```bash
cd server
pip install -r requirements.txt
uvicorn app.main:app --reload
```

默认监听 `http://127.0.0.1:8000`，接口前缀为 `/api/v1`，文档在 `/docs`。

## 登录与开户

- 不再提供邮箱注册/登录。客户端用设备码调用 `POST /api/v1/device/register` 自动开户并领取
  `INITIAL_POINTS`（默认 1000）；重复调用幂等返回同一账号。
- `POST /api/v1/device/token` 用设备码换回令牌；未知设备返回 404。
- 后台登录仅保留 `POST /api/v1/admin/login`，管理员账号来自
  `ADMIN_USERNAME` / `ADMIN_PASSWORD`（默认 `admin` / `admin123`），首次启动自动种子。

## 计费与账本

- 任务沿用“预扣 → 结算/退款”。结算写 1 条 `wallet_txns(consume)`，每个模型调用写 1 条
  `ai_usage_ledger`；退款写 `wallet_txns(adjust)`。
- 真实模式下优先使用用户自己的 new-api 令牌（`users.newapi_token_key`），任务执行前
  自动确保令牌存在；没有用户令牌时回退 `NEWAPI_KEY`。
- 能按 `request_id` 查到上游日志时，按
  `quota / quota_per_unit / NEWAPI_PRICE_PER_UNIT × POINTS_PER_YUAN` 计算实际积分；
  否则按预扣额结算。
- 上游成本只按 `/api/pricing` 的 `billing_expr` 牌价计算（美元直接当人民币），
  **和 quota 完全无关**：按次 `cost_yuan = 请求次数 × 牌价`，按 token
  `cost_yuan = p/1e6 × 输入牌价 + c/1e6 × 输出牌价`；
  无牌价或解析失败时成本记 **0**，**不回退 quota**；
  **用户扣费仍只按 new-api 日志的 quota**，quota 不参与成本。
- 用户可查 `GET /api/v1/usage` 与 `GET /api/v1/wallet/ledger`。

## 环境变量

文本模型、图片模型不在环境变量里配置，改由后台「系统设置 → 文本与图片模型」维护；
保存时会向 new-api 的 `/api/pricing` 校验模型名，校验失败则不落库。
new-api 地址与访问令牌也由后台「系统设置」维护，环境变量仅作启动兜底。

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/app.db` | SQLAlchemy 连接串 |
| `JWT_SECRET` | 开发用默认值 | JWT 签名密钥，生产必须替换 |
| `MOCK_PROVIDERS` | `1` | `1` 时使用确定性 mock，不联网 |
| `NEWAPI_BASE_URL` | 空 | new-api 网关地址；后台系统设置优先 |
| `NEWAPI_KEY` | 空 | 服务端兜底模型密钥（不是系统访问令牌） |
| `NEWAPI_ADMIN_TOKEN` | 空 | new-api 系统访问令牌（建令牌、查日志）；后台系统设置优先 |
| `NEWAPI_ADMIN_USER_ID` | `1` | new-api 管理员数字 ID，管理接口 `New-Api-User` 头；后台系统设置优先 |
| `POINTS_PER_YUAN` | `100` | 每元换算积分 |
| `NEWAPI_QUOTA_PER_UNIT` | `500000` | quota 换算系数回退值 |
| `NEWAPI_PRICE_PER_UNIT` | `1` | 上游单价系数 |
| `INITIAL_POINTS` | `1000` | 设备首次开户赠送积分 |
| `ADMIN_USERNAME` | `admin` | 后台管理员用户名 |
| `ADMIN_PASSWORD` | `admin123` | 后台管理员密码 |
| `ASSET_TTL_HOURS` | `24` | 临时资源保留小时数 |
| `ASSET_DIR` | `data/tmp` | 任务临时资源目录 |

## 数据库迁移

SQLite 启动时执行轻量迁移：`users` 表缺列则 `ALTER TABLE` 补齐，不引入 Alembic。

## 测试

```bash
.venv\Scripts\python.exe -m pytest server/tests -q
```

每个用例使用独立的临时空库，设备开户、管理员种子与账本流水均可独立验证。

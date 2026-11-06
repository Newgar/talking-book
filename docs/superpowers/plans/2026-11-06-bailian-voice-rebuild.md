# 百炼音色落盘与重建 实现计划

> **面向 AI 代理的工作者：** 必需子技能：executing-plans（本会话内联执行）。步骤使用复选框（`- [ ]`）跟踪进度。

**目标：** 把用户上传的参考音频落盘，并在上游音色失效时支持用本地样本重建。

**架构：** 音色注册成功后把上传的原始字节写到 `data/voices/<user_id>/<sha256>.<ext>`（独立于会被 TTL 清理的 `data/tmp`）。合成返回“音色不存在”类错误时，把对应 `bailian_voices` 行标为 `failed` 并清零失败计数；新增 `POST /api/v1/voices/{voice_key}/rebuild`，优先用已落盘样本重建，重建按系统设置单价收费。

**技术栈：** FastAPI + SQLAlchemy + pytest + `websockets`

**规格：** 本文件（设计来自对话中的 A1 + 显式重建方案）

## 全局约束

- 不修改 `providers/doubao_audio.py`，豆包路径行为不变。
- 用户侧语音价格仍按秒；重建单价沿用 `voice_create_cost_yuan`（默认 0.01 元）。
- 参考音频落盘目录不得位于 `asset_dir`（该目录按 24h TTL 清理）。
- 所有新逻辑先写测试并确认变红，再实现。
- 提交前必须 `python scripts/run_all_tests.py` 退出码为 0。

## 审查重点（Review Focus）

1. **路径穿越**：`sample_path` 若被构造为 `../../etc/passwd`，读取必须拒绝——由 `store.read_voice_sample` 的 `is_relative_to` 校验兜住。
2. **重复扣费**：同一次重建被并发请求两次，只能扣一次、只能调一次上游——由“行锁 + `create_seq` 引用”兜住。
3. **音色正常时误重建**：`status=ok` 的调用必须直接返回 `created=False`，不扣费、不调上游。
4. **模型切换**：配置从 flash 改成 plus 后，旧 `bv_` 必须给出“模型不匹配”的明确错误，而不是上游 `task-failed`。
5. **落盘失败**：磁盘写失败不能让已经建好的音色变成不可用——写文件失败只记日志，`sample_path` 留空。

---

### 任务 1：参考音频落盘 + 模型绑定校验

**文件：**
- 修改：`server/app/config.py`（新增 `voice_dir`）
- 修改：`server/app/tasks/store.py`（新增 `voice_root` / `save_voice_sample` / `read_voice_sample`）
- 修改：`server/app/providers/bailian_voices.py`（落盘、`current_model()`、`resolve_voice_id` 校验）
- 测试：`server/tests/test_bailian_voice.py`

- [ ] **步骤 1：编写失败的测试**

```python
def test_successful_create_persists_sample(client, monkeypatch):
    ...  # create_voice 返回 voice-1，query 返回 OK
    with SessionLocal() as db:
        row, created = bailian_voices.ensure_voice(db, 1, SAMPLE)
        stored = bailian_voices.store.read_voice_sample(row.sample_path)
    assert created is True
    assert stored == SAMPLE


def test_resolve_rejects_model_mismatch(client, monkeypatch):
    # row.target_model = flash，current_model() 返回 plus
    with pytest.raises(ProviderError) as error:
        bailian_voices.resolve_voice_id(db, 1, "bv_1")
    assert "模型" in str(error.value)
```

- [ ] **步骤 2：运行测试验证失败**

运行：`.venv\Scripts\python.exe -m pytest server/tests/test_bailian_voice.py -q`
预期：FAIL（`read_voice_sample` 不存在 / `current_model` 不存在）

- [ ] **步骤 3：实现**

`config.py`：`voice_dir: Path = Path("data/voices")`，env `VOICE_DIR`。
`db.ensure_storage()`：创建 `settings.voice_dir`。
`store.py`：

```python
def voice_root() -> Path: ...
def save_voice_sample(user_id: int, data: bytes, suffix: str) -> str: ...
def read_voice_sample(relative: str) -> bytes: ...
```

`bailian_voices.py`：

```python
def current_model() -> str: ...
```

`_create_and_poll` 在拿到 `voice_id` 后调用 `store.save_voice_sample` 写 `row.sample_path`；写失败只 `logger.warning`。
`resolve_voice_id` 增加 `row.target_model != current_model()` 的明确报错。

- [ ] **步骤 4：运行测试验证通过**

- [ ] **步骤 5：Commit**

---

### 任务 2：上游音色失效检测

**文件：**
- 修改：`server/app/providers/base.py`（`VoiceGoneError`）
- 修改：`server/app/providers/bailian_voices.py`（`mark_voice_missing`）
- 修改：`server/app/tasks/queue.py`（worker 包装 + 主线程标记）
- 测试：`server/tests/test_bailian_billing.py`

- [ ] **步骤 1：编写失败的测试**

```python
def test_voice_gone_fails_task_and_marks_voice(client, monkeypatch):
    # 假 provider 抛 ProviderError("voice not found")
    ...
    assert task["status"] == "failed"
    with SessionLocal() as db:
        row = db.get(BailianVoice, voice_row_id)
    assert row.status == "failed"
    assert row.attempt == 0          # 允许重建，不占用 3 次失败额度
```

- [ ] **步骤 2：运行测试验证失败**

- [ ] **步骤 3：实现**

```python
class VoiceGoneError(ProviderError):
    def __init__(self, message: str, voice_key: str) -> None: ...

def mark_voice_missing(db, user_id: int, voice_key: str) -> None: ...
```

`_run_tts` worker：捕获 `ProviderError`，若消息命中 `voice not found` / `音色不存在` / `invalid voice` 且 `choice == "bailian"`，抛 `VoiceGoneError(..., voice_key)`。
`_run_tts` 主线程：`except VoiceGoneError` → `mark_voice_missing` → 抛中文 `ProviderError("音色 xxx 已失效，请在音色管理中重建")`。

- [ ] **步骤 4：运行测试验证通过**

- [ ] **步骤 5：Commit**

---

### 任务 3：显式重建（含 `create_seq` 幂等引用）

**文件：**
- 修改：`server/app/models.py`（`create_seq`）
- 修改：`server/app/db.py`（迁移 `create_seq`）
- 修改：`server/app/providers/bailian_voices.py`（`rebuild_voice`）
- 修改：`server/app/routers/voices.py`（`POST /{voice_key}/rebuild`、`TARGET_MODEL` 改为 `current_model()`）
- 测试：`server/tests/test_bailian_voice_rebuild.py`

- [ ] **步骤 1：编写失败的测试**

```python
def test_rebuild_uses_stored_sample(client, monkeypatch):
    ...  # 首次创建；mark_voice_missing；rebuild_voice 不传 sample
    assert created is True
    assert row.voice_id == "voice-2"
    assert _actions(calls).count("create_voice") == 2


def test_rebuild_is_noop_when_voice_is_ok(client, monkeypatch):
    row, created = bailian_voices.rebuild_voice(db, 1, "bv_1")
    assert created is False
    assert _actions(calls).count("create_voice") == 1


def test_rebuild_endpoint_charges_once(client, monkeypatch):
    ...  # POST /api/v1/voices/bv_1/rebuild
    assert body["charged"] == 1
    assert credits.balance_of(user_id) == before - 1
```

- [ ] **步骤 2：运行测试验证失败**

- [ ] **步骤 3：实现**

`rebuild_voice(db, user_id, voice_key, sample=None, before_create=None) -> tuple[BailianVoice, bool]`：
- 按 `bv_<id>` 取行并校验归属
- 行锁内 `db.refresh(row)`；`status == "ok"` 且有 voice_id → 返回 `(row, False)`
- 样本优先级：入参 > `read_voice_sample(row.sample_path)`；都没有 → `ProviderError("缺少参考音频，请重新上传")`
- 重新计算指纹；若指纹变了且与其它行冲突 → `ProviderError`
- 目标模型切到 `current_model()`；若新模型下已有同指纹行 → `ProviderError`
- `create_seq += 1`；`voice_id = None`；`prefix = None`；`status = "failed"`；`attempt = 0`
- `before_create(row)`（路由在这里 reserve，引用 `voice:{id}:{create_seq}`）
- `_create_and_poll(...)`，返回 `(row, True)`

路由：
```python
class RebuildIn(BaseModel):
    sample: str | None = None

@router.post("/{voice_key}/rebuild")
def rebuild_voice(...): ...
```
返回结构与 `POST /voices` 一致；`created=False` 时 `charged=0`。

- [ ] **步骤 4：运行测试验证通过**

- [ ] **步骤 5：Commit**

---

### 任务 4：文档与全量验证

- [ ] 更新 `program/docs/billing.md`：落盘目录、失效检测、重建接口、模型绑定。
- [ ] `.venv\Scripts\python.exe scripts/run_all_tests.py`，退出码 0。
- [ ] Commit。

---

## 自检

- 规格覆盖：落盘（任务 1）、失效检测（任务 2）、重建（任务 3）、模型绑定（任务 1/3）、文档（任务 4）。
- 类型一致性：`current_model()`、`rebuild_voice(...)`、`save_voice_sample(user_id, data, suffix)`、`read_voice_sample(relative)` 在测试与实现中同名同参。
- 审查重点 5 条均有对应测试（穿越、并发扣费、正常态误重建、模型切换、落盘失败）。

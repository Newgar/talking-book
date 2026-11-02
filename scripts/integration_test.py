#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端集成测试：server 云端 + win_py 本地服务。

用法：
    python scripts/integration_test.py

约束：
* 全程离线（MOCK_PROVIDERS=1），只依赖标准库 + httpx；
* 两个 uvicorn 都跑在随机空闲端口，数据库 / 资源 / 本地数据都放在临时目录；
* 结束时（含失败）一定 terminate 子进程并清理临时目录。

覆盖：设备码开户（幂等 / 未知设备 / 多设备隔离）、大纲 → 生图 → 配音 → docx
导出、钱包与 AI 用量账本、运营后台用户/积分/用量/钱包，以及本地端自动开户、
账号页和云端不可达时的离线导出。每一步输出 [OK] / [FAIL]，全部通过时打印
``INTEGRATION OK (N/N)`` 并以 0 退出，否则以 1 退出。
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import uuid
from collections import Counter
from pathlib import Path
from typing import Callable

import httpx

# Windows 控制台默认 GBK，统一用 UTF-8 输出，避免 CI / 终端中文乱码。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

PROGRAM_ROOT = Path(__file__).resolve().parents[1]
VENV_PYTHON = PROGRAM_ROOT / ".venv" / "Scripts" / "python.exe"
PYTHON = str(VENV_PYTHON) if VENV_PYTHON.is_file() else sys.executable
WIN_PY_DIR = PROGRAM_ROOT / "win_py"
FIXTURES = PROGRAM_ROOT / "scripts" / "fixtures"

TOTAL_STEPS = 17
INITIAL_POINTS = 1000
OUTLINE_COST = 20
IMAGE_COST = 10
TTS_COST = 8
GEN_OUTLINE_COST = 15
GEN_IMAGE_COST = 30
GEN_TTS_COST = 24
DIRECT_BALANCE = INITIAL_POINTS - OUTLINE_COST - IMAGE_COST - TTS_COST
FINAL_BALANCE = DIRECT_BALANCE - GEN_OUTLINE_COST - GEN_IMAGE_COST - GEN_TTS_COST
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin123"
PNG_MAGIC = b"\x89PNG"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JOB_TIMEOUT = 60.0


class StepError(AssertionError):
    """步骤内的断言失败。"""


def check(condition: bool, message: str) -> None:
    if not condition:
        raise StepError(message)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _read_tail(path: Path, lines: int = 25) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "（没有日志）"
    return "\n".join(text.splitlines()[-lines:])


class UvicornProcess:
    """一个 uvicorn 子进程；日志写入临时文件，失败时打印尾部。"""

    def __init__(self, name: str, app_dir: str, port: int, env: dict[str, str], log_path: Path) -> None:
        self.name = name
        self.app_dir = app_dir
        self.port = port
        self.env = env
        self.log_path = log_path
        self.proc: subprocess.Popen[bytes] | None = None
        self._log = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        self._log = self.log_path.open("wb")
        self.proc = subprocess.Popen(
            [
                PYTHON,
                "-m",
                "uvicorn",
                "app.main:app",
                "--app-dir",
                self.app_dir,
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--log-level",
                "warning",
            ],
            cwd=str(PROGRAM_ROOT),
            env=self.env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
        )

    def wait_ready(self, health_path: str, timeout: float = 30.0) -> None:
        deadline = time.time() + timeout
        last_error = ""
        while time.time() < deadline:
            if self.proc is not None and self.proc.poll() is not None:
                raise StepError(
                    f"{self.name} 启动失败（退出码 {self.proc.returncode}）：\n{_read_tail(self.log_path)}"
                )
            try:
                response = httpx.get(f"{self.base_url}{health_path}", timeout=1.0)
                if response.status_code == 200:
                    return
                last_error = f"HTTP {response.status_code}"
            except httpx.HTTPError as exc:
                last_error = type(exc).__name__
            time.sleep(0.1)
        raise StepError(
            f"{self.name} 在 {timeout:.0f}s 内未就绪（{last_error}）：\n{_read_tail(self.log_path)}"
        )

    def stop(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
        if self._log is not None:
            try:
                self._log.close()
            finally:
                self._log = None

    def fail_detail(self) -> str:
        return f"{self.name} 日志尾部：\n{_read_tail(self.log_path)}"


def wait_task(client: httpx.Client, task_id: str, timeout: float = 30.0) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        response = client.get(f"/tasks/{task_id}")
        check(response.status_code == 200, f"查询任务 {task_id} 失败：HTTP {response.status_code} {response.text}")
        last = response.json()
        if last.get("status") in {"done", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    raise StepError(f"任务 {task_id} 在 {timeout:.0f}s 内未结束：{last}")


def wait_job(client: httpx.Client, job_id: str, timeout: float = JOB_TIMEOUT) -> dict:
    """轮询 win_py 的生成任务，直到 done / failed / cancelled。"""
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        response = client.get(f"/jobs/{job_id}")
        check(
            response.status_code == 200,
            f"查询生成任务 {job_id} 失败：HTTP {response.status_code} {response.text}",
        )
        last = response.json()
        status = last.get("status")
        if status == "done":
            return last
        if status in {"failed", "cancelled"}:
            raise StepError(
                f"生成任务 {job_id[:8]}… 状态为 {status}：{last.get('message') or last}"
            )
        time.sleep(0.1)
    raise StepError(f"生成任务 {job_id[:8]}… 在 {timeout:.0f}s 内未完成：{last}")


def load_book(project_dir: Path) -> dict:
    path = project_dir / "book.json"
    check(path.is_file(), f"book.json 未落盘：{path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def assert_wav(path: Path) -> int:
    check(path.is_file(), f"音频文件不存在：{path}")
    content = path.read_bytes()
    check(content[:4] == b"RIFF", f"{path.name} 头不是 RIFF：{content[:4]!r}")
    check(content[8:12] == b"WAVE", f"{path.name} WAVE 标识不正确：{content[8:12]!r}")
    return len(content)


def run_step(index: int, label: str, func: Callable[[], str]) -> None:
    try:
        detail = func()
    except Exception as exc:  # noqa: BLE001 - 步骤失败要统一打印
        print(f"[FAIL] {index}/{TOTAL_STEPS} {label}：{exc}")
        traceback.print_exc(limit=4)
        raise
    print(f"[OK] {index}/{TOTAL_STEPS} {label}：{detail}")


def main() -> int:
    temp_root = Path(tempfile.mkdtemp(prefix="diandushu-it-"))
    db_path = temp_root / "app.db"
    asset_dir = temp_root / "assets"
    win_data = temp_root / "win_data"
    processes: list[UvicornProcess] = []
    clients: list[httpx.Client] = []

    server_port = free_port()
    win_port = free_port()
    server_log = temp_root / "server.log"
    win_log = temp_root / "win_py.log"
    win_offline_log = temp_root / "win_py-offline.log"

    # 设备码固定为 64 位十六进制；WINPY_DEVICE_ID 让本地端跳过 WMI 探测。
    device_a = f"it-a-{uuid.uuid4().hex}{uuid.uuid4().hex}"
    device_b = f"it-b-{uuid.uuid4().hex}{uuid.uuid4().hex}"
    unknown_device = f"it-x-{uuid.uuid4().hex}{uuid.uuid4().hex}"

    server_env = {
        **os.environ,
        "MOCK_PROVIDERS": "1",
        "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        "ASSET_DIR": str(asset_dir),
        "JWT_SECRET": "test-secret",
        "INITIAL_POINTS": str(INITIAL_POINTS),
        "ADMIN_USERNAME": ADMIN_USERNAME,
        "ADMIN_PASSWORD": ADMIN_PASSWORD,
        "PYTHONUNBUFFERED": "1",
    }
    win_env_base = {
        **os.environ,
        "WINPY_PORT": str(win_port),
        "WINPY_DATA_DIR": str(win_data),
        "WINPY_TEMPLATES": str(PROGRAM_ROOT / "templates"),
        "WINPY_CLOUD_URL": f"http://127.0.0.1:{server_port}/api/v1",
        "WINPY_DEVICE_ID": device_a,
        "PYTHONUNBUFFERED": "1",
    }

    server = UvicornProcess("server", "server", server_port, server_env, server_log)
    local = UvicornProcess("win_py", "win_py", win_port, win_env_base, win_log)

    try:
        print(f"[INFO] 临时目录：{temp_root}")
        print(f"[INFO] server 端口 {server_port}，win_py 端口 {win_port}")
        print(f"[INFO] 设备 A {device_a[:16]}… / 设备 B {device_b[:16]}…")

        # 先启动云端；本地端稍后启动，确保设备 A 的首次注册由测试自己完成。
        try:
            server.start()
            processes.append(server)
            server.wait_ready("/api/v1/health")
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] 0/{TOTAL_STEPS} 启动 server：{exc}")
            return 1

        api = httpx.Client(base_url=f"{server.base_url}/api/v1", timeout=30.0)
        clients.append(api)
        api_b = httpx.Client(base_url=f"{server.base_url}/api/v1", timeout=30.0)
        clients.append(api_b)

        state: dict = {
            "tasks": {},
            "pages": [],
            "billed": [],
        }

        def userinfo(client: httpx.Client | None = None) -> dict:
            target = client or api
            response = target.get("/userinfo")
            check(
                response.status_code == 200,
                f"查询 /userinfo 失败：HTTP {response.status_code} {response.text}",
            )
            return response.json()

        def wallet_rows(client: httpx.Client | None = None) -> list[dict]:
            target = client or api
            response = target.get("/wallet/ledger", params={"limit": 200})
            check(
                response.status_code == 200,
                f"查询 /wallet/ledger 失败：HTTP {response.status_code} {response.text}",
            )
            body = response.json()
            rows = body.get("ledger") or body.get("items") or []
            check(isinstance(rows, list), f"/wallet/ledger 返回格式不正确：{body}")
            return rows

        def usage_rows(client: httpx.Client | None = None) -> list[dict]:
            target = client or api
            response = target.get("/usage", params={"limit": 200})
            check(
                response.status_code == 200,
                f"查询 /usage 失败：HTTP {response.status_code} {response.text}",
            )
            body = response.json()
            rows = body.get("usage") or body.get("items") or []
            check(isinstance(rows, list), f"/usage 返回格式不正确：{body}")
            return rows

        def wait_consumes(task_id: str, timeout: float = 15.0) -> list[dict]:
            deadline = time.time() + timeout
            while time.time() < deadline:
                rows = [
                    row
                    for row in wallet_rows()
                    if row.get("type") == "consume" and row.get("ref_task_id") == task_id
                ]
                if rows:
                    return rows
                time.sleep(0.05)
            raise StepError(f"任务 {task_id[:8]}… 在 {timeout:.0f}s 内没有产生 consume 流水")

        def consume_task_ids() -> set[str]:
            return {
                str(row["ref_task_id"])
                for row in wallet_rows()
                if row.get("type") == "consume" and row.get("ref_task_id")
            }

        def wait_new_consume(before: set[str], timeout: float = 15.0) -> str:
            deadline = time.time() + timeout
            while time.time() < deadline:
                fresh = sorted(consume_task_ids() - before)
                if fresh:
                    check(
                        len(fresh) == 1,
                        f"一次生成应只新增 1 个扣费任务，实际新增 {len(fresh)} 个：{fresh}",
                    )
                    return fresh[0]
                time.sleep(0.05)
            raise StepError(f"生成完成后 {timeout:.0f}s 内没有出现新的 consume 流水")

        def record_billing(task_id: str, points: int, modality: str, label: str) -> str:
            """断言一个任务恰好扣费一次，余额、用量明细与任务对得上。"""
            consumes = wait_consumes(task_id)
            check(
                len(consumes) == 1,
                f"{label} 任务 {task_id[:8]}… 出现 {len(consumes)} 条 consume（重复扣费）：{consumes}",
            )
            consume = consumes[0]
            check(
                int(consume["amount_points"]) == -points,
                f"{label} 扣费应为 {points}，实际 {consume['amount_points']}",
            )
            balance = int(userinfo()["points_balance"])
            check(
                int(consume["points_after"]) == balance,
                f"{label} 流水的 points_after={consume['points_after']} 与 /userinfo 余额 {balance} 不一致",
            )

            usage = [row for row in usage_rows() if row.get("task_id") == task_id]
            check(usage, f"{label} 任务 {task_id[:8]}… 在 /usage 中没有明细")
            check(
                {row.get("modality") for row in usage} == {modality},
                f"{label} 的 modality 应为 {modality}，实际 {[row.get('modality') for row in usage]}",
            )
            for row in usage:
                check(
                    "points" in row
                    and ("tokens" in row or "prompt_tokens" in row or "completion_tokens" in row)
                    and "request_id" in row,
                    f"{label} 的用量明细缺少 points/tokens/request_id 字段：{row}",
                )
            total_points = sum(int(row.get("points") or 0) for row in usage)
            check(
                total_points == points,
                f"{label} 用量明细合计 {total_points} 积分，与扣费 {points} 不一致",
            )

            state["billed"].append(
                {"task_id": task_id, "points": points, "modality": modality, "label": label}
            )
            return f"{label} task {task_id[:8]}… 扣 {points} 积分，余额 {balance}，{len(usage)} 条 {modality} 用量"

        # ---------------------------------------------------------------- 步骤 1
        def step_device_register() -> str:
            response = api.post(
                "/device/register",
                json={"device_id": device_a, "label": "集成测试设备 A"},
            )
            check(
                response.status_code == 200,
                f"设备 A 注册失败：HTTP {response.status_code} {response.text}",
            )
            first = response.json()
            check(first["created"] is True, "设备 A 首次注册应返回 created=true")
            user_a = first["user"]
            check(user_a["role"] == "user", f"设备账号角色应为 user，实际 {user_a['role']}")
            check(
                int(user_a["points_balance"]) == INITIAL_POINTS,
                f"首次开户应赠送 {INITIAL_POINTS} 积分，实际 {user_a['points_balance']}",
            )
            check(user_a.get("device_id_masked"), "注册响应缺少 device_id_masked")

            response = api.post(
                "/device/register",
                json={"device_id": device_a, "label": "重复注册"},
            )
            check(
                response.status_code == 200,
                f"设备 A 幂等注册失败：HTTP {response.status_code} {response.text}",
            )
            second = response.json()
            check(second["created"] is False, "设备 A 重复注册应返回 created=false")
            check(second["user"]["id"] == user_a["id"], "幂等注册返回了不同的用户 ID")
            check(
                int(second["user"]["points_balance"]) == INITIAL_POINTS,
                "幂等注册不应重复赠送积分",
            )

            response = api.post("/device/token", json={"device_id": device_a})
            check(
                response.status_code == 200,
                f"设备 A 取令牌失败：HTTP {response.status_code} {response.text}",
            )
            token = response.json()["token"]
            check(bool(token), "设备 A 的 token 为空")
            api.headers["Authorization"] = f"Bearer {token}"

            info = userinfo()
            check(info["id"] == user_a["id"], "/userinfo 返回了不同的用户")
            check(
                int(info["points_balance"]) == INITIAL_POINTS,
                f"/userinfo 积分应为 {INITIAL_POINTS}，实际 {info['points_balance']}",
            )
            check(info["usage"]["total_calls"] == 0, "新设备账号不应有历史用量")

            state.update(
                {
                    "user_a": user_a["id"],
                    "user_b": None,
                    "token_a": token,
                    "device_a": device_a,
                }
            )
            return (
                f"设备 A user#{user_a['id']} 首次开户 created=true，重复注册 created=false，"
                f"token 可用且余额 {INITIAL_POINTS}"
            )

        # ---------------------------------------------------------------- 步骤 2
        def step_unknown_device() -> str:
            response = api.post("/device/token", json={"device_id": unknown_device})
            check(
                response.status_code == 404,
                f"未知设备取令牌应返回 404，实际 {response.status_code}：{response.text}",
            )
            check("设备未注册" in response.text, f"404 错误信息不正确：{response.text}")
            return "未知设备 POST /device/token 返回 404（设备未注册）"

        # ---------------------------------------------------------------- 步骤 3
        def step_second_device() -> str:
            response = api.post(
                "/device/register",
                json={"device_id": device_b, "label": "集成测试设备 B"},
            )
            check(
                response.status_code == 200,
                f"设备 B 注册失败：HTTP {response.status_code} {response.text}",
            )
            body = response.json()
            check(body["created"] is True, "设备 B 首次注册应返回 created=true")
            user_b = body["user"]
            check(
                user_b["id"] != state["user_a"],
                f"设备 B 复用了设备 A 的账号：{user_b['id']}",
            )
            check(
                int(user_b["points_balance"]) == INITIAL_POINTS,
                f"设备 B 应独立获得 {INITIAL_POINTS} 积分，实际 {user_b['points_balance']}",
            )

            response = api_b.post("/device/token", json={"device_id": device_b})
            check(response.status_code == 200, f"设备 B 取令牌失败：{response.text}")
            api_b.headers["Authorization"] = f"Bearer {response.json()['token']}"
            info_b = userinfo(api_b)
            check(info_b["id"] == user_b["id"], "设备 B 的 /userinfo 用户不一致")
            check(
                int(info_b["points_balance"]) == INITIAL_POINTS,
                f"设备 B 余额应为 {INITIAL_POINTS}，实际 {info_b['points_balance']}",
            )
            check(info_b["usage"]["total_calls"] == 0, "设备 B 不应有设备 A 的用量")

            state["user_b"] = user_b["id"]
            return (
                f"设备 B user#{user_b['id']} 独立开户，未继承设备 A 的积分或用量"
            )

        # ---------------------------------------------------------------- 步骤 4
        def step_outline() -> str:
            response = api.post(
                "/books/outline",
                json={
                    "theme": "动物园的一天",
                    "page_count": 4,
                    "characters": [
                        {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}
                    ],
                },
            )
            check(response.status_code == 200, f"大纲生成失败：HTTP {response.status_code} {response.text}")
            body = response.json()
            check(body["page_count"] == 4, f"page_count 应为 4，实际 {body['page_count']}")
            pages = body["pages"]
            check(len(pages) == 4, f"页数应为 4，实际 {len(pages)}")

            required = (
                "number",
                "character_id",
                "animal_cn",
                "animal_en",
                "visual_description",
                "image_prompt",
                "transcript_cn",
                "transcript_en",
                "image",
                "audio",
                "status",
            )
            for expected_number, page in enumerate(pages, start=1):
                missing = [key for key in required if key not in page]
                check(not missing, f"第 {expected_number} 页缺少字段：{missing}")
                check(page["number"] == expected_number, f"页码不连续：{page['number']} != {expected_number}")
                check(bool(page["image_prompt"].strip()), f"第 {expected_number} 页 image_prompt 为空")
                check(bool(page["transcript_cn"].strip()), f"第 {expected_number} 页 transcript_cn 为空")
                check(bool(page["transcript_en"].strip()), f"第 {expected_number} 页 transcript_en 为空")
                check(
                    set(page["status"]) == {"script", "image", "audio"},
                    f"第 {expected_number} 页 status 字段不齐全：{page['status']}",
                )

            animals_cn = [page["animal_cn"] for page in pages]
            animals_en = [page["animal_en"] for page in pages]
            check(len(set(animals_cn)) == 4, f"动物中文名重复：{animals_cn}")
            check(len(set(animals_en)) == 4, f"动物英文名重复：{animals_en}")
            check(
                body["balance"] == INITIAL_POINTS - OUTLINE_COST,
                f"大纲结算后余额应为 {INITIAL_POINTS - OUTLINE_COST}，实际 {body['balance']}",
            )

            state["pages"] = pages
            state["tasks"]["outline"] = body["task_id"]
            detail = record_billing(body["task_id"], OUTLINE_COST, "text", "云端大纲")
            return (
                f"4 页大纲（{', '.join(animals_cn)}），"
                f"预扣/结算 {OUTLINE_COST} 积分；{detail}"
            )

        # ---------------------------------------------------------------- 步骤 5
        def step_image_task() -> str:
            page = state["pages"][0]
            response = api.post(
                "/tasks",
                json={
                    "type": "image",
                    "payload": {
                        "pages": [
                            {
                                "number": 1,
                                "image_prompt": page["image_prompt"],
                            }
                        ]
                    },
                },
            )
            check(response.status_code == 200, f"创建 image 任务失败：HTTP {response.status_code} {response.text}")
            created = response.json()
            check(created["reserved"] == IMAGE_COST, f"image 任务预扣应为 {IMAGE_COST}，实际 {created['reserved']}")
            task_id = created["task_id"]

            task = wait_task(api, task_id)
            check(task["status"] == "done", f"image 任务状态为 {task['status']}：{task.get('error')}")
            assets = (task.get("result") or {}).get("assets") or []
            check(len(assets) == 1, f"image 任务应产出 1 个资源，实际 {assets}")
            check(assets[0]["name"] == "001.png", f"资源名应为 001.png，实际 {assets[0]['name']}")

            response = api.get(f"/tasks/{task_id}/assets/001.png")
            check(response.status_code == 200, f"下载图片失败：HTTP {response.status_code}")
            check(response.content.startswith(PNG_MAGIC), f"图片魔数不是 PNG：{response.content[:8]!r}")
            check(response.headers.get("content-type", "").startswith("image/png"), "图片 Content-Type 不正确")

            state["tasks"]["image"] = task_id
            detail = record_billing(task_id, IMAGE_COST, "image", "单页生图")
            return f"下载 001.png（{len(response.content)} B，PNG 魔数正确）；{detail}"

        # ---------------------------------------------------------------- 步骤 6
        def step_tts_task() -> str:
            text = state["pages"][1]["transcript_cn"]
            response = api.post(
                "/tasks",
                json={
                    "type": "tts",
                    "payload": {
                        "texts": [text],
                        "voice_ref": str(FIXTURES / "voice.wav"),
                    },
                },
            )
            check(response.status_code == 200, f"创建 tts 任务失败：HTTP {response.status_code} {response.text}")
            created = response.json()
            check(created["reserved"] == TTS_COST, f"tts 任务预扣应为 {TTS_COST}，实际 {created['reserved']}")
            task_id = created["task_id"]

            task = wait_task(api, task_id)
            check(task["status"] == "done", f"tts 任务状态为 {task['status']}：{task.get('error')}")
            assets = (task.get("result") or {}).get("assets") or []
            check(len(assets) == 1, f"tts 任务应产出 1 个资源，实际 {assets}")
            check(assets[0]["name"] == "001.wav", f"资源名应为 001.wav，实际 {assets[0]['name']}")

            response = api.get(f"/tasks/{task_id}/assets/001.wav")
            check(response.status_code == 200, f"下载音频失败：HTTP {response.status_code}")
            audio = response.content
            check(audio[:4] == b"RIFF", f"音频头不是 RIFF：{audio[:4]!r}")
            check(audio[8:12] == b"WAVE", f"音频 WAVE 标识不正确：{audio[8:12]!r}")

            state["tasks"]["tts"] = task_id
            detail = record_billing(task_id, TTS_COST, "tts", "单页配音")
            return f"下载 001.wav（{len(audio)} B，RIFF/WAVE 头正确）；{detail}"

        # ---------------------------------------------------------------- 步骤 7
        def step_wallet_usage() -> str:
            rows = wallet_rows()
            info = userinfo()
            check(
                int(info["points_balance"]) == DIRECT_BALANCE,
                f"直接任务后余额应为 {DIRECT_BALANCE}，实际 {info['points_balance']}",
            )
            consumes = [row for row in rows if row.get("type") == "consume"]
            refs = [row.get("ref_task_id") for row in consumes]
            check(len(refs) == 3, f"应有 3 条 consume，实际 {len(refs)}：{refs}")
            check(len(set(refs)) == 3, f"同一任务出现重复 consume：{refs}")
            for task_id in state["tasks"].values():
                check(task_id in refs, f"任务 {task_id[:8]}… 缺少 consume 流水")
            check(
                sum(int(row["amount_points"]) for row in rows) == int(info["points_balance"]),
                "钱包流水合计与 /userinfo 余额不一致",
            )
            latest = consumes[0]
            check(
                int(latest["points_after"]) == int(info["points_balance"]),
                "最新 consume 的 points_after 与余额不一致",
            )

            usage = usage_rows()
            check(len(usage) == 3, f"直接任务应有 3 条用量明细，实际 {len(usage)}")
            check(
                {row["modality"] for row in usage} == {"text", "image", "tts"},
                f"用量 modality 不齐全：{[row['modality'] for row in usage]}",
            )
            return (
                f"{len(rows)} 条钱包流水 / {len(usage)} 条用量，余额 {info['points_balance']}，"
                "三个任务各一条 consume"
            )

        # ---------------------------------------------------------------- 步骤 8
        def step_local_account() -> str:
            try:
                local.start()
                processes.append(local)
                local.wait_ready("/health")
            except Exception as exc:  # noqa: BLE001
                raise StepError(f"win_py 启动失败：{exc}") from exc

            local_api = httpx.Client(base_url=local.base_url, timeout=30.0)
            clients.append(local_api)

            token_path = win_data / "local_token"
            deadline = time.time() + 10
            while not token_path.is_file() and time.time() < deadline:
                time.sleep(0.05)
            check(token_path.is_file(), "win_py 没有生成本地访问令牌")
            local_token = token_path.read_text(encoding="utf-8").strip()
            local_api.headers["X-Local-Token"] = local_token
            state["local_token"] = local_token
            state["local_api"] = local_api

            settings = local_api.get("/settings")
            check(settings.status_code == 200, f"读取 /settings 失败：{settings.text}")
            settings_body = settings.json()
            check(settings_body.get("registered") is True, "/settings registered 应为 true")
            check(settings_body.get("cloud_logged_in") is True, "/settings cloud_logged_in 应为 true")
            check(
                (settings_body.get("session_user") or {}).get("id") == state["user_a"],
                f"本地 session 绑定了错误的用户：{settings_body.get('session_user')}",
            )
            check(
                settings_body.get("device_id_masked"),
                "/settings 缺少 device_id_masked",
            )

            response = local_api.get("/account")
            check(
                response.status_code == 200,
                f"本地 /account 失败：HTTP {response.status_code} {response.text}",
            )
            account = response.json()
            missing = [
                key
                for key in ("device_id_masked", "points_balance", "usage")
                if key not in account
            ]
            check(not missing, f"/account 缺少字段：{missing}")
            check(bool(account["device_id_masked"]), "/account 的 device_id_masked 为空")
            check(
                int(account["points_balance"]) == DIRECT_BALANCE,
                f"/account 余额应为 {DIRECT_BALANCE}，实际 {account['points_balance']}",
            )
            usage_view = account.get("usage") or {}
            check(
                int(usage_view.get("total_calls") or 0) == 3,
                f"/account usage.total_calls 应为 3，实际 {usage_view}",
            )
            check(
                int(usage_view.get("total_points") or 0) == OUTLINE_COST + IMAGE_COST + TTS_COST,
                f"/account usage.total_points 不正确：{usage_view}",
            )
            return (
                f"win_py 自动开户复用设备 A，/account 返回 {account['device_id_masked']}、"
                f"余额 {account['points_balance']}、用量 {usage_view.get('total_calls')} 次"
            )

        # ---------------------------------------------------------------- 步骤 9
        def step_export_and_offline() -> str:
            sys.path.insert(0, str(WIN_PY_DIR / "scripts"))
            from validate_docx import validate as validate_docx  # noqa: PLC0415

            local_api = state["local_api"]

            response = local_api.post(
                "/characters",
                json={"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"},
            )
            check(response.status_code == 201, f"创建角色失败：HTTP {response.status_code} {response.text}")
            voice_bytes = (FIXTURES / "voice.wav").read_bytes()
            response = local_api.post(
                "/characters/peppa/voice",
                files={"file": ("voice.wav", voice_bytes, "audio/wav")},
            )
            check(
                response.status_code == 200,
                f"上传参考音色失败：HTTP {response.status_code} {response.text}",
            )
            voice_file = win_data / "characters" / "peppa" / response.json()["voice_file"]
            check(voice_file.is_file(), f"参考音色未落盘：{voice_file}")

            # 书 schema 要求 3–30 页：建 3 页项目，写入 2 页大纲内容。
            response = local_api.post(
                "/projects",
                json={
                    "title_cn": "动物园的一天",
                    "title_en": "A Day at the Zoo",
                    "page_count": 3,
                    "template_id": "peppa-zoo",
                    "template_version": 1,
                    "style_id": "default",
                    "characters": [
                        {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}
                    ],
                },
            )
            check(response.status_code == 201, f"创建项目失败：HTTP {response.status_code} {response.text}")
            project_id = response.json()["meta"]["id"]
            project_dir = win_data / "books" / project_id
            check((project_dir / "book.json").is_file(), "项目 book.json 未落盘")

            shutil.copyfile(FIXTURES / "cover.png", project_dir / "pages" / "cover.png")
            for number in (1, 2):
                shutil.copyfile(
                    FIXTURES / "pages" / f"{number}.png",
                    project_dir / "pages" / f"{number:03d}.png",
                )

            for number in (1, 2):
                page = state["pages"][number - 1]
                payload = {
                    "animal_cn": page["animal_cn"],
                    "animal_en": page["animal_en"],
                    "visual_description": page["visual_description"],
                    "image_prompt": page["image_prompt"],
                    "transcript_cn": page["transcript_cn"],
                    "transcript_en": page["transcript_en"],
                    "image": f"pages/{number:03d}.png",
                    "status": {"script": "done", "image": "done", "audio": "pending"},
                }
                response = local_api.put(f"/projects/{project_id}/pages/{number}", json=payload)
                check(
                    response.status_code == 200,
                    f"写入第 {number} 页失败：HTTP {response.status_code} {response.text}",
                )

            book = local_api.get(f"/projects/{project_id}").json()
            check(book["meta"]["page_count"] == 3, "项目页数不是 3")
            check(book["pages"][0]["animal_cn"] == state["pages"][0]["animal_cn"], "第 1 页大纲未写入")
            check(book["pages"][1]["image"] == "pages/002.png", "第 2 页图片路径未写入")

            response = local_api.post(f"/projects/{project_id}/export", json={})
            check(response.status_code == 200, f"导出失败：HTTP {response.status_code} {response.text}")
            result = response.json()
            docx_path = Path(result["path"])
            check(docx_path.is_file(), f"导出返回的路径不存在：{docx_path}")
            check(result["pages"] == 3, f"导出页数应为 3，实际 {result['pages']}")
            problems = validate_docx(docx_path)
            check(not problems, f"validate_docx 未通过：{problems}")

            # 停掉在线实例，用不可达的云地址重启：账号应报中文错误，但项目与导出可用。
            local.stop()
            offline_port = free_port()
            offline_env = {**win_env_base, "WINPY_PORT": str(offline_port), "WINPY_CLOUD_URL": "http://127.0.0.1:1"}
            offline = UvicornProcess("win_py(offline)", "win_py", offline_port, offline_env, win_offline_log)
            offline.start()
            processes.append(offline)
            offline.wait_ready("/health")

            offline_api = httpx.Client(base_url=offline.base_url, timeout=30.0)
            clients.append(offline_api)
            offline_api.headers["X-Local-Token"] = state["local_token"]

            response = offline_api.get("/account")
            check(
                response.status_code >= 500,
                f"云端不可达时 /account 应返回错误，实际 {response.status_code}：{response.text}",
            )
            detail = str(response.json().get("detail") or "")
            check("云端" in detail, f"/account 的错误信息不是中文云端错误：{detail!r}")

            projects = offline_api.get("/projects")
            check(
                projects.status_code == 200,
                f"云端不可达时 /projects 应可用，实际 {projects.status_code}：{projects.text}",
            )
            check(
                any(item.get("id") == project_id for item in projects.json()),
                "离线 /projects 没有返回已有项目",
            )

            response = offline_api.post(f"/projects/{project_id}/export", json={})
            check(
                response.status_code == 200,
                f"云端不可达时导出失败：HTTP {response.status_code} {response.text}",
            )
            offline_path = Path(response.json()["path"])
            check(offline_path.is_file(), f"离线导出路径不存在：{offline_path}")
            problems = validate_docx(offline_path)
            check(not problems, f"离线导出 validate_docx 未通过：{problems}")

            state["offline_api"] = offline_api
            return (
                f"项目 {project_id[:8]}… 导出 {result['pages']} 页 docx 且自检通过；"
                f"云地址改为 127.0.0.1:1 后 /account 返回「{detail}」，/projects 与导出仍可用"
            )

        # ------------------------------------------------------------ 生成链路
        def generation_client() -> httpx.Client:
            """步骤 9 为了验证离线导出停掉了在线实例，这里重新拉起一个。"""
            existing = state.get("gen_api")
            if existing is not None:
                return existing
            port = free_port()
            env = {**win_env_base, "WINPY_PORT": str(port)}
            restarted = UvicornProcess(
                "win_py(online)", "win_py", port, env, temp_root / "win_py-online.log"
            )
            restarted.start()
            processes.append(restarted)
            restarted.wait_ready("/health")
            client = httpx.Client(base_url=restarted.base_url, timeout=30.0)
            clients.append(client)
            client.headers["X-Local-Token"] = state["local_token"]
            state["gen_api"] = client
            state["gen_local"] = restarted
            return client

        # ---------------------------------------------------------------- 步骤 10
        def step_generate_outline() -> str:
            client = generation_client()
            response = client.post(
                "/projects",
                json={
                    "title_cn": "森林里的朋友",
                    "title_en": "Friends in the Forest",
                    "page_count": 3,
                    "template_id": "peppa-zoo",
                    "template_version": 1,
                    "style_id": "default",
                    "characters": [
                        {"id": "peppa", "name_cn": "佩奇", "name_en": "Peppa"}
                    ],
                },
            )
            check(
                response.status_code == 201,
                f"创建生成项目失败：HTTP {response.status_code} {response.text}",
            )
            project_id = response.json()["meta"]["id"]
            project_dir = win_data / "books" / project_id
            check(project_dir.is_dir(), f"项目目录未创建：{project_dir}")
            state["gen_project_id"] = project_id
            state["gen_project_dir"] = project_dir

            before = consume_task_ids()
            response = client.post(
                f"/projects/{project_id}/generate/outline",
                json={
                    "theme": "森林里的朋友",
                    "page_count": 3,
                    "character_ids": ["peppa"],
                },
            )
            check(
                response.status_code == 200,
                f"生成大纲失败：HTTP {response.status_code} {response.text}",
            )

            book = load_book(project_dir)
            check(
                book["meta"]["page_count"] == 3,
                f"book.json 页数应为 3，实际 {book['meta']['page_count']}",
            )
            pages = book["pages"]
            check(len(pages) == 3, f"book.json 页面条目应为 3，实际 {len(pages)}")
            for page in pages:
                number = page["number"]
                check(
                    bool(str(page.get("image_prompt") or "").strip()),
                    f"第 {number} 页 image_prompt 为空",
                )
                check(
                    bool(str(page.get("transcript_cn") or "").strip()),
                    f"第 {number} 页 transcript_cn 为空",
                )
            animals = [page["animal_cn"] for page in pages]
            task_id = wait_new_consume(before)
            detail = record_billing(task_id, GEN_OUTLINE_COST, "text", "win_py 整本大纲")
            return (
                f"项目 {project_id[:8]}… 生成 3 页大纲（{', '.join(animals)}），"
                f"image_prompt / transcript_cn 已落盘；{detail}"
            )

        # ---------------------------------------------------------------- 步骤 11
        def step_generate_images() -> str:
            client = generation_client()
            project_id = state["gen_project_id"]
            project_dir = state["gen_project_dir"]

            before = consume_task_ids()
            response = client.post(f"/projects/{project_id}/generate/images")
            check(
                response.status_code == 202,
                f"提交整本生图失败：HTTP {response.status_code} {response.text}",
            )
            job_id = response.json()["job_id"]
            job = wait_job(client, job_id)
            check(
                sorted(job.get("pages_done") or []) == [1, 2, 3],
                f"生图完成页数不正确：{job.get('pages_done')}",
            )
            check(not (job.get("pages_failed") or []), f"生图存在失败页：{job.get('pages_failed')}")

            book = load_book(project_dir)
            for number in (1, 2, 3):
                path = project_dir / "pages" / f"{number:03d}.png"
                check(path.is_file(), f"缺少整本生图产物：{path}")
                content = path.read_bytes()
                check(
                    content.startswith(PNG_SIGNATURE),
                    f"{path.name} 的 PNG 魔数不正确：{content[:8]!r}",
                )
                page = book["pages"][number - 1]
                check(
                    page["status"]["image"] == "done",
                    f"第 {number} 页 status.image 应为 done，实际 {page['status']['image']}",
                )
                check(
                    page["image"] == f"pages/{number:03d}.png",
                    f"第 {number} 页 image 路径不正确：{page['image']}",
                )
            task_id = wait_new_consume(before)
            detail = record_billing(task_id, GEN_IMAGE_COST, "image", "win_py 整本生图")
            return (
                f"job {job_id[:8]}… 完成，pages/001.png–003.png 均为合法 PNG，"
                f"三页 status.image=done；{detail}"
            )

        # ---------------------------------------------------------------- 步骤 12
        def step_generate_audio() -> str:
            client = generation_client()
            project_id = state["gen_project_id"]
            project_dir = state["gen_project_dir"]

            before = consume_task_ids()
            response = client.post(f"/projects/{project_id}/generate/audio")
            check(
                response.status_code == 202,
                f"提交整本配音失败：HTTP {response.status_code} {response.text}",
            )
            job_id = response.json()["job_id"]
            job = wait_job(client, job_id)
            check(
                sorted(job.get("pages_done") or []) == [1, 2, 3],
                f"配音完成页数不正确：{job.get('pages_done')}",
            )
            check(not (job.get("pages_failed") or []), f"配音存在失败页：{job.get('pages_failed')}")

            book = load_book(project_dir)
            sizes = []
            for number in (1, 2, 3):
                path = project_dir / "audio" / f"{number:03d}.wav"
                sizes.append(assert_wav(path))
                page = book["pages"][number - 1]
                check(
                    page["status"]["audio"] == "done",
                    f"第 {number} 页 status.audio 应为 done，实际 {page['status']['audio']}",
                )
                check(
                    page["audio"] == f"audio/{number:03d}.wav",
                    f"第 {number} 页 audio 路径不正确：{page['audio']}",
                )
            task_id = wait_new_consume(before)
            detail = record_billing(task_id, GEN_TTS_COST, "tts", "win_py 整本配音")
            return (
                f"job {job_id[:8]}… 完成，audio/001.wav–003.wav 的 RIFF/WAVE 头正确"
                f"（{min(sizes)}–{max(sizes)} B），三页 status.audio=done；{detail}"
            )

        # ---------------------------------------------------------------- 步骤 13
        def step_export_generated() -> str:
            sys.path.insert(0, str(WIN_PY_DIR / "scripts"))
            from validate_docx import validate as validate_docx  # noqa: PLC0415

            client = generation_client()
            project_id = state["gen_project_id"]
            response = client.post(f"/projects/{project_id}/export", json={})
            check(
                response.status_code == 200,
                f"生成后导出失败：HTTP {response.status_code} {response.text}",
            )
            result = response.json()
            docx_path = Path(result["path"])
            check(docx_path.is_file(), f"导出返回的路径不存在：{docx_path}")
            check(result["pages"] == 3, f"导出页数应为 3，实际 {result['pages']}")
            problems = validate_docx(docx_path)
            check(not problems, f"生成后导出的 docx 未通过 validate_docx：{problems}")

            # 生成结束后，本地账号页应同步最终余额与累计用量。
            response = client.get("/account")
            check(response.status_code == 200, f"生成后 /account 失败：{response.text}")
            account = response.json()
            check(
                int(account["points_balance"]) == FINAL_BALANCE,
                f"生成后 /account 余额应为 {FINAL_BALANCE}，实际 {account['points_balance']}",
            )
            usage_view = account.get("usage") or {}
            check(
                int(usage_view.get("total_calls") or 0) == 10,
                f"生成后 /account 累计调用应为 10，实际 {usage_view}",
            )
            check(
                int(usage_view.get("total_points") or 0) == INITIAL_POINTS - FINAL_BALANCE,
                f"生成后 /account 累计积分不正确：{usage_view}",
            )

            response = client.get("/account/usage", params={"limit": 200})
            check(response.status_code == 200, f"本地 /account/usage 失败：{response.text}")
            check(
                int(response.json()["total"]) == 10,
                f"本地 /account/usage 应有 10 条明细，实际 {response.json()['total']}",
            )
            response = client.get("/account/ledger", params={"limit": 200})
            check(response.status_code == 200, f"本地 /account/ledger 失败：{response.text}")
            ledger = response.json()
            check(int(ledger["balance"]) == FINAL_BALANCE, "本地 /account/ledger 余额不同步")
            check(
                any(row.get("type") == "consume" for row in ledger["ledger"]),
                "本地 /account/ledger 缺少 consume 流水",
            )
            return (
                f"导出 {docx_path.name}（{docx_path.stat().st_size} B，{result['pages']} 页），"
                f"validate_docx 通过；/account 余额 {FINAL_BALANCE}、累计 10 条用量，"
                "usage/ledger 代理正常"
            )

        # ---------------------------------------------------------------- 步骤 14
        def step_admin_login() -> str:
            admin = httpx.Client(base_url=f"{server.base_url}/api/v1", timeout=30.0)
            clients.append(admin)

            for username, password, label in (
                (ADMIN_USERNAME, "wrong-password", "错误密码"),
                ("not-an-admin", ADMIN_PASSWORD, "错误用户名"),
            ):
                response = admin.post(
                    "/admin/login",
                    json={"username": username, "password": password},
                )
                check(
                    response.status_code == 401,
                    f"管理员登录（{label}）应返回 401，实际 {response.status_code}：{response.text}",
                )

            response = admin.post(
                "/admin/login",
                json={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
            )
            check(
                response.status_code == 200,
                f"管理员登录失败：HTTP {response.status_code} {response.text}",
            )
            body = response.json()
            check(bool(body.get("token")), "管理员登录响应缺少 token")
            check((body.get("user") or {}).get("role") == "admin", "管理员登录返回的角色不是 admin")
            admin.headers["Authorization"] = f"Bearer {body['token']}"
            state["admin"] = admin

            forbidden = api.get("/admin/users")
            check(
                forbidden.status_code == 403,
                f"设备账号访问 /admin/users 应返回 403，实际 {forbidden.status_code}：{forbidden.text}",
            )
            return "错误密码 / 错误用户名登录返回 401；admin/admin123 登录成功；设备 token 访问后台返回 403"

        # ---------------------------------------------------------------- 步骤 15
        def step_admin_views() -> str:
            admin = state["admin"]
            response = admin.get("/admin/users", params={"limit": 200})
            check(
                response.status_code == 200,
                f"/admin/users 失败：HTTP {response.status_code} {response.text}",
            )
            users = {int(row["id"]): row for row in response.json()["users"]}

            user_a = users.get(int(state["user_a"]))
            check(user_a is not None, "后台 /admin/users 查不到设备 A 的账号")
            check(
                int(user_a["points_balance"]) == FINAL_BALANCE,
                f"后台设备 A 余额应为 {FINAL_BALANCE}，实际 {user_a['points_balance']}",
            )
            check(
                int(user_a["usage_total_points"]) == INITIAL_POINTS - FINAL_BALANCE,
                f"后台设备 A 用量积分应为 {INITIAL_POINTS - FINAL_BALANCE}，"
                f"实际 {user_a['usage_total_points']}",
            )
            check(
                int(user_a["usage_total_calls"]) == 10,
                f"后台设备 A 用量条数应为 10，实际 {user_a['usage_total_calls']}",
            )

            user_b = users.get(int(state["user_b"]))
            check(user_b is not None, "后台 /admin/users 查不到设备 B 的账号")
            check(
                int(user_b["points_balance"]) == INITIAL_POINTS,
                f"设备 B 初始余额应为 {INITIAL_POINTS}，实际 {user_b['points_balance']}",
            )
            check(
                int(user_b["usage_total_calls"]) == 0,
                f"设备 B 不应有设备 A 的用量，实际 {user_b['usage_total_calls']}",
            )

            # 调整设备 B 的积分，用户侧 /userinfo 必须立即同步；再调回原值。
            for amount, expected in ((50, INITIAL_POINTS + 50), (-50, INITIAL_POINTS)):
                response = admin.post(
                    f"/admin/users/{state['user_b']}/points",
                    json={"amount": amount, "note": "集成测试积分调整"},
                )
                check(
                    response.status_code == 200,
                    f"管理员调整积分失败：HTTP {response.status_code} {response.text}",
                )
                check(
                    int(response.json()["points_balance"]) == expected,
                    f"调整 {amount:+d} 后后台余额应为 {expected}，实际 {response.json()}",
                )
                info_b = userinfo(api_b)
                check(
                    int(info_b["points_balance"]) == expected,
                    f"调整 {amount:+d} 后用户 /userinfo 余额应为 {expected}，"
                    f"实际 {info_b['points_balance']}",
                )

            response = admin.get("/admin/usage", params={"user_id": state["user_a"], "limit": 200})
            check(
                response.status_code == 200,
                f"/admin/usage 失败：HTTP {response.status_code} {response.text}",
            )
            usage_body = response.json()
            check(int(usage_body["total"]) == 10, f"/admin/usage 应有 10 条，实际 {usage_body['total']}")
            check(
                {row["modality"] for row in usage_body["usage"]} == {"text", "image", "tts"},
                "后台用量明细缺少 modality",
            )
            response = admin.get(
                "/admin/usage",
                params={"user_id": state["user_a"], "modality": "image", "limit": 200},
            )
            check(
                response.status_code == 200 and int(response.json()["total"]) == 4,
                f"/admin/usage 按 image 过滤应有 4 条，实际 {response.text}",
            )

            response = admin.get("/admin/usage/stats", params={"days": 7})
            check(
                response.status_code == 200,
                f"/admin/usage/stats 失败：HTTP {response.status_code} {response.text}",
            )
            stats = response.json()["items"]
            check(
                {row["modality"] for row in stats} == {"text", "image", "tts"},
                f"用量统计缺少 modality：{stats}",
            )
            check(
                sum(int(row["calls"]) for row in stats) == 10,
                f"用量统计 calls 合计应为 10，实际 {sum(int(row['calls']) for row in stats)}",
            )
            check(
                sum(int(row["points"]) for row in stats) == INITIAL_POINTS - FINAL_BALANCE,
                "用量统计 points 合计不正确",
            )

            response = admin.get("/admin/wallet", params={"user_id": state["user_a"], "limit": 200})
            check(
                response.status_code == 200,
                f"/admin/wallet 失败：HTTP {response.status_code} {response.text}",
            )
            wallet = response.json()
            check(int(wallet["total"]) == 7, f"设备 A 钱包流水应有 7 条，实际 {wallet['total']}")
            check(
                any(row.get("type") == "consume" for row in wallet["ledger"]),
                "后台钱包流水缺少 consume",
            )
            check(
                int(wallet["ledger"][0]["points_after"]) == FINAL_BALANCE,
                "后台钱包最新 points_after 与最终余额不一致",
            )
            return (
                f"后台查到设备 A 余额 {FINAL_BALANCE} / 10 条用量 / 7 条流水，"
                f"设备 B 余额 {INITIAL_POINTS}；调整 ±50 后用户侧同步"
            )

        # ---------------------------------------------------------------- 步骤 16
        def step_final_audit() -> str:
            info = userinfo()
            check(
                int(info["points_balance"]) == FINAL_BALANCE,
                f"最终余额应为 {FINAL_BALANCE}，实际 {info['points_balance']}",
            )
            info_b = userinfo(api_b)
            check(
                int(info_b["points_balance"]) == INITIAL_POINTS,
                f"设备 B 最终余额应回到 {INITIAL_POINTS}，实际 {info_b['points_balance']}",
            )

            rows = wallet_rows()
            consumes = [row for row in rows if row.get("type") == "consume"]
            counts = Counter(str(row.get("ref_task_id")) for row in consumes)
            duplicated = {task_id: count for task_id, count in counts.items() if count > 1}
            check(not duplicated, f"同一任务出现多条 consume（重复扣费）：{duplicated}")
            check(len(consumes) == 6, f"应有 6 条 consume，实际 {len(consumes)}")
            check(
                sum(int(row["amount_points"]) for row in rows) == FINAL_BALANCE,
                "钱包流水合计与最终余额不一致",
            )

            ledger_response = api.get("/credits/ledger")
            check(
                ledger_response.status_code == 200,
                f"查询 /credits/ledger 失败：{ledger_response.text}",
            )
            ledger = ledger_response.json()["ledger"]
            billed_ids = {item["task_id"] for item in state["billed"]}
            check(len(billed_ids) == 6, f"应记录 6 个计费任务，实际 {len(billed_ids)}")
            for task_id in billed_ids:
                task_rows = [row for row in ledger if row.get("task_id") == task_id]
                kinds = [row["kind"] for row in task_rows]
                check(kinds.count("reserve") == 1, f"任务 {task_id[:8]}… 预扣不唯一：{kinds}")
                check(kinds.count("settle") == 1, f"任务 {task_id[:8]}… 结算不唯一：{kinds}")
                check("refund" not in kinds, f"任务 {task_id[:8]}… 出现退款记录：{kinds}")
                settle = next(row for row in task_rows if row["kind"] == "settle")
                check(
                    int(settle["amount"]) == 0,
                    f"任务 {task_id[:8]}… 结算差额为 {settle['amount']}，存在多扣",
                )

            usage = usage_rows()
            check(len(usage) == 10, f"最终应有 10 条用量明细，实际 {len(usage)}")
            check(
                {row["task_id"] for row in usage} == billed_ids,
                "用量明细的任务 ID 与计费任务不一致",
            )
            modality_counts = Counter(row["modality"] for row in usage)
            check(
                dict(modality_counts) == {"text": 2, "image": 4, "tts": 4},
                f"用量 modality 分布不正确：{dict(modality_counts)}",
            )
            check(
                sum(int(row["points"]) for row in usage) == INITIAL_POINTS - FINAL_BALANCE,
                "用量明细积分合计与总扣费不一致",
            )
            return (
                f"6 个任务各 1 条 consume、无重复扣费；10 条用量明细（text/image/tts），"
                f"余额 {INITIAL_POINTS} - {INITIAL_POINTS - FINAL_BALANCE} = {FINAL_BALANCE}"
            )

        # ---------------------------------------------------------------- 步骤 17
        def step_cleanup_check() -> str:
            # 进程与临时目录由 finally 统一清理；这里只做最后的账号隔离确认。
            info_a = userinfo()
            info_b = userinfo(api_b)
            check(info_a["id"] != info_b["id"], "设备 A / B 最终解析到同一账号")
            check(
                info_a["device_id_masked"] != info_b["device_id_masked"],
                "设备 A / B 的掩码设备码相同",
            )
            check(
                int(info_a["points_balance"]) == FINAL_BALANCE
                and int(info_b["points_balance"]) == INITIAL_POINTS,
                "两个设备账号的最终余额不独立",
            )
            return (
                f"设备 A user#{info_a['id']} 余额 {info_a['points_balance']}，"
                f"设备 B user#{info_b['id']} 余额 {info_b['points_balance']}，互不影响"
            )

        steps = [
            ("设备 A 注册 / 幂等 / 取令牌 / userinfo", step_device_register),
            ("未知设备 device/token 404", step_unknown_device),
            ("设备 B 独立开户与独立积分", step_second_device),
            ("4 页大纲与 text 账本", step_outline),
            ("image 任务、PNG 资产与 image 账本", step_image_task),
            ("tts 任务、WAV 资产与 tts 账本", step_tts_task),
            ("钱包流水与用量明细汇总", step_wallet_usage),
            ("win_py 自动开户与 /account", step_local_account),
            ("win_py 导出 docx 与云端不可达离线导出", step_export_and_offline),
            ("建项目 + 3 页大纲落盘与账本", step_generate_outline),
            ("整本生图（3 页 PNG）与账本", step_generate_images),
            ("整本配音（3 页 WAV）与账本", step_generate_audio),
            ("生成后导出 docx、本地账号同步", step_export_generated),
            ("后台登录与权限", step_admin_login),
            ("后台用户 / 积分 / 用量 / 钱包", step_admin_views),
            ("最终账本核对（无重复扣费）", step_final_audit),
            ("双设备账号隔离", step_cleanup_check),
        ]

        for index, (label, func) in enumerate(steps, start=1):
            try:
                run_step(index, label, func)
            except Exception:  # noqa: BLE001
                for proc in processes:
                    print(proc.fail_detail())
                return 1

        print(f"INTEGRATION OK ({TOTAL_STEPS}/{TOTAL_STEPS})")
        return 0
    finally:
        for client in clients:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        for proc in reversed(processes):
            try:
                proc.stop()
            except Exception:  # noqa: BLE001
                pass
        for _ in range(10):
            shutil.rmtree(temp_root, ignore_errors=True)
            if not temp_root.exists():
                break
            time.sleep(0.2)


if __name__ == "__main__":
    raise SystemExit(main())

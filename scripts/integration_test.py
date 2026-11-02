#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端集成测试：server 云端 + win_py 本地服务。

用法：
    python scripts/integration_test.py

约束：
* 全程离线（MOCK_PROVIDERS=1），只依赖标准库 + httpx；
* 两个 uvicorn 都跑在随机空闲端口，数据库 / 资源 / 本地数据都放在临时目录；
* 结束时（含失败）一定 terminate 两个子进程并清理临时目录。

流程共 14 步：前 8 步覆盖账号 / 计费 / 单任务 / 本地导出，后 6 步把 win_py
的“登录 → 建项目 → 大纲 → 整本生图 → 整本配音 → 导出 → 积分核对”整条
生成链路跑通。每一步输出 [OK] / [FAIL]，全部通过时打印
``INTEGRATION OK (14/14)`` 并以 0 退出，否则以 1 退出。
"""

from __future__ import annotations

import json
import os
import re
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

TOTAL_STEPS = 14
PASSWORD = "secret123"
PNG_MAGIC = b"\x89PNG"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
INITIAL_BALANCE = 1000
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

    server_env = {
        **os.environ,
        "MOCK_PROVIDERS": "1",
        "DATABASE_URL": f"sqlite:///{db_path.as_posix()}",
        "ASSET_DIR": str(asset_dir),
        "JWT_SECRET": "test-secret",
        "MACHINE_SALT": "test-salt",
        "PYTHONUNBUFFERED": "1",
    }
    win_env_base = {
        **os.environ,
        "WINPY_PORT": str(win_port),
        "WINPY_DATA_DIR": str(win_data),
        "WINPY_TEMPLATES": str(PROGRAM_ROOT / "templates"),
        "WINPY_CLOUD_URL": f"http://127.0.0.1:{server_port}/api/v1",
        "PYTHONUNBUFFERED": "1",
    }

    server = UvicornProcess("server", "server", server_port, server_env, server_log)
    local = UvicornProcess("win_py", "win_py", win_port, win_env_base, win_log)

    try:
        print(f"[INFO] 临时目录：{temp_root}")
        print(f"[INFO] server 端口 {server_port}，win_py 端口 {win_port}")

        try:
            server.start()
            processes.append(server)
            server.wait_ready("/api/v1/health")
            local.start()
            processes.append(local)
            local.wait_ready("/health")
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] 0/{TOTAL_STEPS} 启动两个 uvicorn：{exc}")
            return 1

        api = httpx.Client(base_url=f"{server.base_url}/api/v1", timeout=30.0)
        clients.append(api)
        local_api = httpx.Client(base_url=local.base_url, timeout=30.0)
        clients.append(local_api)

        state: dict = {
            "tasks": {},
            "pages": [],
        }

        # ---------------------------------------------------------------- 步骤 1
        def step_register_login() -> str:
            email = f"it-{uuid.uuid4().hex[:10]}@example.com"
            response = api.post(
                "/auth/register", json={"email": email, "password": PASSWORD}
            )
            check(response.status_code == 201, f"注册失败：HTTP {response.status_code} {response.text}")
            registered = response.json()
            user_id = registered["user"]["id"]
            check(registered["user"]["role"] == "admin", "首个注册用户应自动成为管理员")

            response = api.post(
                "/auth/login",
                json={
                    "email": email,
                    "password": PASSWORD,
                    "machine_code": "machine-alpha",
                },
            )
            check(response.status_code == 200, f"登录失败：HTTP {response.status_code} {response.text}")
            token = response.json()["token"]
            check(response.json()["user"]["id"] == user_id, "登录返回的 user id 与注册不一致")
            api.headers["Authorization"] = f"Bearer {token}"

            response = api.get("/me")
            check(response.status_code == 200, f"/me 失败：HTTP {response.status_code} {response.text}")
            me = response.json()
            check(me["email"] == email, "/me 返回的邮箱不正确")
            check(me["role"] == "admin", "/me 应返回 admin 角色")
            check(me["balance"] == 0, f"新用户余额应为 0，实际 {me['balance']}")

            response = api.post(
                f"/admin/users/{user_id}/credits",
                json={"amount": 1000, "reason": "集成测试充值"},
            )
            check(
                response.status_code == 200,
                f"管理员充值失败：HTTP {response.status_code} {response.text}",
            )
            check(response.json()["balance"] == 1000, "充值后余额不是 1000")

            state.update(
                {
                    "user_id": user_id,
                    "email": email,
                    "token": token,
                    "machine": "machine-alpha",
                }
            )
            return f"首个用户 user#{user_id} 自动成为 admin，登录后经 /admin 接口充值 0 -> 1000"

        # ---------------------------------------------------------------- 步骤 2
        def step_machine_binding() -> str:
            response = api.post(
                "/auth/login",
                json={
                    "email": state["email"],
                    "password": PASSWORD,
                    "machine_code": "machine-beta",
                },
            )
            check(response.status_code == 409, f"换机登录应返回 409，实际 {response.status_code}：{response.text}")
            lowered = response.text.lower()
            check(
                "machine-alpha" not in lowered and "machine-beta" not in lowered,
                "409 响应泄露了原始机器码",
            )
            check(re.search(r"[0-9a-f]{64}", lowered) is None, "409 响应泄露了机器码哈希")
            # 原机器仍可登录。
            response = api.post(
                "/auth/login",
                json={
                    "email": state["email"],
                    "password": PASSWORD,
                    "machine_code": state["machine"],
                },
            )
            check(response.status_code == 200, "绑定后的原机器无法登录")
            return "同一账号换 machine_code 登录被拒绝（409），原机器仍可登录"

        # ---------------------------------------------------------------- 步骤 3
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
            check(body["balance"] == 980, f"大纲结算后余额应为 980，实际 {body['balance']}")

            state["pages"] = pages
            state["tasks"]["outline"] = body["task_id"]
            return f"4 页大纲（{', '.join(animals_cn)}），预扣/结算 20 积分"

        # ---------------------------------------------------------------- 步骤 4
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
            check(created["reserved"] == 10, f"image 任务预扣应为 10，实际 {created['reserved']}")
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
            return f"task {task_id[:8]}… 完成，下载 001.png（{len(response.content)} B，PNG 魔数正确）"

        # ---------------------------------------------------------------- 步骤 5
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
            check(created["reserved"] == 8, f"tts 任务预扣应为 8，实际 {created['reserved']}")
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
            return f"task {task_id[:8]}… 完成，下载 001.wav（{len(audio)} B，RIFF/WAVE 头正确）"

        # ---------------------------------------------------------------- 步骤 6
        def step_ledger() -> str:
            response = api.get("/credits/ledger")
            check(response.status_code == 200, f"查询流水失败：HTTP {response.status_code} {response.text}")
            body = response.json()
            rows = body["ledger"]
            check(len(rows) < 50, "流水条数超过接口上限，余额一致性检查不完整")
            kinds = {row["kind"] for row in rows}
            check("adjust" in kinds, f"流水缺少管理员充值记录：{kinds}")
            check("reserve" in kinds, f"流水缺少预扣记录：{kinds}")
            check("settle" in kinds, f"流水缺少结算记录：{kinds}")

            for name, task_id in state["tasks"].items():
                task_kinds = {row["kind"] for row in rows if row["task_id"] == task_id}
                check(
                    {"reserve", "settle"} <= task_kinds,
                    f"{name} 任务流水不完整：{task_kinds}",
                )

            total = sum(int(row["amount"]) for row in rows)
            check(
                total == body["balance"],
                f"余额与流水不一致：流水合计 {total}，接口余额 {body['balance']}",
            )
            check(body["balance"] == 962, f"最终余额应为 962，实际 {body['balance']}")
            check(
                all(int(row["balance_after"]) >= 0 for row in rows),
                "存在负余额的流水记录",
            )
            return f"{len(rows)} 条流水，3 个任务均有预扣+结算，余额 962 与流水合计一致"

        # ---------------------------------------------------------------- 步骤 7
        def step_insufficient() -> str:
            email = f"it-zero-{uuid.uuid4().hex[:10]}@example.com"
            response = api.post("/auth/register", json={"email": email, "password": PASSWORD})
            check(response.status_code == 201, f"注册第二个用户失败：HTTP {response.status_code} {response.text}")
            user_id = response.json()["user"]["id"]
            check(response.json()["user"]["role"] == "user", "第二个注册用户不应是管理员")

            response = api.post(
                "/auth/login",
                json={"email": email, "password": PASSWORD, "machine_code": "machine-gamma"},
            )
            check(response.status_code == 200, "第二个用户登录失败")
            token2 = response.json()["token"]
            check(response.json()["user"]["role"] == "user", "第二个用户登录后角色不是 user")

            forbidden = api.get(
                "/admin/users",
                headers={"Authorization": f"Bearer {token2}"},
            )
            check(
                forbidden.status_code == 403,
                f"普通用户访问 /admin/users 应返回 403，实际 {forbidden.status_code}：{forbidden.text}",
            )

            # 用 admin 接口先加 10 再减 10，显式把余额归零。
            for amount in (10, -10):
                response = api.post(
                    f"/admin/users/{user_id}/credits",
                    json={"amount": amount, "reason": "集成测试清零"},
                )
                check(
                    response.status_code == 200,
                    f"管理员调整余额失败：HTTP {response.status_code} {response.text}",
                )
            check(response.json()["balance"] == 0, f"清零后余额应为 0，实际 {response.json()['balance']}")

            response = api.get("/me", headers={"Authorization": f"Bearer {token2}"})
            check(response.status_code == 200, "第二个用户查询 /me 失败")
            check(response.json()["balance"] == 0, "第二个用户余额不为 0")

            response = api.post(
                "/tasks",
                json={
                    "type": "image",
                    "payload": {"pages": [{"number": 1, "image_prompt": "一只大象"}]},
                },
                headers={"Authorization": f"Bearer {token2}"},
            )
            check(
                response.status_code == 402,
                f"余额不足应返回 402，实际 {response.status_code}：{response.text}",
            )
            check("积分不足" in response.text, f"402 错误信息应为中文余额提示：{response.text}")

            response = api.get("/me", headers={"Authorization": f"Bearer {token2}"})
            check(response.json()["balance"] == 0, "402 后余额被改动")
            return f"普通用户 user#{user_id} 访问 /admin/users 返回 403；余额清零后建任务返回 402，余额仍为 0"

        # ---------------------------------------------------------------- 步骤 8
        def step_win_py_export() -> str:
            sys.path.insert(0, str(WIN_PY_DIR / "scripts"))
            from validate_docx import validate as validate_docx  # noqa: PLC0415

            token_path = win_data / "local_token"
            deadline = time.time() + 10
            while not token_path.is_file() and time.time() < deadline:
                time.sleep(0.05)
            check(token_path.is_file(), "win_py 没有生成本地访问令牌")
            local_token = token_path.read_text(encoding="utf-8").strip()
            local_api.headers["X-Local-Token"] = local_token
            state["local_token"] = local_token

            response = local_api.get("/health")
            check(response.status_code == 200, f"win_py /health 失败：HTTP {response.status_code}")

            # 角色库 + 参考音色（用 fixtures/voice.wav）。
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

            # 停掉原进程，用不可达的云地址重启，验证离线导出。
            local.stop()
            offline_port = free_port()
            offline_env = {**win_env_base, "WINPY_PORT": str(offline_port), "WINPY_CLOUD_URL": "http://127.0.0.1:1"}
            offline = UvicornProcess("win_py(offline)", "win_py", offline_port, offline_env, win_offline_log)
            offline.start()
            processes.append(offline)
            offline.wait_ready("/health")

            offline_api = httpx.Client(base_url=offline.base_url, timeout=30.0)
            clients.append(offline_api)
            offline_api.headers["X-Local-Token"] = local_token
            settings = offline_api.get("/settings")
            check(settings.status_code == 200, "离线模式读取 /settings 失败")
            check(
                settings.json()["cloud_base_url"] == "http://127.0.0.1:1",
                f"离线云地址未生效：{settings.json()['cloud_base_url']}",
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

            return (
                f"项目 {project_id[:8]}… 写入 2 页大纲并导出 {result['pages']} 页 docx，"
                "validate_docx 通过；云地址改为 127.0.0.1:1 重启后仍可导出"
            )

        # ------------------------------------------------------------ 生成链路
        def generation_client() -> httpx.Client:
            """步骤 8 为了验证离线导出停掉了在线实例，这里重新拉起一个。"""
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

        # ---------------------------------------------------------------- 步骤 9
        def step_cloud_login() -> str:
            client = generation_client()
            response = client.post(
                "/cloud/login",
                json={
                    "email": state["email"],
                    "password": PASSWORD,
                    "machine_code": state["machine"],
                },
            )
            check(
                response.status_code == 200,
                f"win_py 登录云端失败：HTTP {response.status_code} {response.text}",
            )
            body = response.json()
            check(bool(body.get("token")), "云端登录响应缺少 token")
            check(
                (body.get("user") or {}).get("email") == state["email"],
                f"云端登录返回的邮箱不一致：{body.get('user')}",
            )

            response = client.get("/settings")
            check(
                response.status_code == 200,
                f"读取 /settings 失败：HTTP {response.status_code} {response.text}",
            )
            settings = response.json()
            check(
                settings.get("cloud_logged_in") is True,
                f"/settings 的 cloud_logged_in 应为 true，实际 {settings.get('cloud_logged_in')!r}",
            )
            session_user = settings.get("session_user") or {}
            check(
                session_user.get("email") == state["email"],
                f"/settings 的 session_user 不正确：{session_user}",
            )
            return f"win_py 以 {state['email']} 登录云端，/settings 返回 cloud_logged_in=true"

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
            return (
                f"项目 {project_id[:8]}… 生成 3 页大纲（{', '.join(animals)}），"
                "image_prompt / transcript_cn 均已落盘"
            )

        # ---------------------------------------------------------------- 步骤 11
        def step_generate_images() -> str:
            client = generation_client()
            project_id = state["gen_project_id"]
            project_dir = state["gen_project_dir"]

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
            return (
                f"job {job_id[:8]}… 完成，pages/001.png–003.png 均为合法 PNG，"
                "book.json 三页 status.image=done"
            )

        # ---------------------------------------------------------------- 步骤 12
        def step_generate_audio() -> str:
            client = generation_client()
            project_id = state["gen_project_id"]
            project_dir = state["gen_project_dir"]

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
            return (
                f"job {job_id[:8]}… 完成，audio/001.wav–003.wav 的 RIFF/WAVE 头正确"
                f"（{min(sizes)}–{max(sizes)} B），三页 status.audio=done"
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
            return (
                f"导出 {docx_path.name}（{docx_path.stat().st_size} B，{result['pages']} 页），"
                "validate_docx 通过"
            )

        # ---------------------------------------------------------------- 步骤 14
        def step_credit_audit() -> str:
            response = api.get("/credits/ledger")
            check(
                response.status_code == 200,
                f"查询积分流水失败：HTTP {response.status_code} {response.text}",
            )
            body = response.json()
            rows = body["ledger"]
            check(len(rows) < 50, "流水条数达到接口上限，无法完整核对扣费")

            reserve_counts = Counter(
                row["task_id"] for row in rows if row["kind"] == "reserve"
            )
            duplicated = {
                task_id: count for task_id, count in reserve_counts.items() if count > 1
            }
            check(not duplicated, f"同一任务出现多条预扣（重复扣费）：{duplicated}")

            known = set(state["tasks"].values())
            new_task_ids = {
                row["task_id"]
                for row in rows
                if row["task_id"] and row["task_id"] not in known
            }
            check(
                len(new_task_ids) == 3,
                f"生成链路应新增 3 个云端任务（大纲/生图/配音），实际 {len(new_task_ids)}",
            )

            new_reserves = []
            for task_id in new_task_ids:
                task_rows = [row for row in rows if row["task_id"] == task_id]
                kinds = [row["kind"] for row in task_rows]
                check(kinds.count("reserve") == 1, f"任务 {task_id[:8]}… 预扣不唯一：{kinds}")
                check(kinds.count("settle") == 1, f"任务 {task_id[:8]}… 结算不唯一：{kinds}")
                check("refund" not in kinds, f"任务 {task_id[:8]}… 出现退款记录：{kinds}")
                settle = next(row for row in task_rows if row["kind"] == "settle")
                check(
                    settle["amount"] == 0,
                    f"任务 {task_id[:8]}… 结算差额为 {settle['amount']}，存在多扣",
                )
                reserve = next(row for row in task_rows if row["kind"] == "reserve")
                new_reserves.append(-reserve["amount"])
            check(
                sorted(new_reserves) == [15, 24, 30],
                f"大纲/生图/配音预扣应为 15/24/30，实际 {sorted(new_reserves)}",
            )

            spent = sum(
                -row["amount"] for row in rows if row["kind"] == "reserve"
            )
            check(
                body["balance"] == INITIAL_BALANCE - spent,
                f"余额应为 {INITIAL_BALANCE} - {spent} = {INITIAL_BALANCE - spent}，"
                f"实际 {body['balance']}",
            )
            check(
                sum(int(row["amount"]) for row in rows) == body["balance"],
                "流水合计与余额不一致",
            )
            check(
                body["balance"] == 893,
                f"全部任务结算后余额应为 893，实际 {body['balance']}",
            )
            all_tasks = {row["task_id"] for row in rows if row["kind"] == "reserve"}
            check(len(all_tasks) == 6, f"应有 6 个计费任务，实际 {len(all_tasks)}")
            return (
                f"6 个任务各 1 条预扣、无重复扣费；花费 {spent}，余额 "
                f"{INITIAL_BALANCE} - {spent} = {body['balance']}，与流水合计一致"
            )

        steps = [
            ("注册（首个用户即管理员）/ 登录 / 余额", step_register_login),
            ("换机登录 409", step_machine_binding),
            ("4 页大纲", step_outline),
            ("image 任务与 PNG 资产", step_image_task),
            ("tts 任务与 WAV 资产", step_tts_task),
            ("积分流水与余额一致", step_ledger),
            ("普通用户 403 / 余额不足 402", step_insufficient),
            ("win_py 项目与 docx 导出（含离线）", step_win_py_export),
            ("win_py 登录云端", step_cloud_login),
            ("建项目 + 3 页大纲落盘", step_generate_outline),
            ("整本生图（3 页 PNG）", step_generate_images),
            ("整本配音（3 页 WAV）", step_generate_audio),
            ("生成后导出 docx 并自检", step_export_generated),
            ("积分流水核对（无重复扣费）", step_credit_audit),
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

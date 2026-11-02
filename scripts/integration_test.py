#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端集成测试：server 云端 + win_py 本地服务。

用法：
    python scripts/integration_test.py

约束：
* 全程离线（MOCK_PROVIDERS=1），只依赖标准库 + httpx；
* 两个 uvicorn 都跑在随机空闲端口，数据库 / 资源 / 本地数据都放在临时目录；
* 结束时（含失败）一定 terminate 两个子进程并清理临时目录。

流程共 8 步，每一步输出 [OK] / [FAIL]，全部通过时打印
``INTEGRATION OK (8/8)`` 并以 0 退出，否则以 1 退出。
"""

from __future__ import annotations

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

TOTAL_STEPS = 8
PASSWORD = "secret123"
PNG_MAGIC = b"\x89PNG"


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

        steps = [
            ("注册（首个用户即管理员）/ 登录 / 余额", step_register_login),
            ("换机登录 409", step_machine_binding),
            ("4 页大纲", step_outline),
            ("image 任务与 PNG 资产", step_image_task),
            ("tts 任务与 WAV 资产", step_tts_task),
            ("积分流水与余额一致", step_ledger),
            ("普通用户 403 / 余额不足 402", step_insufficient),
            ("win_py 项目与 docx 导出（含离线）", step_win_py_export),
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

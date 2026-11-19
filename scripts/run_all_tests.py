#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性跑完所有模块测试。

注意：`server/app` 与 `win_py/app` 是同名顶层包，放在同一个 pytest 进程里会互相
覆盖（先进入 sys.path 的那个生效），所以这里按项目分别起子进程。

    python scripts/run_all_tests.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NPM = shutil.which("npm") or shutil.which("npm.cmd") or "npm"
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
PYTHON = str(VENV_PYTHON) if VENV_PYTHON.is_file() else sys.executable

PYTHON_SUITES = [
    ("shared", [PYTHON, "-m", "pytest", "shared/tests", "-q"]),
    ("scripts", [PYTHON, "-m", "pytest", "scripts/tests", "-q"]),
    ("server", [PYTHON, "-m", "pytest", "server/tests", "-q"]),
    ("win_py", [PYTHON, "-m", "pytest", "win_py/tests", "-q"]),
    ("standalone", [PYTHON, "-m", "pytest", "standalone/tests", "-q"]),
]

NODE_SUITES = [
    ("admin_web", ROOT / "admin_web", f'"{NPM}" test -- --run'),
    ("win_app", ROOT / "win_app", f'"{NPM}" test -- --run'),
]


def run(name: str, command, cwd: Path | None = None, shell: bool = False) -> bool:
    print(f"\n=== {name} ===")
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd or ROOT),
            capture_output=True,
            text=True,
            timeout=900,
            shell=shell,
        )
    except FileNotFoundError:
        print(f"[跳过] {name}: 找不到命令 {command}")
        return True
    except subprocess.TimeoutExpired:
        print(f"[失败] {name}: 超时")
        return False

    output = ((completed.stdout or "") + (completed.stderr or "")).strip().splitlines()
    for line in output[-8:]:
        print("  " + line)
    ok = completed.returncode == 0
    print(f"[{'通过' if ok else '失败'}] {name}")
    return ok


def main() -> int:
    results: list[tuple[str, bool]] = []

    for name, command in PYTHON_SUITES:
        results.append((name, run(name, command)))

    for name, cwd, command in NODE_SUITES:
        if not (cwd / "package.json").is_file():
            print(f"\n[跳过] {name}: 尚未创建")
            continue
        if not (cwd / "node_modules").is_dir():
            print(f"\n[跳过] {name}: 未安装依赖（npm install）")
            continue
        results.append((name, run(name, command, cwd, shell=True)))

    print("\n=== 汇总 ===")
    for name, ok in results:
        print(f"  [{'OK' if ok else 'FAIL'}] {name}")
    failed = [name for name, ok in results if not ok]
    if failed:
        print(f"\n失败：{', '.join(failed)}")
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""路径与 win_py 复用入口。

`standalone` 不复制项目库 / 角色库 / 模板 / 导出逻辑，而是在导入 `app.*`
之前把 ``program/win_py`` 放进 ``sys.path``，直接复用其中的实现。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: program/standalone/standalone
PACKAGE_DIR = Path(__file__).resolve().parent
#: program/standalone
PROJECT_ROOT = PACKAGE_DIR.parent
#: program
PROGRAM_ROOT = PROJECT_ROOT.parent
#: 被复用的 win_py 项目
WIN_PY_ROOT = PROGRAM_ROOT / "win_py"

DEFAULT_PORT = 8766


def ensure_win_py_path() -> Path:
    """把 win_py 根目录插入 sys.path，之后才能 import app.*。"""
    if not WIN_PY_ROOT.is_dir():
        raise RuntimeError(f"找不到要复用的 win_py 目录：{WIN_PY_ROOT}")
    value = str(WIN_PY_ROOT)
    if value not in sys.path:
        sys.path.insert(0, value)
    return WIN_PY_ROOT


ensure_win_py_path()


def default_data_dir() -> Path:
    """单用户数据目录：默认复用 program/win_py/data，可用 STANDALONE_DATA_DIR / WINPY_DATA_DIR 覆盖。"""
    raw = (os.environ.get("STANDALONE_DATA_DIR") or os.environ.get("WINPY_DATA_DIR") or "").strip()
    if raw:
        return Path(raw).resolve()
    # 开发环境与 win_py 共用同一套 books/characters，win_app 切换模式不会丢项目。
    return (WIN_PY_ROOT / "data").resolve()


def default_template_root() -> Path:
    """模板沿用 program/templates，可用 STANDALONE_TEMPLATES / WINPY_TEMPLATES 覆盖。"""
    raw = (os.environ.get("STANDALONE_TEMPLATES") or os.environ.get("WINPY_TEMPLATES") or "").strip()
    return Path(raw).resolve() if raw else (PROGRAM_ROOT / "templates").resolve()


def default_port() -> int:
    raw = (os.environ.get("STANDALONE_PORT") or os.environ.get("WINPY_PORT") or "").strip()
    if not raw:
        return DEFAULT_PORT
    try:
        port = int(raw)
    except ValueError:
        return DEFAULT_PORT
    return port if 1 <= port <= 65535 else DEFAULT_PORT

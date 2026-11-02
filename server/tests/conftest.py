"""pytest 公共配置：临时 SQLite + 临时资源目录 + 离线 provider。"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="diandushu-server-test-"))
_DB_PATH = _TMP / "app.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH.as_posix()}"
os.environ["ASSET_DIR"] = str(_TMP / "assets")
os.environ["JWT_SECRET"] = "test-jwt-secret-0123456789abcdef0123456789"
os.environ["MACHINE_SALT"] = "test-machine-salt"
os.environ["MOCK_PROVIDERS"] = "1"
os.environ["ASSET_TTL_HOURS"] = "24"
os.environ["CLEANUP_INTERVAL_SECONDS"] = "3600"
os.environ["NEWAPI_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import engine, init_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    """每个用例使用全新空库，保证“首个注册用户”语义可独立验证。"""
    engine.dispose()
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{_DB_PATH}{suffix}").unlink(missing_ok=True)
    shutil.rmtree(_TMP / "assets", ignore_errors=True)
    init_db()
    with TestClient(app) as test_client:
        yield test_client


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)

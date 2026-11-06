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
os.environ["VOICE_DIR"] = str(_TMP / "voices")
os.environ["JWT_SECRET"] = "test-jwt-secret-0123456789abcdef0123456789"
os.environ["MACHINE_SALT"] = "test-machine-salt"
os.environ["MOCK_PROVIDERS"] = "1"
os.environ["ASSET_TTL_HOURS"] = "24"
os.environ["CLEANUP_INTERVAL_SECONDS"] = "3600"
os.environ["NEWAPI_KEY"] = ""
os.environ["NEWAPI_ADMIN_TOKEN"] = ""
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin123"
os.environ["INITIAL_POINTS"] = "1000"
os.environ["POINTS_PER_YUAN"] = "100"
os.environ["NEWAPI_QUOTA_PER_UNIT"] = "500000"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import engine, init_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    """每个用例使用全新空库，保证设备开户与管理员种子可独立验证。"""
    engine.dispose()
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(f"{_DB_PATH}{suffix}").unlink(missing_ok=True)
    shutil.rmtree(_TMP / "assets", ignore_errors=True)
    init_db()
    with TestClient(app) as test_client:
        yield test_client


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)

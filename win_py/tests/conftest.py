"""win_py M1 测试公共夹具。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

WIN_PY = Path(__file__).resolve().parents[1]
for _path in (WIN_PY, WIN_PY / "scripts"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from app.main import create_app  # noqa: E402

TOKEN = "test-local-token"
TEMPLATES = WIN_PY.parent / "templates"
OFFLINE_CLOUD = "http://127.0.0.1:9/api/v1"


@pytest.fixture
def local_app(tmp_path):
    return create_app(
        data_dir=tmp_path / "data",
        token=TOKEN,
        template_root=TEMPLATES,
        cloud_base_url=OFFLINE_CLOUD,
    )


@pytest.fixture
def client(local_app):
    with TestClient(local_app) as test_client:
        test_client.headers.update({"X-Local-Token": TOKEN})
        yield test_client

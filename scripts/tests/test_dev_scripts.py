"""开发脚本：两个 Python 服务都要支持热更新。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"


def _text(name: str) -> str:
    return (SCRIPTS / name).read_text(encoding="utf-8-sig")


def test_server_runner_enables_reload() -> None:
    text = _text("run_server.ps1")

    assert "--reload" in text
    assert "--reload-dir" in text
    assert "NoReload" in text


def test_winpy_runner_enables_reload() -> None:
    text = _text("run_winpy.ps1")

    assert "--reload" in text
    assert "--reload-dir" in text
    assert "NoReload" in text


def test_reload_watches_app_packages_only() -> None:
    """只监听 app 包，避免 data/、templates/ 的写入触发重启。"""

    for name in ("run_server.ps1", "run_winpy.ps1"):
        text = _text(name)
        reload_line = next(
            line for line in text.splitlines() if "--reload-dir" in line
        )
        assert "app" in reload_line
        assert "data" not in reload_line
        assert "templates" not in reload_line


def test_start_dev_keeps_reload_on() -> None:
    text = (ROOT / "start_dev.ps1").read_text(encoding="utf-8-sig")

    assert "-NoReload" not in text

"""standalone 测试公共夹具。

把 standalone 项目根加入 sys.path，保证可以直接 `python -m pytest tests`。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PROGRAM_ROOT = ROOT.parent
TEMPLATES = PROGRAM_ROOT / "templates"
TOKEN = "standalone-test-token"

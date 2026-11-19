"""命令行入口：``python -m standalone``。"""

from __future__ import annotations

import argparse
import os
import sys

import uvicorn

from . import paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="standalone",
        description="点读书单用户本地服务：复用本地项目/角色/模板，直接调用本机配置的模型。",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("STANDALONE_HOST", "127.0.0.1"),
        help="监听地址，默认 127.0.0.1",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=paths.default_port(),
        help=f"监听端口，默认 {paths.DEFAULT_PORT}（可用 STANDALONE_PORT 覆盖）",
    )
    parser.add_argument("--data-dir", default=None, help="数据目录，默认 standalone/data")
    parser.add_argument("--templates", default=None, help="模板目录，默认 program/templates")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # 延迟导入：--help 不触碰 win_py 与模型配置。
    from .app import create_app

    application = create_app(args.data_dir, template_root=args.templates)
    uvicorn.run(application, host=args.host, port=int(args.port))
    return 0


if __name__ == "__main__":
    sys.exit(main())

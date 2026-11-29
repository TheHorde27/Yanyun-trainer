"""Local-only FastAPI server launcher (defaults strictly to 127.0.0.1)."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import webbrowser
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from yanyun_optimizer.adapters.ocr import create_ocr_provider
from yanyun_optimizer.cli.app import DEFAULT_RULES_DIR
from yanyun_optimizer.web.app import DEFAULT_STATIC_DIR, create_app

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def default_user_db_path() -> Path:
    """Return user-data SQLite path strictly outside the Git repository."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "YanyunOptimizer" / "yanyun.db"
    return Path.home() / ".local" / "share" / "yanyun-optimizer" / "yanyun.db"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="yanyun-web",
        description="Yanyun Optimizer 本地 Web 服务（默认仅监听 127.0.0.1，零遥测纯离线）",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    parser.add_argument(
        "--allow-lan",
        action="store_true",
        help="显式允许监听非环回地址（默认禁止以防局域网暴露）",
    )
    parser.add_argument("--db", type=Path, default=None, help="本地 SQLite 数据库路径")
    parser.add_argument("--rules-dir", type=Path, default=DEFAULT_RULES_DIR)
    parser.add_argument("--static-dir", type=Path, default=DEFAULT_STATIC_DIR)
    parser.add_argument(
        "--ocr-mode",
        choices=["auto", "rapidocr", "windows", "disabled"],
        default=None,
        help="本地 OCR 模式（默认 auto：优先 RapidOCR -> Windows 离线 OCR -> 手录降级）",
    )
    parser.add_argument("--open-browser", action="store_true", help="启动后自动打开本机浏览器")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.host not in LOOPBACK_HOSTS and not args.allow_lan:
        print(
            f"ERROR: Refusing to bind non-loopback host '{args.host}' without --allow-lan. "
            "Default host is 127.0.0.1.",
            file=sys.stderr,
        )
        return 2

    db_path = args.db if args.db is not None else default_user_db_path()
    provider = create_ocr_provider(args.ocr_mode)
    app = create_app(
        db_path=db_path,
        rules_dir=args.rules_dir,
        ocr_provider=provider,
        static_dir=args.static_dir,
    )
    url = f"http://{args.host}:{args.port}"
    print(f"[Yanyun Optimizer] Local server starting at {url}")
    print(f"[Yanyun Optimizer] SQLite DB: {db_path}")
    st = provider.status()
    print(
        f"[Yanyun Optimizer] Local OCR: available={st.available} "
        f"({st.provider_name}: {st.reason})"
    )
    print("[Yanyun Optimizer] Real 115-tier sample status: PENDING_REAL_DATA_CAPTURE")

    if args.open_browser:
        def _open() -> None:
            time.sleep(1.0)
            webbrowser.open(url)

        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

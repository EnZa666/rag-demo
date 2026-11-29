"""Run the app locally without auto-reload, on an event loop that works on Windows.

On Windows, plain `uvicorn` (and `main.py`) runs on asyncio's default
ProactorEventLoop. psycopg's async connection pool can't use that loop, so the
app fails at startup. This script runs the same app on a SelectorEventLoop on
Windows and on the default loop elsewhere. Use it for local eval runs.

Usage (from the repo root, like main.py; load_config() reads .env there):
  uv run python scripts/serve_local.py              # 127.0.0.1:8000
  uv run python scripts/serve_local.py --port 8001

The chat widget is built from widget/ and not committed. Build it first, or
/widget/* returns 404:
  cd widget && npm ci && npm run build
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Callable, Sequence

import uvicorn

_ROOT = Path(__file__).parent.parent


def loop_factory(platform: str = sys.platform) -> Callable[[], asyncio.AbstractEventLoop] | None:
    """SelectorEventLoop on Windows; None (asyncio's default loop) elsewhere."""
    return asyncio.SelectorEventLoop if platform == "win32" else None


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the app locally (works on Windows).")
    parser.add_argument("--host", default="127.0.0.1", help="Default: 127.0.0.1.")
    parser.add_argument("--port", type=int, default=8000, help="Default: 8000.")
    parser.add_argument("--log-level", default="info", help="uvicorn log level (default: info).")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    sys.path.insert(0, str(_ROOT))  # so "src.api.app" imports from any directory
    config = uvicorn.Config(
        "src.api.app:app", host=args.host, port=args.port, log_level=args.log_level
    )
    with asyncio.Runner(loop_factory=loop_factory()) as runner:
        runner.run(uvicorn.Server(config).serve())


if __name__ == "__main__":
    main()

"""scripts/serve_local.py: event-loop choice and argument defaults (no server started)."""
from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent / "scripts" / "serve_local.py"


@pytest.fixture
def serve_local():
    spec = importlib.util.spec_from_file_location("serve_local", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def test_windows_uses_selector_event_loop(serve_local):
    assert serve_local.loop_factory("win32") is asyncio.SelectorEventLoop


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_other_platforms_use_default_loop(serve_local, platform):
    assert serve_local.loop_factory(platform) is None


def test_defaults_bind_localhost_8000(serve_local):
    args = serve_local.parse_args([])
    assert (args.host, args.port, args.log_level) == ("127.0.0.1", 8000, "info")


def test_port_override(serve_local):
    assert serve_local.parse_args(["--port", "8001"]).port == 8001

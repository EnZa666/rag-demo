"""scripts/eval.py: --api-key / CHAT_API_KEY handling (PER-8, AC-7)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

_EVAL_PATH = Path(__file__).parent.parent / "scripts" / "eval.py"

RECORD = {
    "id": "q1",
    "query": "How do returns work?",
    "corpus_id": "customer_support",
    "expect_citations": False,
}


@pytest.fixture
def eval_module(monkeypatch):
    spec = importlib.util.spec_from_file_location("eval_script", _EVAL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    return module


@pytest.fixture
def transport(eval_module, monkeypatch):
    """Route every httpx.Client the script builds through a recording mock transport."""
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(
            200,
            json={"answer": "Within 30 days.", "citations": [], "refusal": False,
                  "escalated": False, "request_id": "r"},
        )

    real_client = httpx.Client

    def client_factory(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(eval_module.httpx, "Client", client_factory)
    monkeypatch.setattr(eval_module, "load_dataset", lambda: [RECORD])
    return sent


def _run(eval_module, monkeypatch, *argv: str) -> None:
    monkeypatch.setattr(sys, "argv", ["eval.py", *argv])
    eval_module.main()


def test_api_key_flag_sends_bearer_header(eval_module, transport, monkeypatch, capsys):
    monkeypatch.delenv("CHAT_API_KEY", raising=False)
    _run(eval_module, monkeypatch, "--api-key", "flag-key")
    assert len(transport) == 1
    assert transport[0].url.path == "/chat"
    assert transport[0].headers["Authorization"] == "Bearer flag-key"
    assert "Total          1/1" in capsys.readouterr().out


def test_api_key_defaults_to_env(eval_module, transport, monkeypatch):
    monkeypatch.setenv("CHAT_API_KEY", "env-key")
    _run(eval_module, monkeypatch)
    assert [r.headers["Authorization"] for r in transport] == ["Bearer env-key"]


def test_missing_api_key_exits_before_any_request(eval_module, transport, monkeypatch, capsys):
    monkeypatch.delenv("CHAT_API_KEY", raising=False)
    with pytest.raises(SystemExit) as exc:
        _run(eval_module, monkeypatch)
    assert exc.value.code != 0
    assert "--api-key" in capsys.readouterr().err
    assert transport == []

"""scripts/eval.py: --api-key handling (PER-8), rate-limit pacing / 429 retry, cp1252-safe output."""
from __future__ import annotations

import importlib.util
import io
import os
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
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


# ── Rate-limit pacing ──────────────────────────────────────────────────────


OK_BODY = {"answer": "Within 30 days.", "citations": [], "refusal": False,
           "escalated": False, "request_id": "r"}


@pytest.fixture
def scripted(eval_module, monkeypatch):
    """Mock transport replaying scripted responses; records requests and sleeps (no real sleeps)."""
    state: dict = {"responses": [], "sent": [], "sleeps": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["sent"].append(request)
        if state["responses"]:
            return state["responses"].pop(0)
        return httpx.Response(200, json=OK_BODY)

    real_client = httpx.Client
    monkeypatch.setattr(
        eval_module.httpx, "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    # Frozen clock: each pacer wait sleeps the full interval. Sleeps are recorded, not real.
    monkeypatch.setattr(eval_module.time, "monotonic", lambda: 1000.0)
    monkeypatch.setattr(eval_module.time, "sleep", state["sleeps"].append)
    monkeypatch.setenv("CHAT_API_KEY", "k")
    return state


def _records(n: int) -> list[dict]:
    return [dict(RECORD, id=f"q{i}") for i in range(n)]


def test_default_pacing_stays_under_20_per_minute(eval_module):
    assert eval_module.configured_requests_per_minute() == 20  # config/config.yaml
    interval = eval_module.pacing_interval(20)
    assert interval > 3.0
    assert 60.0 / interval < 20


def test_configured_rate_reads_yaml_and_falls_back(eval_module, tmp_path):
    cfg = tmp_path / "config.yaml"
    cfg.write_text("rate_limit:\n  requests_per_minute: 7\n", encoding="utf-8")
    assert eval_module.configured_requests_per_minute(cfg) == 7
    cfg.write_text("llm: {}\n", encoding="utf-8")
    assert eval_module.configured_requests_per_minute(cfg) == 20
    assert eval_module.configured_requests_per_minute(tmp_path / "missing.yaml") == 20


def test_pacer_sleeps_only_the_remaining_interval(eval_module):
    now = [0.0]
    sleeps: list[float] = []

    def sleep(s: float) -> None:
        sleeps.append(s)
        now[0] += s

    pacer = eval_module.Pacer(3.0, clock=lambda: now[0], sleep=sleep)
    pacer.wait()            # first request: no wait
    now[0] += 1.0           # request took 1s
    pacer.wait()            # waits the remaining 2s
    now[0] += 5.0           # slow request: already past the interval
    pacer.wait()            # no wait
    assert sleeps == [pytest.approx(2.0)]


def test_main_paces_requests_from_rate_flag(eval_module, scripted, monkeypatch):
    monkeypatch.setattr(eval_module, "load_dataset", lambda: _records(3))
    _run(eval_module, monkeypatch, "--rate", "30")
    assert len(scripted["sent"]) == 3
    # Two waits between three requests, each >= 60/30 s.
    assert len(scripted["sleeps"]) == 2
    assert all(s >= 2.0 for s in scripted["sleeps"])


def test_main_pacing_defaults_to_config_rate(eval_module, scripted, monkeypatch):
    monkeypatch.setattr(eval_module, "load_dataset", lambda: _records(2))
    _run(eval_module, monkeypatch)
    assert scripted["sleeps"] == [pytest.approx(eval_module.pacing_interval(20))]


# ── Retry on 429 ───────────────────────────────────────────────────────────


def test_429_retry_honors_retry_after_seconds(eval_module, scripted, monkeypatch, capsys):
    monkeypatch.setattr(eval_module, "load_dataset", lambda: [RECORD])
    scripted["responses"] = [httpx.Response(429, headers={"Retry-After": "7"}, json={})]
    _run(eval_module, monkeypatch)
    assert len(scripted["sent"]) == 2
    assert scripted["sleeps"] == [7.0]
    assert "Total          1/1" in capsys.readouterr().out


def test_429_retry_honors_retry_after_http_date(eval_module):
    when = datetime.now(timezone.utc) + timedelta(seconds=30)
    resp = httpx.Response(429, headers={"Retry-After": format_datetime(when, usegmt=True)})
    assert 25.0 <= eval_module.retry_after_seconds(resp, 0) <= 30.0


def test_429_without_retry_after_uses_exponential_backoff(eval_module, scripted, monkeypatch):
    monkeypatch.setattr(eval_module, "load_dataset", lambda: [RECORD])
    scripted["responses"] = [httpx.Response(429, json={}) for _ in range(3)]
    _run(eval_module, monkeypatch)
    assert len(scripted["sent"]) == 4
    assert scripted["sleeps"] == [2.0, 4.0, 8.0]


def test_429_gives_up_after_max_retries(eval_module, scripted, monkeypatch, capsys):
    monkeypatch.setattr(eval_module, "load_dataset", lambda: [RECORD])
    scripted["responses"] = [httpx.Response(429, json={}) for _ in range(10)]
    _run(eval_module, monkeypatch, "--max-retries", "2")
    assert len(scripted["sent"]) == 3
    out = capsys.readouterr()
    assert "429" in out.err
    assert "Total          0/1" in out.out


@pytest.mark.parametrize("value", ["-1", "-5"])
def test_negative_max_retries_rejected_at_parse_time(
    eval_module, scripted, monkeypatch, capsys, value
):
    with pytest.raises(SystemExit) as exc:
        _run(eval_module, monkeypatch, "--max-retries", value)
    assert exc.value.code == 2
    assert "--max-retries" in capsys.readouterr().err
    assert scripted["sent"] == []


def test_non_integer_max_retries_rejected(eval_module, scripted, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        _run(eval_module, monkeypatch, "--max-retries", "abc")
    assert exc.value.code == 2
    assert scripted["sent"] == []


def test_zero_max_retries_accepted(eval_module, scripted, monkeypatch, capsys):
    monkeypatch.setattr(eval_module, "load_dataset", lambda: [RECORD])
    scripted["responses"] = [httpx.Response(429, json={})]
    _run(eval_module, monkeypatch, "--max-retries", "0")
    assert len(scripted["sent"]) == 1
    assert scripted["sleeps"] == []
    assert "Total          0/1" in capsys.readouterr().out


def _mock_client(responses: list[httpx.Response]) -> tuple[httpx.Client, list]:
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return responses.pop(0) if responses else httpx.Response(200, json=OK_BODY)

    return httpx.Client(transport=httpx.MockTransport(handler)), sent


def test_send_question_negative_max_retries_makes_one_attempt(eval_module):
    client, sent = _mock_client([])
    sleeps: list[float] = []
    result = eval_module.send_question(
        client, "http://x", RECORD, max_retries=-3, sleep=sleeps.append
    )
    assert result == OK_BODY
    assert len(sent) == 1
    assert sleeps == []


def test_send_question_negative_max_retries_raises_http_error_not_unbound(eval_module):
    client, sent = _mock_client([httpx.Response(429, json={})])
    sleeps: list[float] = []
    with pytest.raises(httpx.HTTPStatusError):
        eval_module.send_question(
            client, "http://x", RECORD, max_retries=-1, sleep=sleeps.append
        )
    assert len(sent) == 1
    assert sleeps == []


@pytest.mark.parametrize("header", ["nan", "NaN", "inf", "-inf", "Infinity", "-1", "-0.5"])
@pytest.mark.parametrize("attempt", [0, 2])
def test_unusable_retry_after_falls_back_to_default_backoff(eval_module, header, attempt):
    resp = httpx.Response(429, headers={"Retry-After": header})
    assert eval_module.retry_after_seconds(resp, attempt) == 2.0 ** (attempt + 1)


def test_large_retry_after_is_capped(eval_module):
    resp = httpx.Response(429, headers={"Retry-After": "1e9"})
    assert eval_module.retry_after_seconds(resp, 0) == 60.0


def test_retry_after_zero_is_honored(eval_module):
    resp = httpx.Response(429, headers={"Retry-After": "0"})
    assert eval_module.retry_after_seconds(resp, 0) == 0.0


def test_429_with_nan_retry_after_retries_with_backoff(eval_module, scripted, monkeypatch, capsys):
    monkeypatch.setattr(eval_module, "load_dataset", lambda: [RECORD])
    scripted["responses"] = [httpx.Response(429, headers={"Retry-After": "nan"}, json={})]
    _run(eval_module, monkeypatch)
    assert len(scripted["sent"]) == 2
    assert scripted["sleeps"] == [2.0]
    assert "Total          1/1" in capsys.readouterr().out


# ── cp1252-safe console output ────────────────────────────────────────────


def _cp1252_stream() -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="\n")


def test_unsafe_cp1252_stream_would_crash():
    """Control: a raw cp1252 stream rejects the script's check marks."""
    with pytest.raises(UnicodeEncodeError):
        print("✓", file=_cp1252_stream())


def test_main_output_is_safe_on_cp1252_stdout(eval_module, transport, monkeypatch):
    stdout, stderr = _cp1252_stream(), _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    monkeypatch.setenv("CHAT_API_KEY", "k")
    _run(eval_module, monkeypatch)
    stdout.flush()
    text = stdout.buffer.getvalue().decode("cp1252")
    assert "Total          1/1" in text
    assert "✓" not in text and "?" in text  # replaced, not crashed on


def test_print_table_under_piped_cp1252_subprocess():
    """Real interpreter with PYTHONIOENCODING=cp1252 and piped stdout/stderr."""
    code = textwrap.dedent(f"""
        import importlib.util, sys
        spec = importlib.util.spec_from_file_location("eval_script", {str(_EVAL_PATH)!r})
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        m.make_output_safe()
        base = dict(citations=[], question="q?", answer="ok")
        m.print_table([
            dict(base, id="q1", score_type="answerable", **{{"pass": True}}),
            dict(base, id="q2", score_type="refusal", **{{"pass": False}}),
        ])
        print("\\u2713 done", file=sys.stderr)
    """)
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    proc = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, env=env, timeout=60
    )
    assert proc.returncode == 0, proc.stderr.decode("cp1252", "replace")
    assert "Total          1/2" in proc.stdout.decode("cp1252")
    assert b"? done" in proc.stderr

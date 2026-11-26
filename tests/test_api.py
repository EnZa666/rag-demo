"""API hardening: /admin/upload corpus_id allow-list, /health pool reuse, /chat rate limit
and /chat API-key auth."""
from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api import app as app_module

ADMIN_KEY = "test-admin-key"
GRAPH_STATE = {"answer": "a", "citations": [], "request_id": "r"}


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture
def client(app_config):
    """TestClient without lifespan (no DB); app state is populated by hand."""
    app_module._app_state.clear()
    app_module._app_state.update(config=app_config, vector_store=MagicMock(), graph=MagicMock())
    app_module.limiter.reset()
    yield TestClient(app_module.app)
    app_module._app_state.clear()
    app_module.limiter.reset()
    if hasattr(app_module.app.state, "pool"):
        del app_module.app.state.pool


# ── /admin/upload ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "corpus_id",
    ["unknown_corpus", "../../etc", "../customer_support", "customer_support/../../x", ""],
)
def test_upload_rejects_invalid_corpus_id(client, corpus_id, tmp_path):
    with patch.object(app_module, "_ROOT", tmp_path):
        resp = client.post(
            "/admin/upload",
            params={"corpus_id": corpus_id},
            files={"file": ("doc.md", b"# Title\n\nbody", "text/markdown")},
            headers={"X-Admin-Key": ADMIN_KEY},
        )
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Invalid corpus_id"
    # Nothing was written anywhere under the (patched) repo root.
    assert list(tmp_path.rglob("*")) == []
    app_module._app_state["vector_store"].add_documents.assert_not_called()


def test_upload_checks_corpus_id_before_reading_file(client):
    with patch("starlette.datastructures.UploadFile.read", new_callable=AsyncMock) as read:
        resp = client.post(
            "/admin/upload",
            params={"corpus_id": "../../etc"},
            files={"file": ("doc.md", b"x", "text/markdown")},
            headers={"X-Admin-Key": ADMIN_KEY},
        )
    assert resp.status_code == 400
    read.assert_not_called()


def test_upload_accepts_valid_corpus_id(client, tmp_path):
    body = b"---\ntitle: T\ndoc_id: t\ncorpus: hr_portal\n---\n\n## S\n\nSome content.\n"
    with patch.object(app_module, "_ROOT", tmp_path):
        resp = client.post(
            "/admin/upload",
            params={"corpus_id": "hr_portal"},
            files={"file": ("doc.md", body, "text/markdown")},
            headers={"X-Admin-Key": ADMIN_KEY},
        )
    assert resp.status_code == 200, resp.text
    assert (tmp_path / "data" / "corpus" / "hr_portal" / "doc.md").read_bytes() == body
    app_module._app_state["vector_store"].add_documents.assert_called_once()


def test_upload_wrong_admin_key_still_403(client):
    resp = client.post(
        "/admin/upload",
        params={"corpus_id": "hr_portal"},
        files={"file": ("doc.md", b"x", "text/markdown")},
        headers={"X-Admin-Key": "wrong"},
    )
    assert resp.status_code == 403


# ── /health ───────────────────────────────────────────────────────────────────

def _fake_pool(conn):
    pool = MagicMock()

    @asynccontextmanager
    async def connection():
        yield conn

    pool.connection = MagicMock(side_effect=connection)
    return pool


def test_health_uses_shared_pool(client):
    conn = MagicMock()
    conn.execute = AsyncMock()
    client.app.state.pool = _fake_pool(conn)
    with patch("psycopg.connect") as direct_connect:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "db": "ok"}
    client.app.state.pool.connection.assert_called_once()
    conn.execute.assert_awaited_once_with("SELECT 1")
    direct_connect.assert_not_called()


def test_health_reports_db_error(client, caplog):
    conn = MagicMock()
    conn.execute = AsyncMock(side_effect=RuntimeError("boom"))
    client.app.state.pool = _fake_pool(conn)
    with caplog.at_level(logging.ERROR, logger=app_module.logger.name):
        resp = client.get("/health")
    assert resp.status_code == 200
    # AC-11: the DB error text is not returned to the (unauthenticated) caller...
    assert resp.json() == {"status": "ok", "db": "error"}
    assert "detail" not in resp.json()
    assert "boom" not in resp.text
    # ...but it is logged on the server.
    assert any(
        r.levelno == logging.ERROR and "boom" in r.getMessage() for r in caplog.records
    )


# ── /chat rate limit ──────────────────────────────────────────────────────────

def test_chat_rate_limit_reads_config(app_config):
    app_module._app_state["config"] = replace(
        app_config, rate_limit=replace(app_config.rate_limit, requests_per_minute=7)
    )
    try:
        assert app_module._chat_rate_limit() == "7/minute"
    finally:
        app_module._app_state.clear()


def test_chat_rate_limit_enforced_from_config(client, app_config):
    app_module._app_state["config"] = replace(
        app_config, rate_limit=replace(app_config.rate_limit, requests_per_minute=2)
    )
    headers = bearer(app_config.chat_api_key)
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
        codes = [
            client.post("/chat", json={"query": "hi"}, headers=headers).status_code
            for _ in range(3)
        ]
    assert codes == [200, 200, 429]


# ── /chat API-key auth (PER-8) ────────────────────────────────────────────────

@pytest.mark.parametrize("scheme", ["Bearer", "bearer"])
def test_chat_with_api_key_returns_answer(client, app_config, scheme):
    """AC-6."""
    headers = {"Authorization": f"{scheme} {app_config.chat_api_key}"}
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)) as graph:
        resp = client.post("/chat", json={"query": "hi"}, headers=headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["answer"] == "a"
    graph.assert_awaited_once()


def _bad_auth_headers(key: str) -> dict[str, dict[str, str]]:
    return {
        "no header": {},
        "wrong key": bearer("wrong-key"),
        "empty bearer": {"Authorization": "Bearer "},
        "key prefix": bearer(key[:-1]),
        "key with suffix": bearer(key + "x"),
        "basic scheme": {"Authorization": f"Basic {key}"},
        "raw key, no scheme": {"Authorization": key},
        "admin key": bearer(ADMIN_KEY),
    }


@pytest.mark.parametrize("case", list(_bad_auth_headers("k")))
def test_chat_rejects_missing_or_wrong_key(client, app_config, case):
    """AC-8 (key cases): 401 + WWW-Authenticate: Bearer, graph never called."""
    headers = _bad_auth_headers(app_config.chat_api_key)[case]
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)) as graph:
        resp = client.post("/chat", json={"query": "hi"}, headers=headers)
    assert resp.status_code == 401
    assert resp.json() == {"detail": "Not authenticated"}
    assert resp.headers["WWW-Authenticate"] == "Bearer"
    graph.assert_not_called()


def test_chat_auth_runs_before_rate_limit(client, app_config):
    """Unauthenticated requests do not use up the caller's rate limit."""
    app_module._app_state["config"] = replace(
        app_config, rate_limit=replace(app_config.rate_limit, requests_per_minute=2)
    )
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
        rejected = [
            client.post("/chat", json={"query": "hi"}, headers=bearer("wrong")).status_code
            for _ in range(5)
        ]
        authed = [
            client.post(
                "/chat", json={"query": "hi"}, headers=bearer(app_config.chat_api_key)
            ).status_code
            for _ in range(3)
        ]
    assert rejected == [401] * 5
    assert authed == [200, 200, 429]


def test_chat_key_compared_in_constant_time(client, app_config):
    with (
        patch("hmac.compare_digest", wraps=hmac.compare_digest) as compare,
        patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)),
    ):
        resp = client.post("/chat", json={"query": "hi"}, headers=bearer(app_config.chat_api_key))
    assert resp.status_code == 200
    compare.assert_called_once_with(
        app_config.chat_api_key.encode(), app_config.chat_api_key.encode()
    )


def test_upload_admin_key_compared_in_constant_time(client):
    """AC-13: a wrong X-Admin-Key is still 403, checked with hmac.compare_digest."""
    with patch("hmac.compare_digest", wraps=hmac.compare_digest) as compare:
        resp = client.post(
            "/admin/upload",
            params={"corpus_id": "hr_portal"},
            files={"file": ("doc.md", b"x", "text/markdown")},
            headers={"X-Admin-Key": "wrong"},
        )
    assert resp.status_code == 403
    compare.assert_called_once_with(b"wrong", ADMIN_KEY.encode())


def test_chat_key_never_logged(client, app_config, caplog):
    """AC-14 (key part): neither the real key nor a rejected one reaches the logs."""
    wrong = "wrong-key-that-must-not-be-logged"
    caplog.set_level(logging.DEBUG)
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
        ok = client.post("/chat", json={"query": "hi"}, headers=bearer(app_config.chat_api_key))
        bad = client.post("/chat", json={"query": "hi"}, headers=bearer(wrong))
        missing = client.post("/chat", json={"query": "hi"})
    assert (ok.status_code, bad.status_code, missing.status_code) == (200, 401, 401)
    assert "POST /chat rejected" in caplog.text  # the rejections were logged...
    assert app_config.chat_api_key not in caplog.text  # ...without any credential
    assert wrong not in caplog.text

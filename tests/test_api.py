"""API hardening: /admin/upload corpus_id allow-list, /health pool reuse, /chat rate limit,
/chat API-key auth, session tokens (POST /auth/session, token auth on /chat), CORS
(PER-15), and the removed /ws route (PER-63)."""
from __future__ import annotations

import base64
import hmac
import importlib
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.api import app as app_module
from src.api import session_token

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


@pytest.mark.parametrize(
    ("style", "first_content"),
    [("section", "S\n\nSome content."), ("titled", "T — S\n\nSome content.")],
)
def test_upload_chunks_with_the_configured_style(client, tmp_path, style, first_content):
    """PER-41: /admin/upload chunks the way the table it writes to was chunked."""
    config = app_module._app_state["config"]
    app_module._app_state["config"] = replace(
        config, vector_store=replace(config.vector_store, chunking=style)
    )
    body = b"---\ntitle: T\ndoc_id: t\ncorpus: hr_portal\n---\n\n# T\n\n## S\n\nSome content.\n"
    with patch.object(app_module, "_ROOT", tmp_path):
        resp = client.post(
            "/admin/upload",
            params={"corpus_id": "hr_portal"},
            files={"file": ("doc.md", body, "text/markdown")},
            headers={"X-Admin-Key": ADMIN_KEY},
        )
    assert resp.status_code == 200, resp.text
    [docs], _ = app_module._app_state["vector_store"].add_documents.call_args
    contents = [d.page_content for d in docs]
    # "section" keeps the heading-only Overview chunk; "titled" drops it.
    assert contents[-1] == first_content
    assert len(contents) == (2 if style == "section" else 1)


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


def test_health_uses_shared_pool(client, monkeypatch):
    monkeypatch.delenv("BUILD_COMMIT", raising=False)
    conn = MagicMock()
    conn.execute = AsyncMock()
    client.app.state.pool = _fake_pool(conn)
    with patch("psycopg.connect") as direct_connect:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok", "db": "ok", "commit": "unknown", "retrieval": {"top_k": 5},
    }
    client.app.state.pool.connection.assert_called_once()
    conn.execute.assert_awaited_once_with("SELECT 1")
    direct_connect.assert_not_called()


def test_health_reports_db_error(client, caplog, monkeypatch):
    monkeypatch.delenv("BUILD_COMMIT", raising=False)
    conn = MagicMock()
    conn.execute = AsyncMock(side_effect=RuntimeError("boom"))
    client.app.state.pool = _fake_pool(conn)
    with caplog.at_level(logging.ERROR, logger=app_module.logger.name):
        resp = client.get("/health")
    assert resp.status_code == 200
    # AC-11: the DB error text is not returned to the (unauthenticated) caller...
    assert resp.json() == {
        "status": "ok", "db": "error", "commit": "unknown", "retrieval": {"top_k": 5},
    }
    assert "detail" not in resp.json()
    assert "boom" not in resp.text
    # ...but it is logged on the server.
    assert any(
        r.levelno == logging.ERROR and "boom" in r.getMessage() for r in caplog.records
    )


def _ok_pool():
    conn = MagicMock()
    conn.execute = AsyncMock()
    return _fake_pool(conn)


def test_health_reports_build_commit_and_top_k(client, monkeypatch):
    """PER-44: /health shows which build runs and its retrieval.top_k."""
    sha = "6a3d518775319cb424aeeca126bff0fc9a0528f4"
    monkeypatch.setenv("BUILD_COMMIT", sha)
    client.app.state.pool = _ok_pool()
    body = client.get("/health").json()
    assert body["commit"] == sha
    assert body["retrieval"] == {"top_k": 5}


def test_health_top_k_follows_config(client, app_config):
    app_module._app_state["config"] = replace(
        app_config, retrieval=replace(app_config.retrieval, top_k=12)
    )
    client.app.state.pool = _ok_pool()
    assert client.get("/health").json()["retrieval"] == {"top_k": 12}


@pytest.mark.parametrize(
    "value", ["", "unknown", "   ", "not-a-sha", "abc12", "sk-live-0123456789", "a" * 41]
)
def test_health_commit_unknown_unless_a_sha(client, monkeypatch, value):
    """Local runs have no BUILD_COMMIT; anything that isn't a hex SHA reads as unknown,
    so a mistaken value (even a secret) is never echoed by the public /health."""
    monkeypatch.setenv("BUILD_COMMIT", value)
    client.app.state.pool = _ok_pool()
    resp = client.get("/health")
    assert resp.json()["commit"] == "unknown"
    if value.strip():
        assert value.strip() not in resp.text or value.strip() == "unknown"


def test_health_exposes_no_other_config(client, monkeypatch):
    """Only status, db, commit and retrieval.top_k: no secrets, no other settings."""
    monkeypatch.setenv("BUILD_COMMIT", "abcdef1")
    client.app.state.pool = _ok_pool()
    body = client.get("/health").json()
    assert set(body) == {"status", "db", "commit", "retrieval"}
    assert set(body["retrieval"]) == {"top_k"}
    config = app_module._app_state["config"]
    for secret in (config.chat_api_key, config.session_token_secret, config.admin_api_key):
        assert secret and secret not in json.dumps(body)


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


# ── POST /auth/session and session tokens on /chat (PER-10) ───────────────────
# Sign and verify are never mocked here; only the clock and the graph are.

SID = "widget-session-1"
T0 = 1_800_000_000


@pytest.fixture
def clock(monkeypatch):
    """Injectable clock for the token module: set clock.t to move time."""

    class Clock:
        t = T0

    monkeypatch.setattr(session_token, "now", lambda: Clock.t)
    return Clock


def _get_token(client, session_id: str = SID) -> dict:
    resp = client.post("/auth/session", json={"session_id": session_id})
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.parametrize("session_id", [SID, "a", "A-z-0-9", "x" * 128])
def test_session_token_issued(client, app_config, clock, session_id):
    """AC-1: a token and an expiry ttl seconds ahead, no credential needed."""
    body = _get_token(client, session_id)
    assert set(body) == {"token", "expires_at"}
    assert body["expires_at"] == T0 + app_config.auth.session_token_ttl_seconds == T0 + 1800
    # The issued token is a real one for that session.
    session_token.verify_token(body["token"], app_config.session_token_secret, session_id)


@pytest.mark.parametrize(
    "payload",
    [
        {"session_id": ""},
        {"session_id": "x" * 129},
        {"session_id": "has space"},
        {"session_id": "under_score"},
        {"session_id": "../etc"},
        {"session_id": "a.b"},
        {"session_id": "café"},
        {"session_id": "line\nbreak"},
        {"session_id": "trailing-newline\n"},
        {"session_id": 123},
        {},
    ],
)
def test_session_token_rejects_bad_session_id(client, payload):
    resp = client.post("/auth/session", json=payload)
    assert resp.status_code == 422
    assert "token" not in resp.json()


def test_session_token_rate_limit_reads_config(app_config):
    app_module._app_state["config"] = replace(
        app_config, auth=replace(app_config.auth, token_requests_per_minute=3)
    )
    try:
        assert app_module._token_rate_limit() == "3/minute"
    finally:
        app_module._app_state.clear()


def test_session_token_rate_limited(client, app_config):
    """AC-10: with token_requests_per_minute = 2, the third request gets 429."""
    app_module._app_state["config"] = replace(
        app_config, auth=replace(app_config.auth, token_requests_per_minute=2)
    )
    codes = [
        client.post("/auth/session", json={"session_id": f"s-{i}"}).status_code
        for i in range(3)
    ]
    assert codes == [200, 200, 429]


def test_chat_with_session_token_returns_answer(client, clock):
    token = _get_token(client)["token"]
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)) as graph:
        resp = client.post(
            "/chat", json={"query": "hi", "session_id": SID}, headers=bearer(token)
        )
    assert resp.status_code == 200, resp.text
    assert resp.json()["answer"] == "a"
    graph.assert_awaited_once()
    assert graph.await_args.args[1].session_id == SID


def test_chat_with_session_token_just_before_expiry(client, app_config, clock):
    token = _get_token(client)["token"]
    clock.t = T0 + app_config.auth.session_token_ttl_seconds - 1
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
        resp = client.post(
            "/chat", json={"query": "hi", "session_id": SID}, headers=bearer(token)
        )
    assert resp.status_code == 200


def _tamper_signature(token: str) -> str:
    payload, sig = token.split(".")
    return payload + "." + ("A" if sig[0] != "A" else "B") + sig[1:]


def _tamper_payload(token: str) -> str:
    """A payload with a far-off expiry, keeping the original signature."""
    _, sig = token.split(".")
    forged = json.dumps({"sid": SID, "exp": T0 + 10**6}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(forged).rstrip(b"=").decode() + "." + sig


def _bad_token_requests(token: str, ttl: int) -> dict[str, tuple[str, str, int]]:
    """case → (bearer credential, body session_id, clock time)."""
    return {
        "malformed token": ("not-a-token", SID, T0),
        "malformed token, two dots": (token + ".x", SID, T0),
        "tampered signature": (_tamper_signature(token), SID, T0),
        "tampered payload": (_tamper_payload(token), SID, T0),
        "expired token": (token, SID, T0 + ttl),
        "long expired token": (token, SID, T0 + ttl + 3600),
        "token for another session": (token, "widget-session-2", T0),
        "token with empty session_id": (token, "", T0),
    }


@pytest.mark.parametrize("case", list(_bad_token_requests("a.b", 1)))
def test_chat_rejects_bad_session_token(client, app_config, clock, case):
    """AC-8 (token cases): 401 + WWW-Authenticate: Bearer, graph never called."""
    token = _get_token(client)["token"]
    credential, session_id, t = _bad_token_requests(
        token, app_config.auth.session_token_ttl_seconds
    )[case]
    clock.t = t
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)) as graph:
        resp = client.post(
            "/chat", json={"query": "hi", "session_id": session_id}, headers=bearer(credential)
        )
    assert resp.status_code == 401
    assert resp.json() == {"detail": "Not authenticated"}
    assert resp.headers["WWW-Authenticate"] == "Bearer"
    graph.assert_not_called()


def test_chat_with_api_key_still_creates_session_id(client, app_config):
    """With the API key, an empty session_id is still replaced by a new one."""
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)) as graph:
        resp = client.post(
            "/chat", json={"query": "hi", "session_id": ""}, headers=bearer(app_config.chat_api_key)
        )
    assert resp.status_code == 200
    assert graph.await_args.args[1].session_id  # a fresh session_id was created


def test_bad_session_token_does_not_use_rate_limit(client, app_config, clock):
    app_module._app_state["config"] = replace(
        app_config, rate_limit=replace(app_config.rate_limit, requests_per_minute=2)
    )
    token = _get_token(client)["token"]
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
        rejected = [
            client.post(
                "/chat", json={"query": "hi", "session_id": "other"}, headers=bearer(token)
            ).status_code
            for _ in range(5)
        ]
        authed = [
            client.post(
                "/chat", json={"query": "hi", "session_id": SID}, headers=bearer(token)
            ).status_code
            for _ in range(3)
        ]
    assert rejected == [401] * 5
    assert authed == [200, 200, 429]


def test_session_token_never_logged(client, app_config, clock, caplog):
    """AC-14 (token part): neither issued, rejected nor accepted tokens reach the logs."""
    caplog.set_level(logging.DEBUG)
    token = _get_token(client)["token"]
    tampered = _tamper_signature(token)
    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
        ok = client.post("/chat", json={"query": "hi", "session_id": SID}, headers=bearer(token))
        bad = client.post(
            "/chat", json={"query": "hi", "session_id": SID}, headers=bearer(tampered)
        )
        other = client.post(
            "/chat", json={"query": "hi", "session_id": "other"}, headers=bearer(token)
        )
        clock.t = T0 + app_config.auth.session_token_ttl_seconds
        expired = client.post(
            "/chat", json={"query": "hi", "session_id": SID}, headers=bearer(token)
        )
    assert [r.status_code for r in (ok, bad, other, expired)] == [200, 401, 401, 401]
    assert "POST /chat rejected" in caplog.text
    for secret in (token, tampered, token.split(".")[1], app_config.session_token_secret):
        assert secret not in caplog.text


# ── /ws is gone (PER-63) ──────────────────────────────────────────────────────
# Chat is HTTP only (POST /chat and POST /chat/stream). A WebSocket handshake
# to the old path finds no route and is closed before accept.


def test_ws_route_is_gone(client, app_config):
    """AC-6: a WebSocket connect to /ws/abc fails, and no WebSocket route exists."""
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/abc", subprotocols=["bearer", app_config.chat_api_key]):
            pass
    assert not [r for r in app_module.app.routes if getattr(r, "path", "").startswith("/ws")]


# ── Sample page and widget bundle (PER-14) ────────────────────────────────────


def test_root_serves_sample_page_with_widget_snippet(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert "Meridian Labs" in resp.text
    assert '<script type="module" src="/widget/rag-widget.js" data-rag-widget' in resp.text
    # PER-28: the demo page shows the "Join demo Slack workspace" footer link.
    assert (
        'data-slack-join-url="https://join.slack.com/t/aiincubationlabs/shared_invite/'
        in resp.text
    )
    # Nothing is loaded from a CDN.
    assert "cdnjs" not in resp.text


@pytest.mark.parametrize(
    "path",
    [
        "/widget/rag-widget.js",
        "/widget/rag-widget.css",
        "/static/sample.css",
    ],
)
def test_widget_bundle_and_sample_assets_are_served(client, path):
    resp = client.get(path)
    assert resp.status_code == 200
    expected = "text/css" if path.endswith(".css") else "javascript"
    assert expected in resp.headers["content-type"]


# ── CORS (PER-15) ─────────────────────────────────────────────────────────────
# The real CORSMiddleware runs; nothing about it is mocked.

CLIENT_ORIGIN = "https://www.client.com"
OTHER_ORIGIN = "https://evil.example"


@pytest.fixture
def app_with_cors(monkeypatch, app_config):
    """Rebuild src.api.app with CORS_ALLOWED_ORIGINS set; yields a factory.

    The middleware is added when the module is imported, so each value needs
    a fresh import. The module is rebuilt without the variable afterwards.
    """

    def build(value: str | None) -> TestClient:
        if value is None:
            monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
        else:
            monkeypatch.setenv("CORS_ALLOWED_ORIGINS", value)
        importlib.reload(app_module)
        app_module._app_state.update(
            config=app_config, vector_store=MagicMock(), graph=MagicMock()
        )
        app_module.limiter.reset()
        return TestClient(app_module.app)

    yield build
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    importlib.reload(app_module)


def _preflight(client: TestClient, path: str, origin: str, headers: str) -> Any:
    return client.options(
        path,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": headers,
        },
    )


PREFLIGHTS = [("/auth/session", "content-type"), ("/chat", "authorization,content-type")]


@pytest.mark.parametrize("value", [None, ""])
@pytest.mark.parametrize("path,req_headers", PREFLIGHTS)
def test_cors_empty_list_sends_no_cors_headers(app_with_cors, clock, value, path, req_headers):
    """AC-11: no list → no Access-Control-Allow-Origin, for preflight or POST."""
    client = app_with_cors(value)
    resp = _preflight(client, path, CLIENT_ORIGIN, req_headers)
    assert "access-control-allow-origin" not in resp.headers
    post = client.post("/auth/session", json={"session_id": SID}, headers={"Origin": CLIENT_ORIGIN})
    assert post.status_code == 200
    assert not any(h.startswith("access-control-") for h in post.headers)


@pytest.mark.parametrize("path,req_headers", PREFLIGHTS)
def test_cors_listed_origin_gets_headers_others_do_not(app_with_cors, path, req_headers):
    """AC-11: the listed origin gets the header, other origins do not."""
    client = app_with_cors(f"{CLIENT_ORIGIN}, https://client.com")

    ok = _preflight(client, path, CLIENT_ORIGIN, req_headers)
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == CLIENT_ORIGIN
    assert "POST" in ok.headers["access-control-allow-methods"]
    allowed_headers = ok.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers and "content-type" in allowed_headers
    assert "access-control-allow-credentials" not in ok.headers

    bad = _preflight(client, path, OTHER_ORIGIN, req_headers)
    assert "access-control-allow-origin" not in bad.headers


def test_cors_actual_post_only_tagged_for_listed_origin(app_with_cors, clock):
    client = app_with_cors(CLIENT_ORIGIN)
    ok = client.post("/auth/session", json={"session_id": SID}, headers={"Origin": CLIENT_ORIGIN})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == CLIENT_ORIGIN
    other = client.post("/auth/session", json={"session_id": SID}, headers={"Origin": OTHER_ORIGIN})
    assert "access-control-allow-origin" not in other.headers


def test_bad_cors_value_fails_app_build(app_with_cors):
    with pytest.raises(ValueError, match="CORS_ALLOWED_ORIGINS"):
        app_with_cors("*")


# ── Rate-limit key behind a proxy (PER-22) ───────────────────────────────────
# The module is rebuilt with TRUSTED_PROXY_HOPS set, so the real limiter and key
# function run. TestClient's peer address is always "testclient", so without a
# trusted hop every request shares one bucket, as all visitors do behind Cloud
# Run today.

VISITOR_A = "203.0.113.7"
VISITOR_B = "198.51.100.23"
TOKEN_LIMIT = 10  # auth.token_requests_per_minute in the test config


@pytest.fixture
def app_with_hops(monkeypatch, app_config):
    """Rebuild src.api.app with TRUSTED_PROXY_HOPS set; yields a factory."""

    def build(value: str | None) -> TestClient:
        if value is None:
            monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
        else:
            monkeypatch.setenv("TRUSTED_PROXY_HOPS", value)
        importlib.reload(app_module)
        app_module._app_state.update(
            config=app_config, vector_store=MagicMock(), graph=MagicMock()
        )
        app_module.limiter.reset()
        return TestClient(app_module.app)

    yield build
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    importlib.reload(app_module)


def _token_codes(client: TestClient, forwarded: list[str], n: int) -> list[int]:
    """`n` token requests, each sent with the X-Forwarded-For header `forwarded[i]`
    (cycled)."""
    return [
        client.post(
            "/auth/session", json={"session_id": SID},
            headers={"X-Forwarded-For": forwarded[i % len(forwarded)]},
        ).status_code
        for i in range(n)
    ]


def test_rate_limit_counts_each_visitor_separately_behind_one_proxy(app_with_hops, clock):
    client = app_with_hops("1")
    a = _token_codes(client, [VISITOR_A], TOKEN_LIMIT + 1)
    assert a == [200] * TOKEN_LIMIT + [429]
    # Visitor B, behind the same proxy, still has a full bucket.
    assert _token_codes(client, [VISITOR_B], 1) == [200]


def test_rate_limit_ignores_entries_the_client_sends(app_with_hops, clock):
    """Changing the leftmost entries (client-controlled) does not escape the limit:
    Cloud Run appends the real address last."""
    client = app_with_hops("1")
    spoofed = [f"10.0.0.{i}, {VISITOR_A}" for i in range(TOKEN_LIMIT + 1)]
    assert _token_codes(client, spoofed, TOKEN_LIMIT + 1) == [200] * TOKEN_LIMIT + [429]
    # A fake address equal to another visitor's does not use up that visitor's bucket.
    assert _token_codes(client, [f"{VISITOR_B}, {VISITOR_A}"], 1) == [429]
    assert _token_codes(client, [VISITOR_B], 1) == [200]


def test_rate_limit_with_two_hops_uses_the_second_entry_from_the_right(app_with_hops, clock):
    client = app_with_hops("2")
    lb = "35.191.0.1"  # e.g. a load balancer in front of the service
    assert _token_codes(client, [f"evil, {VISITOR_A}, {lb}"], TOKEN_LIMIT + 1)[-1] == 429
    assert _token_codes(client, [f"{VISITOR_B}, {lb}"], 1) == [200]


def test_rate_limit_combines_repeated_forwarded_headers(app_with_hops, clock):
    """A client-sent X-Forwarded-For header and the one a proxy adds are read in
    order, so the proxy's entry is still the last one."""
    client = app_with_hops("1")
    codes = [
        client.post(
            "/auth/session", json={"session_id": SID},
            headers=[("X-Forwarded-For", f"10.9.9.{i}"), ("X-Forwarded-For", VISITOR_A)],
        ).status_code
        for i in range(TOKEN_LIMIT + 1)
    ]
    assert codes == [200] * TOKEN_LIMIT + [429]


@pytest.mark.parametrize("value", [None, "0"])
def test_rate_limit_without_trusted_hops_keys_on_the_peer(app_with_hops, clock, value):
    """Locally (no proxy setting) X-Forwarded-For is ignored entirely."""
    client = app_with_hops(value)
    distinct = [f"203.0.113.{i}" for i in range(TOKEN_LIMIT + 1)]
    assert _token_codes(client, distinct, TOKEN_LIMIT + 1)[-1] == 429


@pytest.mark.parametrize("forwarded", ["", "not-an-ip", " , "])
def test_rate_limit_falls_back_to_the_peer_without_a_usable_entry(
    app_with_hops, clock, forwarded
):
    client = app_with_hops("1")
    # Alternate with requests that send no header at all: both must land in the
    # peer's bucket (an unusable entry is not a key of its own).
    codes = [
        client.post(
            "/auth/session", json={"session_id": SID},
            headers={"X-Forwarded-For": forwarded} if forwarded and i % 2 else {},
        ).status_code
        for i in range(TOKEN_LIMIT + 1)
    ]
    assert codes == [200] * TOKEN_LIMIT + [429], "all share the peer's bucket"


def test_chat_rate_limit_uses_the_same_key(app_with_hops, app_config):
    client = app_with_hops("1")
    app_module._app_state["config"] = replace(
        app_config, rate_limit=replace(app_config.rate_limit, requests_per_minute=2)
    )

    def chat(visitor: str) -> int:
        return client.post(
            "/chat", json={"query": "hi"},
            headers={**bearer(app_config.chat_api_key), "X-Forwarded-For": f"1.2.3.4, {visitor}"},
        ).status_code

    with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
        assert [chat(VISITOR_A) for _ in range(3)] == [200, 200, 429]
        assert chat(VISITOR_B) == 200


def test_rate_limit_key_source_is_logged_once(app_with_hops, app_config, clock, caplog):
    """One WARNING per process (INFO would be dropped: nothing configures logging),
    with the peer, raw header, hop count and key, and no credential."""
    client = app_with_hops("1")
    with caplog.at_level(logging.WARNING, logger=app_module.__name__):
        tokens = [
            client.post(
                "/auth/session", json={"session_id": SID},
                headers={"X-Forwarded-For": f"10.0.0.1, {VISITOR_A}"},
            ).json()["token"]
            for _ in range(3)
        ]
        with patch.object(app_module, "ainvoke_graph", AsyncMock(return_value=GRAPH_STATE)):
            assert client.post(
                "/chat", json={"query": "hi"},
                headers={**bearer(app_config.chat_api_key), "X-Forwarded-For": VISITOR_B},
            ).status_code == 200
    records = [r for r in caplog.records if "Rate-limit key source" in r.getMessage()]
    assert len(records) == 1, "once per process, not per request"
    assert records[0].levelno == logging.WARNING
    assert records[0].getMessage() == (
        f"Rate-limit key source: peer=testclient X-Forwarded-For='10.0.0.1, {VISITOR_A}' "
        f"TRUSTED_PROXY_HOPS=1 -> key={VISITOR_A}"
    )
    for secret in [*tokens, app_config.chat_api_key, app_config.session_token_secret]:
        assert secret not in caplog.text


def test_bad_trusted_proxy_hops_fails_app_build(app_with_hops):
    with pytest.raises(ValueError, match="TRUSTED_PROXY_HOPS"):
        app_with_hops("-1")

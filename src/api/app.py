"""FastAPI application.

Routes:
  GET  /             → static/sample.html (sample host page embedding the widget)
  GET  /widget/{*}   → embeddable widget bundle
  GET  /static/{*}   → static files
  POST /auth/session → short-lived session token for one session_id (no
                       credential; per-IP rate limit)
  POST /chat         → sync HTTP chat (used by eval.py and the widget); requires
                       Authorization: Bearer <CHAT_API_KEY or session token>
  POST /chat/stream  → the same question and auth as /chat, answered as
                       Server-Sent Events: status, sources and token events,
                       then one `final`, then the response ends
  WS   /ws/{session_id} → WebSocket chat; requires subprotocols
                       ["bearer", <CHAT_API_KEY or session token>]; a browser
                       Origin must be the API's own or in CORS_ALLOWED_ORIGINS
  GET  /health       → SELECT 1 via the shared pool (keeps Supabase warm), plus
                       the build commit and retrieval.top_k (no secrets)
  POST /admin/upload → corpus ingestion (admin key required)

CORS headers are sent only to origins in CORS_ALLOWED_ORIGINS (none if empty).
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.requests import Request

from psycopg_pool import AsyncConnectionPool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from src.agent.graph import ainvoke_graph, astream_graph, build_graph
from src.agent.stream_events import STAGE_GENERATING, STAGE_RETRIEVING
from src.api import session_token
from src.api.auth import (
    WS_BEARER_SUBPROTOCOL,
    WebSocketNotAuthenticated,
    authenticate_websocket,
    require_chat_credential,
    secrets_match,
)
from src.api.models import ChatRequest, ChatResponse, SessionTokenRequest, SessionTokenResponse
from src.channels.base import AgentInput
from src.channels.web import WebChannelAdapter
from src.config import load_config, parse_cors_allowed_origins, parse_trusted_proxy_hops
from src.escalation.handler import build_escalation_handler
from src.gateway.router import build_llm
from src.ingestion.parsers.markdown_parser import MarkdownParser
from src.ingestion.chunker import chunk_document
from src.retrieval.embedder import build_embedder
from src.retrieval.vector_store import build_vector_store

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).parent.parent.parent
_STATIC = _ROOT / "static"

# WebSocket close codes. 1008 (policy violation) before accept() makes Starlette
# answer the handshake with 403. 4401 tells the widget to get a new token,
# reconnect and resend the message the server did not process.
WS_CLOSE_POLICY_VIOLATION = 1008
WS_CLOSE_TOKEN_EXPIRED = 4401

# Sent to the client when the graph fails (/ws and /chat/stream). The exception
# itself is only logged: its text can expose internals (hosts, SQL, provider errors).
CHAT_ERROR_ANSWER = "Sorry, something went wrong. Please try again."

# ── Startup ──────────────────────────────────────────────────────────────────

_app_state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    config = load_config()
    embedder = build_embedder(config)
    vector_store = build_vector_store(config, embedder)
    llm = build_llm(config)
    escalation_handler = build_escalation_handler(config)

    # Explicit pool so dropped connections (Supabase idle timeout / PgBouncer)
    # are recreated transparently. autocommit + prepare_threshold=0 required for Supabase.
    pool = AsyncConnectionPool(
        conninfo=config.supabase_db_url,
        max_size=5,
        max_idle=180,  # recycle idle connections every 3 min, before Supabase drops them
        check=AsyncConnectionPool.check_connection,  # SELECT 1 before use; discards bad connections silently
        kwargs={"autocommit": True, "prepare_threshold": 0},
        open=False,
    )
    await pool.open()
    checkpointer = AsyncPostgresSaver(pool)
    await checkpointer.setup()

    graph = build_graph(config, llm, vector_store, escalation_handler, checkpointer=checkpointer)

    app.state.pool = pool
    _app_state.update(
        config=config,
        graph=graph,
        embedder=embedder,
        vector_store=vector_store,
    )
    try:
        yield
    finally:
        _app_state.clear()
        await pool.close()


# ── App ───────────────────────────────────────────────────────────────────────

# Rate-limit key (PER-22). Behind Cloud Run the peer address is Google's front
# end, so every visitor would share one bucket. With TRUSTED_PROXY_HOPS = N the
# key is the Nth X-Forwarded-For entry from the right: the address the Nth
# trusted proxy saw. Entries further left are whatever the client sent, so they
# are never used. Parsed here, like CORS_ALLOWED_ORIGINS, because the key
# function is fixed when the app is built.
_TRUSTED_PROXY_HOPS = parse_trusted_proxy_hops(os.getenv("TRUSTED_PROXY_HOPS", ""))
_key_source_logged = False


def rate_limit_key(request: Request) -> str:
    """The client address that per-IP rate limits count against."""
    global _key_source_logged
    peer = get_remote_address(request)
    key = peer
    forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
    if _TRUSTED_PROXY_HOPS:
        entries = [e.strip() for e in forwarded.split(",") if e.strip()]
        if len(entries) >= _TRUSTED_PROXY_HOPS:
            try:
                key = str(ipaddress.ip_address(entries[-_TRUSTED_PROXY_HOPS]))
            except ValueError:
                pass  # not an IP: keep the peer address
    if not _key_source_logged:
        # Once per process, so a deploy can confirm TRUSTED_PROXY_HOPS is right.
        # A warning, not info: nothing configures logging (uvicorn sets up only
        # its own loggers), so INFO records from this module are dropped, while
        # WARNING and above reach stderr through Python's last-resort handler,
        # which Cloud Run captures. The message is fixed; log queries match it.
        _key_source_logged = True
        logger.warning(
            "Rate-limit key source: peer=%s X-Forwarded-For=%r TRUSTED_PROXY_HOPS=%d -> key=%s",
            peer, forwarded, _TRUSTED_PROXY_HOPS, key,
        )
    return key


limiter = Limiter(key_func=rate_limit_key)
app = FastAPI(title="RAG Demo", lifespan=lifespan)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Middleware is fixed when the app is built, but config loads in lifespan, so
# CORS_ALLOWED_ORIGINS is parsed here too, with the same parser as load_config.
# An empty list adds no CORS headers at all (same-origin only). Browsers do not
# apply CORS to WebSockets: /ws checks Origin itself (_ws_origin_allowed).
_CORS_ALLOWED_ORIGINS = parse_cors_allowed_origins(os.getenv("CORS_ALLOWED_ORIGINS", ""))
if _CORS_ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_CORS_ALLOWED_ORIGINS,
        allow_methods=["POST"],
        allow_headers=["Authorization", "Content-Type"],
        allow_credentials=False,
    )

# /widget serves the embeddable widget bundle (copyable to any static host);
# /static serves the sample host page's own assets. Mount the more specific
# path first.
if (_STATIC / "widget").exists():
    app.mount("/widget", StaticFiles(directory=str(_STATIC / "widget")), name="widget")
if _STATIC.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")


# ── Rate limits ───────────────────────────────────────────────────────────────

def _chat_rate_limit() -> str:
    """Rate limit for POST /chat, read from config.rate_limit at request time.

    The decorator runs at import time, before lifespan loads config, so slowapi
    is given a callable that it evaluates on each request.
    """
    return f"{_app_state['config'].rate_limit.requests_per_minute}/minute"


def _token_rate_limit() -> str:
    """Per-IP limit for POST /auth/session, read from config.auth at request time."""
    return f"{_app_state['config'].auth.token_requests_per_minute}/minute"


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    """Sample "Meridian Labs" host page that embeds the widget with one <script> tag."""
    sample = _STATIC / "sample.html"
    if sample.exists():
        return FileResponse(str(sample))
    return JSONResponse({"status": "RAG Demo API"})


# Set at image build time (deploy/Dockerfile ARG, from cloudbuild.yaml's
# _BUILD_COMMIT); absent in local runs.
BUILD_COMMIT_ENV = "BUILD_COMMIT"
UNKNOWN_COMMIT = "unknown"
_COMMIT_RE = re.compile(r"[0-9a-f]{7,40}")


def build_commit() -> str:
    """The git commit this image was built from, or "unknown".

    Only a lowercase hex SHA is reported: /health is public, so any other value
    (empty, a placeholder, or something set by mistake) reads as "unknown".
    """
    value = os.environ.get(BUILD_COMMIT_ENV, "").strip().lower()
    return value if _COMMIT_RE.fullmatch(value) else UNKNOWN_COMMIT


def _build_info() -> dict[str, Any]:
    """What /health says about the running build: the commit and retrieval.top_k.

    Nothing else from config goes here: /health is unauthenticated.
    """
    config = _app_state.get("config")
    top_k = config.retrieval.top_k if config is not None else None
    return {"commit": build_commit(), "retrieval": {"top_k": top_k}}


@app.get("/health")
async def health(request: Request):
    """Health check — executes SELECT 1 on the shared pool to keep Supabase warm.

    Also reports the build commit and retrieval.top_k, so anyone can see which
    build the service runs (PER-44).
    """
    try:
        async with request.app.state.pool.connection() as conn:
            await conn.execute("SELECT 1")
        return {"status": "ok", "db": "ok", **_build_info()}
    except Exception as exc:
        # Log the exception server-side only: the error text can expose hostnames and
        # connection details, and /health is unauthenticated (keep-alive job).
        logger.error("Health check DB error: %s", exc)
        return JSONResponse({"status": "ok", "db": "error", **_build_info()}, status_code=200)


@app.post("/auth/session", response_model=SessionTokenResponse)
@limiter.limit(_token_rate_limit)
async def create_session_token(request: Request, body: SessionTokenRequest):
    """Issue a token valid for `body.session_id` only, for auth.session_token_ttl_seconds.

    No credential is needed: the widget is public and cannot hold a secret.
    """
    config = _app_state["config"]
    token, expires_at = session_token.sign_token(
        body.session_id, config.session_token_secret, config.auth.session_token_ttl_seconds
    )
    return SessionTokenResponse(token=token, expires_at=expires_at)


@app.post(
    "/chat",
    response_model=ChatResponse,
    # Auth is a dependency so it runs before the slowapi wrapper counts the request.
    dependencies=[Depends(require_chat_credential)],
)
@limiter.limit(_chat_rate_limit)
async def chat(request: Request, body: ChatRequest):
    config = _app_state["config"]
    graph = _app_state["graph"]

    session_id = body.session_id or str(uuid.uuid4())
    agent_input = AgentInput(
        query=body.query,
        session_id=session_id,
        channel_id="web",
        corpus_id=body.corpus_id,
        raw_transcript=body.transcript,
    )
    state = await ainvoke_graph(graph, agent_input, app_config=config)
    return ChatResponse(
        answer=state.get("answer") or "",
        citations=state.get("citations", []),
        refusal=bool(state.get("refusal_triggered")),
        escalated=bool(state.get("escalation_flag")),
        request_id=state.get("request_id", ""),
    )


def _ws_origin_allowed(websocket: WebSocket, allowed: list[str]) -> bool:
    """Whether the handshake's `Origin` may open a chat socket.

    No `Origin` (a non-browser client, which still needs a credential), the
    API's own origin, or an origin in `allowed` is accepted. The own origin is
    built from the scheme and `Host`; behind Cloud Run the scheme comes from
    `X-Forwarded-Proto`, since TLS ends at Google's front end. A browser cannot
    set either header on a WebSocket handshake.
    """
    origin = websocket.headers.get("origin")
    if origin is None:
        return True
    origin = origin.strip().lower()
    if origin in allowed:
        return True
    host = websocket.headers.get("host", "").strip().lower()
    if not host:
        return False
    proto = websocket.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if proto not in ("http", "https"):
        proto = "https" if websocket.url.scheme == "wss" else "http"
    own = f"{proto}://{host}"
    default_port = ":443" if proto == "https" else ":80"
    if own.endswith(default_port):
        own = own[: -len(default_port)]
    return origin == own


@app.websocket("/ws/{session_id}")
async def websocket_chat(websocket: WebSocket, session_id: str):
    """Chat over WebSocket. Origin and credential are checked before `accept()`.

    `expires_at` is the session token's expiry (`None` for the API key, which
    never expires). It is checked before each message; once reached, the socket
    closes with 4401 and the graph is not called, so the client can safely
    resend that message on a new connection.
    """
    if not _ws_origin_allowed(websocket, _app_state["config"].cors_allowed_origins):
        logger.info("WS /ws rejected: origin not allowed (%r)", websocket.headers.get("origin"))
        await websocket.close(code=WS_CLOSE_POLICY_VIOLATION)
        return

    try:
        expires_at = authenticate_websocket(websocket.scope.get("subprotocols", []), session_id)
    except WebSocketNotAuthenticated:
        await websocket.close(code=WS_CLOSE_POLICY_VIOLATION)
        return

    config = _app_state["config"]
    graph = _app_state["graph"]
    adapter = WebChannelAdapter(session_id=session_id)

    # Echo only "bearer", never the credential.
    await websocket.accept(subprotocol=WS_BEARER_SUBPROTOCOL)
    try:
        while True:
            data = await websocket.receive_json()
            if expires_at is not None and session_token.is_expired(expires_at):
                logger.info("WS /ws closed: token expired")
                await websocket.close(code=WS_CLOSE_TOKEN_EXPIRED, reason="token expired")
                return
            agent_input = adapter.normalise(data)
            if isinstance(data, dict) and data.get("stream") is True:
                await _ws_streamed_turn(websocket, graph, agent_input, config)
                continue
            try:
                state = await ainvoke_graph(graph, agent_input, app_config=config)
                await websocket.send_json(_turn_reply(state))
            except Exception as exc:
                # Log the full exception server-side only, as /health does: the
                # error text can expose internals to an untrusted browser client.
                logger.exception("WebSocket graph error: %s", exc)
                await websocket.send_json(_error_reply())
    except WebSocketDisconnect:
        pass


def _turn_reply(state: dict[str, Any]) -> dict[str, Any]:
    """The answer of one turn, built from the graph's final state (no `type`)."""
    return {
        "answer": state.get("answer") or "",
        "citations": state.get("citations", []),
        "refusal": bool(state.get("refusal_triggered")),
        "escalated": bool(state.get("escalation_flag")),
        "request_id": state.get("request_id", ""),
    }


def _error_reply() -> dict[str, Any]:
    return {"answer": CHAT_ERROR_ANSWER, "citations": [], "refusal": False, "escalated": False, "request_id": ""}


def _stream_event(event: Any) -> dict[str, Any] | None:
    """Map a node's custom stream event to a client event, or None to drop it."""
    if not isinstance(event, dict):
        return None
    if event.get("stage") in (STAGE_RETRIEVING, STAGE_GENERATING):
        return {"type": "status", "stage": event["stage"]}
    # PER-53: the generate node's preview of the answer (see _StreamReader).
    if event.get("type") == "sources" and isinstance(event.get("citations"), list):
        return {"type": "sources", "citations": event["citations"]}
    if event.get("type") == "token" and isinstance(event.get("text"), str):
        return {"type": "token", "text": event["text"]}
    return None


async def _stream_turn(graph: Any, agent_input: AgentInput, config: Any) -> AsyncIterator[dict[str, Any]]:
    """One streamed turn: status, sources and token events, then always one `final`.

    `final` is built from the last `values` state, as the non-stream reply is
    built from the `ainvoke` result. A graph error is logged with its traceback
    and ends the turn with a `final` carrying the generic answer, never the
    exception text. Cancellation (a client that went away) is not caught.
    """
    final_state: dict[str, Any] | None = None
    try:
        async for mode, chunk in astream_graph(graph, agent_input, app_config=config):
            if mode == "custom":
                message = _stream_event(chunk)
                if message is not None:
                    yield message
            elif mode == "values":
                final_state = chunk
        if final_state is None:
            raise RuntimeError("graph stream ended without a state")
        reply = _turn_reply(final_state)
    except Exception as exc:
        logger.exception("Chat stream graph error: %s", exc)
        reply = _error_reply()
    yield {"type": "final", **reply}


async def _ws_streamed_turn(websocket: WebSocket, graph: Any, agent_input: AgentInput, config: Any) -> None:
    """One `stream: true` /ws turn: send each event of `_stream_turn`; the socket stays open."""
    async with aclosing(_stream_turn(graph, agent_input, config)) as events:
        async for event in events:
            await websocket.send_json(event)


# Server-Sent Events headers: no caching, and ask proxies (nginx and the like)
# not to buffer, so each token reaches the browser as it is written.
SSE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


def _sse(event: dict[str, Any]) -> str:
    """One Server-Sent Event: a single `data:` line, then a blank line."""
    return f"data: {json.dumps(event)}\n\n"


@app.post(
    "/chat/stream",
    # Auth is a dependency so it runs before the slowapi wrapper counts the request.
    dependencies=[Depends(require_chat_credential)],
)
@limiter.limit(_chat_rate_limit)
async def chat_stream(request: Request, body: ChatRequest):
    """POST /chat's question and auth, answered as Server-Sent Events.

    Errors before the stream starts (401, 422, 429) are normal JSON responses
    and run no graph. Once streaming, the status stays 200: a graph error ends
    the stream with the generic `final`. When the client disconnects, Starlette
    cancels the generator and with it the graph run.
    """
    config = _app_state["config"]
    graph = _app_state["graph"]

    session_id = body.session_id or str(uuid.uuid4())
    agent_input = AgentInput(
        query=body.query,
        session_id=session_id,
        channel_id="web",
        corpus_id=body.corpus_id,
        raw_transcript=body.transcript,
    )

    async def events() -> AsyncIterator[str]:
        async with aclosing(_stream_turn(graph, agent_input, config)) as turn:
            async for event in turn:
                yield _sse(event)

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


@app.post("/admin/upload")
async def admin_upload(
    file: UploadFile,
    corpus_id: str,
    x_admin_key: str = Header(alias="X-Admin-Key"),
):
    config = _app_state["config"]
    if not secrets_match(x_admin_key, config.admin_api_key):
        raise HTTPException(status_code=403, detail="Invalid admin key.")

    # Allow-list check before any path is built or the upload is read, so a
    # value such as "../../etc" can never reach the filesystem.
    if corpus_id not in config.corpus.ids:
        raise HTTPException(status_code=400, detail="Invalid corpus_id")

    allowed = config.admin.allowed_extensions
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Extension {suffix!r} not allowed. Permitted: {allowed}",
        )

    content = await file.read()
    if len(content) > config.admin.max_upload_bytes:
        raise HTTPException(status_code=413, detail="File exceeds 10 MB limit.")

    dest_dir = _ROOT / "data" / "corpus" / corpus_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (Path(file.filename or "upload.md").name)
    await asyncio.to_thread(dest.write_bytes, content)

    # Ingest the uploaded file immediately
    parser = MarkdownParser()
    parsed = parser.parse(dest)
    chunks = chunk_document(parsed, style=config.vector_store.chunking)

    vector_store = _app_state["vector_store"]
    from langchain_core.documents import Document

    docs = [
        Document(
            page_content=chunk.content,
            metadata={
                "doc_id": chunk.doc_id,
                "corpus_id": chunk.corpus_id,
                "source_filename": chunk.source_filename,
                "section_title": chunk.section_title,
                "chunk_index": chunk.chunk_index,
            },
        )
        for chunk in chunks
    ]
    await asyncio.to_thread(vector_store.add_documents, docs)

    return {"filename": file.filename, "chunks_created": len(chunks)}

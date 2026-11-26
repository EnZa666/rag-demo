"""Credential checks for the HTTP API and the WebSocket.

`require_chat_credential` is a FastAPI dependency for `POST /chat`. FastAPI
resolves dependencies before it calls the endpoint, and the slowapi
`@limiter.limit` wrapper only counts a request once the endpoint is called,
so a request rejected here never uses up the caller's rate limit.

`POST /chat` accepts two bearer credentials:

* the API key (`CHAT_API_KEY`), for machine clients. An empty `session_id` is
  allowed; the endpoint creates one.
* a session token from `POST /auth/session` (see `session_token.py`), for the
  web widget. It is valid only for the `session_id` it was issued for, so the
  body must carry that `session_id`; an empty one is rejected.

Every rejection is the same 401. The reason is logged at INFO.

`authenticate_websocket` checks `WS /ws/{session_id}` the same way. Browsers
cannot set headers on a WebSocket, so the credential arrives as the second of
two subprotocols, `["bearer", <credential>]`, never in the URL. The caller
accepts with subprotocol `bearer` only (never the credential), and closes
before `accept()` on failure.

Secrets and tokens are compared with `hmac.compare_digest` only, and are never logged.
"""
from __future__ import annotations

import hmac
import logging

from fastapi import Header, HTTPException, status

from src.api import session_token
from src.api.models import ChatRequest

logger = logging.getLogger(__name__)

_BEARER_PREFIX = "bearer "

# The subprotocol a WebSocket client offers first, and the only one the server
# echoes back. Browsers fail the handshake unless the echoed value is one they
# offered, so it is matched exactly (not case-insensitively).
WS_BEARER_SUBPROTOCOL = "bearer"


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def secrets_match(supplied: str, expected: str) -> bool:
    """Constant-time comparison of two secrets.

    An empty expected value never matches, so an unset secret cannot be
    satisfied by an empty credential.
    """
    if not expected:
        return False
    return hmac.compare_digest(supplied.encode(), expected.encode())


def parse_bearer(authorization: str | None) -> str | None:
    """Return the credential from an `Authorization: Bearer <credential>` header."""
    if not authorization or not authorization.lower().startswith(_BEARER_PREFIX):
        return None
    credential = authorization[len(_BEARER_PREFIX):].strip()
    return credential or None


async def require_chat_credential(
    body: ChatRequest,
    authorization: str | None = Header(default=None),
) -> None:
    """Reject the request with 401 unless it carries the chat API key, or a
    session token issued for `body.session_id`."""
    # Imported here to avoid a circular import (app.py imports this module).
    from src.api.app import _app_state

    config = _app_state["config"]
    credential = parse_bearer(authorization)
    if credential is None:
        logger.info("POST /chat rejected: missing or malformed Authorization header")
        raise _unauthorized()
    if secrets_match(credential, config.chat_api_key):
        return
    if not body.session_id:
        logger.info("POST /chat rejected: not the API key, and no session_id for a session token")
        raise _unauthorized()
    try:
        session_token.verify_token(credential, config.session_token_secret, body.session_id)
    except session_token.InvalidToken as exc:
        logger.info("POST /chat rejected: invalid credential (%s)", exc)
        raise _unauthorized() from None


class WebSocketNotAuthenticated(Exception):
    """The WebSocket handshake must be refused. The message is for logs only."""


def parse_ws_bearer(subprotocols: list[str]) -> str | None:
    """Return the credential from the subprotocols `["bearer", <credential>]`."""
    if len(subprotocols) != 2 or subprotocols[0] != WS_BEARER_SUBPROTOCOL:
        return None
    credential = subprotocols[1].strip()
    return credential or None


def authenticate_websocket(subprotocols: list[str], session_id: str) -> int | None:
    """Check the credential offered when opening `/ws/{session_id}`.

    Returns the session token's `exp`, so the caller can check expiry before
    each message, or `None` for the API key, which never expires. Raises
    `WebSocketNotAuthenticated` otherwise; the reason is logged at INFO
    without the credential.
    """
    from src.api.app import _app_state

    config = _app_state["config"]
    credential = parse_ws_bearer(subprotocols)
    if credential is None:
        logger.info("WS /ws rejected: missing or malformed bearer subprotocol")
        raise WebSocketNotAuthenticated("missing credential")
    if secrets_match(credential, config.chat_api_key):
        return None
    try:
        return session_token.verify_token(credential, config.session_token_secret, session_id)
    except session_token.InvalidToken as exc:
        logger.info("WS /ws rejected: invalid credential (%s)", exc)
        raise WebSocketNotAuthenticated(str(exc)) from None

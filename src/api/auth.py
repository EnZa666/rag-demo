"""Credential checks for the HTTP chat API.

`require_chat_credential` is a FastAPI dependency for `POST /chat` and
`POST /chat/stream`. FastAPI resolves dependencies before it calls the
endpoint, and the slowapi `@limiter.limit` wrapper only counts a request once
the endpoint is called, so a request rejected here never uses up the caller's
rate limit.

Both routes accept two bearer credentials:

* the API key (`CHAT_API_KEY`), for machine clients. An empty `session_id` is
  allowed; the endpoint creates one.
* a session token from `POST /auth/session` (see `session_token.py`), for the
  web widget. It is valid only for the `session_id` it was issued for, so the
  body must carry that `session_id`; an empty one is rejected.

Every rejection is the same 401. The reason is logged at INFO.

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

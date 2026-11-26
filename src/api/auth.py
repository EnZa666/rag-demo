"""Credential checks for the HTTP API.

`require_chat_credential` is a FastAPI dependency for `POST /chat`. FastAPI
resolves dependencies before it calls the endpoint, and the slowapi
`@limiter.limit` wrapper only counts a request once the endpoint is called,
so a request rejected here never uses up the caller's rate limit.

Secrets are compared with `hmac.compare_digest` only, and are never logged.
"""
from __future__ import annotations

import hmac
import logging

from fastapi import Header, HTTPException, status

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
    authorization: str | None = Header(default=None),
) -> None:
    """Reject the request with 401 unless it carries the chat API key."""
    # Imported here to avoid a circular import (app.py imports this module).
    from src.api.app import _app_state

    credential = parse_bearer(authorization)
    if credential is None:
        logger.info("POST /chat rejected: missing or malformed Authorization header")
        raise _unauthorized()
    if not secrets_match(credential, _app_state["config"].chat_api_key):
        logger.info("POST /chat rejected: invalid credential")
        raise _unauthorized()

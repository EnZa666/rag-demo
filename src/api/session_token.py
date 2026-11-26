"""Short-lived session tokens for the public web widget.

A token is bound to one chat `session_id` and expires after
`auth.session_token_ttl_seconds`:

    base64url(payload) + "." + base64url(HMAC-SHA256(secret, payload))

where `payload` is the compact JSON `{"sid": <session_id>, "exp": <unix seconds>}`.
Only the stdlib is used (no JWT library).

`verify_token` checks, in order: the signature (`hmac.compare_digest`), then
`exp > now()`, then `sid == session_id`. Every failure raises `InvalidToken`
whose message is the reason, meant for server logs only. The reason never
contains the token.

`verify_token` returns the token's `exp`, so a caller that keeps a connection
open (`WS /ws`) can check it again later with `is_expired(exp)`.

`now()` is the only clock this module reads, so tests can move time forward by
patching it instead of sleeping.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time

_SEGMENT = re.compile(r"^[A-Za-z0-9_-]+$")


class InvalidToken(Exception):
    """The token was rejected. The message is the reason, for logs only."""


def now() -> int:
    """Current time in unix seconds."""
    return int(time.time())


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64decode(segment: str) -> bytes:
    # Reject anything outside the URL-safe alphabet: the stdlib decoder would
    # otherwise silently skip unexpected characters.
    if not _SEGMENT.match(segment):
        raise InvalidToken("malformed token")
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except (binascii.Error, ValueError):
        raise InvalidToken("malformed token") from None


def _signature(secret: str, payload: bytes) -> bytes:
    return hmac.new(secret.encode(), payload, hashlib.sha256).digest()


def sign_token(session_id: str, secret: str, ttl_seconds: int) -> tuple[str, int]:
    """Return `(token, expires_at)` for `session_id`, valid for `ttl_seconds`."""
    expires_at = now() + ttl_seconds
    payload = json.dumps({"sid": session_id, "exp": expires_at}, separators=(",", ":")).encode()
    token = _b64encode(payload) + "." + _b64encode(_signature(secret, payload))
    return token, expires_at


def is_expired(expires_at: int) -> bool:
    """True once `now()` reaches `expires_at`: a token is valid while `exp > now()`."""
    return expires_at <= now()


def verify_token(token: str, secret: str, session_id: str) -> int:
    """Return the token's `exp` (unix seconds).

    Raise `InvalidToken` unless `token` is valid, unexpired and issued for `session_id`.
    """
    parts = token.split(".")
    if len(parts) != 2:
        raise InvalidToken("malformed token")
    payload = _b64decode(parts[0])
    signature = _b64decode(parts[1])

    if not hmac.compare_digest(signature, _signature(secret, payload)):
        raise InvalidToken("bad signature")

    try:
        claims = json.loads(payload)
    except (UnicodeDecodeError, ValueError):
        raise InvalidToken("malformed payload") from None
    if not isinstance(claims, dict):
        raise InvalidToken("malformed payload")
    sid, exp = claims.get("sid"), claims.get("exp")
    if not isinstance(sid, str) or not isinstance(exp, int) or isinstance(exp, bool):
        raise InvalidToken("malformed payload")

    if is_expired(exp):
        raise InvalidToken("token expired")
    if not session_id or not hmac.compare_digest(sid.encode(), session_id.encode()):
        raise InvalidToken("session_id mismatch")
    return exp

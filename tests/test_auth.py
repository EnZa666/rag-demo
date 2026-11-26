"""Unit tests for the session token sign and verify functions (PER-10)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from src.api import session_token
from src.api.session_token import InvalidToken, sign_token, verify_token

SECRET = "unit-test-session-token-secret-0123456789"
SID = "session-123"
T0 = 1_800_000_000
TTL = 1800


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Injectable clock: tests move time by setting clock.t, never by sleeping."""

    class Clock:
        t = T0

    monkeypatch.setattr(session_token, "now", lambda: Clock.t)
    return Clock


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _forge(payload: bytes, secret: str = SECRET) -> str:
    """A correctly signed token for an arbitrary payload."""
    return _b64(payload) + "." + _b64(hmac.new(secret.encode(), payload, hashlib.sha256).digest())


# ── sign ──────────────────────────────────────────────────────────────────────

def test_sign_returns_expiry_ttl_ahead():
    _, expires_at = sign_token(SID, SECRET, TTL)
    assert expires_at == T0 + TTL


def test_sign_token_format():
    token, expires_at = sign_token(SID, SECRET, TTL)
    payload_b64, sig_b64 = token.split(".")
    payload = _unb64(payload_b64)
    assert json.loads(payload) == {"sid": SID, "exp": expires_at}
    assert _unb64(sig_b64) == hmac.new(SECRET.encode(), payload, hashlib.sha256).digest()
    assert "=" not in token  # unpadded base64url
    assert SECRET not in token


def test_sign_then_verify_round_trip():
    token, _ = sign_token(SID, SECRET, TTL)
    verify_token(token, SECRET, SID)  # does not raise


def test_verify_returns_expiry():
    token, expires_at = sign_token(SID, SECRET, TTL)
    assert verify_token(token, SECRET, SID) == expires_at == T0 + TTL


def test_is_expired_matches_verify(clock):
    """`is_expired` uses the same clock and boundary (`exp > now` is valid)."""
    exp = T0 + TTL
    clock.t = exp - 1
    assert not session_token.is_expired(exp)
    clock.t = exp
    assert session_token.is_expired(exp)


# ── verify: tampering ─────────────────────────────────────────────────────────

def test_verify_rejects_tampered_payload():
    token, _ = sign_token(SID, SECRET, TTL)
    _, sig = token.split(".")
    other = _b64(json.dumps({"sid": "someone-else", "exp": T0 + TTL}).encode())
    with pytest.raises(InvalidToken, match="bad signature"):
        verify_token(other + "." + sig, SECRET, "someone-else")


def test_verify_rejects_extended_expiry_without_resigning():
    token, _ = sign_token(SID, SECRET, TTL)
    _, sig = token.split(".")
    longer = _b64(json.dumps({"sid": SID, "exp": T0 + 10 * TTL}, separators=(",", ":")).encode())
    with pytest.raises(InvalidToken, match="bad signature"):
        verify_token(longer + "." + sig, SECRET, SID)


def test_verify_rejects_tampered_signature():
    token, _ = sign_token(SID, SECRET, TTL)
    payload, sig = token.split(".")
    raw = bytearray(_unb64(sig))
    raw[0] ^= 0x01
    with pytest.raises(InvalidToken, match="bad signature"):
        verify_token(payload + "." + _b64(bytes(raw)), SECRET, SID)


def test_verify_rejects_other_secret():
    token, _ = sign_token(SID, "another-secret-of-at-least-32-bytes!!", TTL)
    with pytest.raises(InvalidToken, match="bad signature"):
        verify_token(token, SECRET, SID)


# ── verify: expiry ────────────────────────────────────────────────────────────

def test_verify_accepts_just_before_expiry(clock):
    token, expires_at = sign_token(SID, SECRET, TTL)
    clock.t = expires_at - 1
    verify_token(token, SECRET, SID)


@pytest.mark.parametrize("offset", [0, 1, 3600])
def test_verify_rejects_expired(clock, offset):
    """`exp > now` is required, so a token is already invalid at `now == exp`."""
    token, expires_at = sign_token(SID, SECRET, TTL)
    clock.t = expires_at + offset
    with pytest.raises(InvalidToken, match="token expired"):
        verify_token(token, SECRET, SID)


# ── verify: session binding ───────────────────────────────────────────────────

@pytest.mark.parametrize("other", ["session-124", "session-12", "Session-123", ""])
def test_verify_rejects_other_session(other):
    token, _ = sign_token(SID, SECRET, TTL)
    with pytest.raises(InvalidToken, match="session_id mismatch"):
        verify_token(token, SECRET, other)


# ── verify: order of checks ───────────────────────────────────────────────────

def test_verify_checks_signature_before_expiry_and_session(clock):
    token, expires_at = sign_token(SID, SECRET, TTL)
    clock.t = expires_at + 1
    with pytest.raises(InvalidToken, match="bad signature"):
        verify_token(token, "wrong-secret-wrong-secret-wrong-secret", "other")


def test_verify_checks_expiry_before_session(clock):
    token, expires_at = sign_token(SID, SECRET, TTL)
    clock.t = expires_at
    with pytest.raises(InvalidToken, match="token expired"):
        verify_token(token, SECRET, "other")


# ── verify: malformed ─────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "token",
    [
        "",
        "no-dot",
        ".",
        "a.",
        ".a",
        "a.b.c",
        "a b.c",
        "abc+/.def",
        "abc=.def",
        "a.b",  # 1-char segments are not valid base64
        "Zm9v.!!!!",
    ],
)
def test_verify_rejects_malformed(token):
    with pytest.raises(InvalidToken):
        verify_token(token, SECRET, SID)


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"\xff\xfe",
        b"[]",
        b'"sid"',
        b"{}",
        b'{"sid": "session-123"}',
        b'{"exp": 1800001800}',
        b'{"sid": 123, "exp": 1800001800}',
        b'{"sid": "session-123", "exp": "1800001800"}',
        b'{"sid": "session-123", "exp": 1800001800.5}',
        b'{"sid": "session-123", "exp": true}',
        b'{"sid": null, "exp": 1800001800}',
    ],
)
def test_verify_rejects_signed_but_malformed_payload(payload):
    with pytest.raises(InvalidToken, match="malformed payload"):
        verify_token(_forge(payload), SECRET, SID)


def test_reason_never_contains_token():
    token, _ = sign_token(SID, SECRET, TTL)
    with pytest.raises(InvalidToken) as exc_info:
        verify_token(token, SECRET, "other")
    assert token not in str(exc_info.value)
    assert token.split(".")[1] not in str(exc_info.value)


def test_now_returns_int_unix_seconds(monkeypatch):
    monkeypatch.undo()  # use the real clock for this one
    import time

    assert abs(session_token.now() - time.time()) < 5
    assert isinstance(session_token.now(), int)

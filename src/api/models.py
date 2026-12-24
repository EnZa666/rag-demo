"""Request and response bodies for the HTTP API.

Kept apart from `app.py` so `auth.py` can use `ChatRequest` in the `/chat`
credential dependency without a circular import.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

# 1–128 characters from [A-Za-z0-9-] (docs/api-auth/spec.md, POST /auth/session).
SESSION_ID_PATTERN = r"^[A-Za-z0-9-]{1,128}$"


class ChatRequest(BaseModel):
    query: str
    corpus_id: str = "customer_support"
    session_id: str = ""
    transcript: str = ""


class ChatResponse(BaseModel):
    answer: str
    citations: list[str]
    refusal: bool
    escalated: bool
    request_id: str


class CorpusInfo(BaseModel):
    corpus_id: str
    document_count: int


class CorporaResponse(BaseModel):
    corpora: list[CorpusInfo]


class SessionTokenRequest(BaseModel):
    session_id: str = Field(pattern=SESSION_ID_PATTERN)


class SessionTokenResponse(BaseModel):
    token: str
    expires_at: int  # unix seconds

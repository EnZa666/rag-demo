"""AgentState TypedDict — the locked schema for the LangGraph graph.

WARNING: Do not add, rename, or remove keys after ingestion begins.
Any schema change invalidates LangSmith replay traces and requires a
checkpointer table migration.
"""
from __future__ import annotations

from typing import TypedDict


class AgentState(TypedDict):
    query: str
    channel_id: str           # "web" | "email" (Loom simulation only)
    corpus_id: str            # "customer_support" | "hr_portal" | "internal_it"
    session_id: str           # UUID, one per browser session
    request_id: str           # UUID per chat turn; shared across LangSmith spans and Cloud Run logs
    retrieved_chunks: list[dict]  # [{text, doc_id, source_filename, section_title, similarity_score}]
    answer: str | None
    citations: list[str]      # ["Document Title — Section Name", ...]
    confidence: float         # 0.0–1.0, written by check_confidence node
    refusal_triggered: bool
    escalation_flag: bool
    transcript: str           # full conversation so far, appended each turn

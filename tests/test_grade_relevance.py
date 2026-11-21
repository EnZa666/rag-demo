import pytest

from src.agent.routing.grade_relevance import make_grade_relevance
from src.agent.state import AgentState


def _state_with_chunks(scores: list[float]) -> AgentState:
    return {
        "query": "test",
        "channel_id": "web",
        "corpus_id": "customer_support",
        "session_id": "sess",
        "request_id": "req",
        "retrieved_chunks": [{"content": "x", "similarity_score": s} for s in scores],
        "answer": None,
        "citations": [],
        "confidence": 0.0,
        "refusal_triggered": False,
        "escalation_flag": False,
        "transcript": "",
    }


def test_grade_sufficient_above_threshold(app_config):
    router = make_grade_relevance(app_config)
    state = _state_with_chunks([0.90, 0.80])
    assert router(state) == "sufficient"


def test_grade_insufficient_below_threshold(app_config):
    router = make_grade_relevance(app_config)
    state = _state_with_chunks([0.50, 0.40])
    assert router(state) == "insufficient"


def test_grade_insufficient_empty_chunks(app_config):
    router = make_grade_relevance(app_config)
    state = _state_with_chunks([])
    assert router(state) == "insufficient"


def test_grade_at_threshold(app_config):
    router = make_grade_relevance(app_config)
    # Exactly at threshold: should be sufficient
    state = _state_with_chunks([app_config.retrieval.confidence_threshold])
    assert router(state) == "sufficient"

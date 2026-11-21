import pytest
from unittest.mock import MagicMock

from src.agent.nodes.generate import make_generate_node
from src.agent.state import AgentState


def _state_with_chunks() -> AgentState:
    return {
        "query": "What is the return policy?",
        "channel_id": "web",
        "corpus_id": "customer_support",
        "session_id": "sess",
        "request_id": "req",
        "retrieved_chunks": [
            {
                "content": "Returns are accepted within 30 days.",
                "similarity_score": 0.92,
                "metadata": {"section_title": "Returns", "source_filename": "policy.md"},
            }
        ],
        "answer": None,
        "citations": [],
        "confidence": 0.0,
        "refusal_triggered": False,
        "escalation_flag": False,
        "transcript": "",
    }


def test_generate_node_returns_answer(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    result = node(state)
    assert result["answer"] is not None
    assert len(result["answer"]) > 0


def test_generate_node_parses_citations(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    result = node(state)
    assert isinstance(result["citations"], list)
    assert len(result["citations"]) > 0


def test_generate_node_strips_sources_from_answer(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    result = node(state)
    # The answer text should not contain the raw "Sources:" suffix
    assert "Sources:" not in result["answer"]


def test_generate_node_llm_invoked(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    node(state)
    mock_llm.invoke.assert_called_once()

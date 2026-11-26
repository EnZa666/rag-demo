import pytest
from unittest.mock import MagicMock

from src.agent.nodes.retrieve import make_retrieve_node
from src.agent.state import AgentState


def _base_state(**overrides) -> AgentState:
    state: AgentState = {
        "query": "What is the return policy?",
        "channel_id": "web",
        "corpus_id": "customer_support",
        "session_id": "sess-1",
        "request_id": "req-1",
        "retrieved_chunks": [],
        "answer": None,
        "citations": [],
        "confidence": 0.0,
        "refusal_triggered": False,
        "escalation_flag": False,
        "transcript": "",
    }
    state.update(overrides)
    return state


def test_retrieve_node_calls_similarity_search(app_config, mock_vector_store):
    node = make_retrieve_node(app_config, vector_store=mock_vector_store)
    state = _base_state()
    result = node(state)

    mock_vector_store.similarity_search_with_relevance_scores.assert_called_once_with(
        "What is the return policy?",
        k=app_config.retrieval.top_k,
        filter={"corpus_id": "customer_support"},
    )
    assert "retrieved_chunks" in result
    assert len(result["retrieved_chunks"]) == 1


def test_retrieve_node_populates_chunk_fields(app_config, mock_vector_store):
    node = make_retrieve_node(app_config, vector_store=mock_vector_store)
    state = _base_state()
    result = node(state)

    chunk = result["retrieved_chunks"][0]
    # AgentState.retrieved_chunks schema: {text, doc_id, source_filename, section_title, similarity_score}
    assert chunk["text"] == "Our return policy allows returns within 30 days of purchase."
    assert chunk["doc_id"] == "doc1"
    assert chunk["source_filename"] == "returns.md"
    assert chunk["section_title"] == "Returns"
    assert chunk["similarity_score"] == pytest.approx(0.92)


def test_retrieve_node_empty_results(app_config):
    store = MagicMock()
    store.similarity_search_with_relevance_scores = MagicMock(return_value=[])
    node = make_retrieve_node(app_config, vector_store=store)
    state = _base_state()
    result = node(state)
    assert result["retrieved_chunks"] == []

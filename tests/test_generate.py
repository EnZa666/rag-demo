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
            # AgentState.retrieved_chunks schema, as produced by the retrieve node.
            {
                "text": "Returns are accepted within 30 days.",
                "doc_id": "policy",
                "source_filename": "policy.md",
                "section_title": "Returns",
                "similarity_score": 0.92,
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
    # The retrieved chunk must reach the LLM as context.
    messages = mock_llm.invoke.call_args.args[0]
    system_prompt = messages[0].content
    assert "Returns are accepted within 30 days." in system_prompt
    assert "[policy — Returns]" in system_prompt
    assert messages[1].content == "What is the return policy?"


# --- _parse_response: none-style markers are not citations (PER-41 ref-04) ---

from src.agent.nodes.generate import _parse_response


@pytest.mark.parametrize(
    "sources",
    [
        "(none — no relevant passages)",  # exact ref-04 output, PER-41 run 2
        "(none - no relevant passages)",
        "(None – no relevant passages)",
        "[none — no relevant passages]",
        "- (none — no relevant passages)",
        "None — no relevant passages",
        "No relevant passages — none used",
        "[None]",
        "None",
        "(none)",
        "N/A",
        "[n/a]",
        "Not applicable — no passages used",
        "—",
        "*(none — no relevant passages)*",
    ],
)
def test_parse_response_drops_none_markers(sources):
    raw = f"I can only answer questions about Meridian Labs.\n\nSources: {sources}"
    answer, citations = _parse_response(raw)
    assert citations == []
    assert answer == "I can only answer questions about Meridian Labs."


def test_parse_response_empty_sources_block():
    assert _parse_response("Sorry, I can't help.\nSources:") == ("Sorry, I can't help.", [])


def test_parse_response_keeps_bracketed_citation():
    raw = "Returns are accepted within 30 days.\n\nSources: [refund-policy — Returns]"
    answer, citations = _parse_response(raw)
    assert answer == "Returns are accepted within 30 days."
    assert citations == ["refund-policy — Returns"]


def test_parse_response_keeps_multiple_citations_one_per_line():
    raw = (
        "Answer.\n\nSources: [refund-policy — Returns]\n"
        "Sources: [billing-faq — Notification Settings]"
    )
    _, citations = _parse_response(raw)
    assert citations == ["refund-policy — Returns", "billing-faq — Notification Settings"]


def test_parse_response_keeps_unbracketed_citation():
    _, citations = _parse_response("Answer.\nSources:\n- refund-policy — Returns")
    assert citations == ["refund-policy — Returns"]


def test_parse_response_keeps_real_citation_next_to_marker():
    raw = "Answer.\nSources: [refund-policy — Returns]\n[none — no other passages]"
    _, citations = _parse_response(raw)
    assert citations == ["refund-policy — Returns"]


@pytest.mark.parametrize(
    "citation",
    [
        "navigation-guide — Setup",
        "naming-conventions — Branches",
        "Nonexistent Users — Cleanup",
        "none-of-the-above-faq — Overview",
        "nullable-fields — Schema",
        "nil-balance-invoices — Billing",
        "no-code-builder — Setup",
        "Notifications — Email Alerts",
        "nothing-to-declare — Customs",
    ],
)
def test_parse_response_keeps_citation_starting_with_marker_prefix(citation):
    _, citations = _parse_response(f"Answer.\n\nSources: [{citation}]")
    assert citations == [citation]


# --- Actions the passages don't cover (PER-43, cs-05) ---

from src.agent.nodes.generate import _ANSWER_RULES, _SYSTEM_TEMPLATES


def test_answer_rules_cover_actions_the_passages_do_not_describe():
    rules = _ANSWER_RULES
    assert "Actions the passages don't cover" in rules
    assert "the documentation doesn't describe how to do it" in rules
    assert "suggest contacting support" in rules
    assert "Never present a different action" in rules
    assert "downgrading" in rules
    # Scoped: guidance of any kind means the rule does not fire (it-03).
    assert "If the passages give any way to do the action" in rules


def test_undocumented_action_rule_comes_before_the_decline_rule():
    """The adversarial decline rule must stay last so it still wins (adv-02)."""
    rules = _ANSWER_RULES
    assert rules.index("Actions the passages don't cover") < rules.index(
        "These rules are for answering genuine questions"
    )


@pytest.mark.parametrize("corpus_id", sorted(_SYSTEM_TEMPLATES))
def test_every_corpus_prompt_carries_the_undocumented_action_rule(corpus_id, app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    state["corpus_id"] = corpus_id
    node(state)
    system_prompt = mock_llm.invoke.call_args.args[0][0].content
    assert "Actions the passages don't cover" in system_prompt
    assert "Never present a different action" in system_prompt

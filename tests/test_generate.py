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


async def test_generate_node_returns_answer(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    result = await node(state)
    assert result["answer"] is not None
    assert len(result["answer"]) > 0


async def test_generate_node_parses_citations(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    result = await node(state)
    assert isinstance(result["citations"], list)
    assert len(result["citations"]) > 0


async def test_generate_node_strips_sources_from_answer(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    result = await node(state)
    # The answer text should not contain the raw "Sources:" suffix
    assert "Sources:" not in result["answer"]


async def test_generate_node_llm_invoked(app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    await node(state)
    mock_llm.astream.assert_called_once()
    # The retrieved chunk must reach the LLM as context.
    messages = mock_llm.astream.call_args.args[0]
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
async def test_every_corpus_prompt_carries_the_undocumented_action_rule(corpus_id, app_config, mock_llm):
    node = make_generate_node(app_config, llm=mock_llm)
    state = _state_with_chunks()
    state["corpus_id"] = corpus_id
    await node(state)
    system_prompt = mock_llm.astream.call_args.args[0][0].content
    assert "Actions the passages don't cover" in system_prompt
    assert "Never present a different action" in system_prompt


# --- Sources first (PER-52, AC-7) ---

import logging

from src.agent.nodes.generate import _parse_with_format


@pytest.mark.parametrize("corpus_id", sorted(_SYSTEM_TEMPLATES))
def test_every_corpus_prompt_asks_for_sources_first(corpus_id):
    prompt = _SYSTEM_TEMPLATES[corpus_id]
    assert "begin every response with a Sources block" in prompt
    assert "Then write one blank line, then your answer" in prompt
    assert "If you decline a request, write Sources: alone on the first line" in prompt
    assert prompt.rstrip().endswith("write only: Sources:")
    assert "end your response with a Sources block" not in prompt
    # The answer rules are unchanged and still come before the format rules.
    assert _ANSWER_RULES in prompt
    assert prompt.index(_ANSWER_RULES) < prompt.index("Response format")


def test_sources_first_reply():
    raw = (
        "Sources: [refund-policy — Returns]\n"
        "[billing-faq — Refunds]\n\n"
        "Returns are accepted within 30 days."
    )
    assert _parse_with_format(raw) == (
        "Returns are accepted within 30 days.",
        ["refund-policy — Returns", "billing-faq — Refunds"],
        "sources_first",
    )


def test_sources_first_one_sources_line_per_citation():
    raw = (
        "\n  Sources: [refund-policy — Returns]\n"
        "Sources: [billing-faq — Refunds]\n"
        "   \n"
        "Answer line one.\n\nAnswer line two."
    )
    answer, citations, fmt = _parse_with_format(raw)
    assert answer == "Answer line one.\n\nAnswer line two."
    assert citations == ["refund-policy — Returns", "billing-faq — Refunds"]
    assert fmt == "sources_first"


def test_sources_first_with_crlf_line_endings():
    raw = "Sources: [refund-policy — Returns]\r\n\r\nReturns are accepted."
    answer, citations, fmt = _parse_with_format(raw)
    assert answer == "Returns are accepted."
    assert citations == ["refund-policy — Returns"]
    assert fmt == "sources_first"


def test_sources_first_citations_only_come_from_the_block():
    raw = "Sources: [refund-policy — Returns]\n\nSee [the portal] for details."
    answer, citations, _ = _parse_with_format(raw)
    assert citations == ["refund-policy — Returns"]
    assert answer == "See [the portal] for details."


def test_sources_first_drops_placeholders():
    raw = "Sources: [refund-policy — Returns]\n[none — no other passages]\n\nAnswer."
    assert _parse_with_format(raw)[1] == ["refund-policy — Returns"]


def test_sources_first_only_placeholders_is_a_refusal():
    raw = "Sources: (none — no relevant passages)\n\nI can't find that in the documentation."
    answer, citations, fmt = _parse_with_format(raw)
    assert citations == []
    assert fmt == "empty_sources"


@pytest.mark.parametrize("raw", ["Sources:", "Sources:\n", "  Sources:  \n\n  "])
def test_sources_alone_is_empty_sources(raw):
    assert _parse_with_format(raw) == ("", [], "empty_sources")


@pytest.mark.parametrize(
    "raw",
    [
        "Sources: [refund-policy — Returns]",  # no blank line, no answer
        "Sources: [refund-policy — Returns]\n\n   \n",  # blank answer
        "Sources: [refund-policy — Returns]\n\nSources: [billing-faq — Refunds]",
    ],
)
def test_sources_first_empty_answer_has_no_citations(raw):
    answer, citations, fmt = _parse_with_format(raw)
    assert answer == ""
    assert citations == []
    assert fmt == "empty_sources"


@pytest.mark.parametrize(
    "raw",
    [
        "Sources: [refund-policy — Returns]\nReturns are accepted within 30 days.",
        "Sources: [refund-policy — Returns]\r\nReturns are accepted within 30 days.",
        "Sources: [refund-policy — Returns]\n[billing-faq — Refunds]\n"
        "Returns are accepted within 30 days.",
        "Sources: [refund-policy — Returns]\nSources: [billing-faq — Refunds]\n"
        "Returns are accepted within 30 days.",
        "Sources:\n- [refund-policy — Returns]\n* [billing-faq — Refunds]\n"
        "Returns are accepted within 30 days.",
    ],
)
def test_sources_first_without_blank_line_keeps_the_answer(raw):
    answer, citations, fmt = _parse_with_format(raw)
    assert answer == "Returns are accepted within 30 days."
    assert citations[0] == "refund-policy — Returns"
    assert fmt == "sources_first"


def test_sources_first_without_blank_line_keeps_multiline_answer():
    raw = (
        "Sources: [refund-policy — Returns]\n"
        "Returns are accepted within 30 days.\n"
        "[See the portal] for the form.\n\n"
        "Refunds take 5 days."
    )
    answer, citations, _ = _parse_with_format(raw)
    assert citations == ["refund-policy — Returns"]
    assert answer == (
        "Returns are accepted within 30 days.\n"
        "[See the portal] for the form.\n\n"
        "Refunds take 5 days."
    )


@pytest.mark.parametrize(
    "raw, citations",
    [
        ("Sources: Returns Policy — Returns\n\nWithin 30 days.", ["Returns Policy — Returns"]),
        ("Sources: Returns Policy — Returns\nWithin 30 days.", ["Returns Policy — Returns"]),
        ("Sources: refund-policy - Returns\n\nWithin 30 days.", ["refund-policy - Returns"]),
        (
            "Sources:\n- Returns Policy — Returns\n• Billing FAQ — Refunds\n\nWithin 30 days.",
            ["Returns Policy — Returns", "Billing FAQ — Refunds"],
        ),
        (
            "Sources:\n- Returns Policy — Returns\nWithin 30 days.",
            ["Returns Policy — Returns"],
        ),
    ],
)
def test_sources_first_keeps_unbracketed_citations(raw, citations):
    assert _parse_with_format(raw) == ("Within 30 days.", citations, "sources_first")


def test_sources_first_unbracketed_placeholder_is_a_refusal():
    raw = "Sources: None — no relevant passages\n\nI can't find that."
    assert _parse_with_format(raw)[1:] == ([], "empty_sources")


@pytest.mark.parametrize(
    "first_answer_line",
    ["[See the portal] is the form.", "- [See the portal] is the form."],
)
def test_sources_first_answer_starting_with_brackets_is_not_a_citation(first_answer_line):
    raw = f"Sources: [refund-policy — Returns]\n{first_answer_line}\nRefunds take 5 days."
    answer, citations, fmt = _parse_with_format(raw)
    assert citations == ["refund-policy — Returns"]
    assert answer == f"{first_answer_line}\nRefunds take 5 days."
    assert fmt == "sources_first"


def test_sources_first_bulleted_answer_after_bracketed_block_is_not_a_citation():
    raw = "Sources: [refund-policy — Returns]\n- Monthly plans — no refund\n- Annual plans — prorated"
    answer, citations, _ = _parse_with_format(raw)
    assert citations == ["refund-policy — Returns"]
    assert answer == "- Monthly plans — no refund\n- Annual plans — prorated"


@pytest.mark.parametrize(
    "first_line",
    ["Sources: Returns Policy — Returns", "Sources: [refund-policy — Returns]"],
)
@pytest.mark.parametrize(
    "answer",
    [
        "- Monthly plans — no refund\n- Annual plans — prorated",
        "* **Monthly plans** - no refund",
        "Monthly plans — no refund.",
    ],
)
def test_sources_first_dash_answer_after_named_source_is_not_a_citation(first_line, answer):
    _, citations, _ = _parse_with_format(f"{first_line}\n{answer}")
    assert len(citations) == 1
    assert _parse_with_format(f"{first_line}\n{answer}")[0] == answer


@pytest.mark.parametrize(
    "bullets",
    [
        "- Monthly plans — no refund\n- Annual plans — prorated",  # answer list
        "- Billing FAQ — Refunds",  # looks the same; kept in the answer too
    ],
)
def test_sources_first_named_line_then_bulleted_dash_lines_stay_in_answer(bullets):
    """After a named source, bulleted dash lines are never taken as citations,
    even when a blank line follows: a bulleted answer must not become sources."""
    raw = f"Sources: Returns Policy — Returns\n{bullets}\n\nHere is the summary."
    answer, citations, fmt = _parse_with_format(raw)
    assert citations == ["Returns Policy — Returns"]
    assert answer == f"{bullets}\n\nHere is the summary."
    assert fmt == "sources_first"


def test_sources_first_bare_line_then_star_bulleted_sources():
    raw = "Sources:\n- Billing FAQ — Refunds\n* Pricing Tiers - Changing Plans\n\nWithin 30 days."
    assert _parse_with_format(raw) == (
        "Within 30 days.",
        ["Billing FAQ — Refunds", "Pricing Tiers - Changing Plans"],
        "sources_first",
    )


def test_sources_first_comma_separated_bracket_line_is_a_citation_line():
    raw = "Sources:\n[refund-policy — Returns], [billing-faq — Refunds]\nWithin 30 days."
    assert _parse_with_format(raw) == (
        "Within 30 days.",
        ["refund-policy — Returns", "billing-faq — Refunds"],
        "sources_first",
    )


def test_sources_first_drops_trailing_sources_block():
    raw = (
        "Sources: [refund-policy — Returns]\n\n"
        "Returns are accepted within 30 days.\n\n"
        "Sources: [refund-policy — Returns]\n[billing-faq — Refunds]\nExtra text."
    )
    answer, citations, fmt = _parse_with_format(raw)
    assert answer == "Returns are accepted within 30 days."
    assert citations == ["refund-policy — Returns"]
    assert fmt == "sources_first"


def test_sources_first_keeps_sources_word_inside_a_line():
    raw = "Sources: [hr-handbook — Leave]\n\nAsk HR. Other Sources: are not listed."
    answer, _, _ = _parse_with_format(raw)
    assert answer == "Ask HR. Other Sources: are not listed."


def test_sources_last_reply_parses_as_before():
    raw = "Returns are accepted within 30 days.\n\nSources: [refund-policy — Returns]"
    assert _parse_with_format(raw) == (
        "Returns are accepted within 30 days.",
        ["refund-policy — Returns"],
        "sources_last",
    )


def test_reply_without_sources_is_sources_last_with_no_citations():
    assert _parse_with_format("Just an answer.") == ("Just an answer.", [], "sources_last")


def test_sources_last_empty_answer_has_no_citations():
    assert _parse_with_format("   ") == ("", [], "sources_last")


def test_parse_response_returns_answer_and_citations_only():
    raw = "Sources: [refund-policy — Returns]\n\nReturns are accepted."
    assert _parse_response(raw) == ("Returns are accepted.", ["refund-policy — Returns"])


@pytest.mark.parametrize(
    "content, fmt",
    [
        ("Sources: [Returns Policy — Returns]\n\nWithin 30 days.", "sources_first"),
        ("Within 30 days.\nSources: [Returns Policy — Returns]", "sources_last"),
        ("Sources:", "empty_sources"),
    ],
)
async def test_generate_node_logs_format_once(app_config, mock_llm, caplog, content, fmt):
    mock_llm.response.content = content
    node = make_generate_node(app_config, llm=mock_llm)
    with caplog.at_level(logging.INFO, logger="src.agent.nodes.generate"):
        await node(_state_with_chunks())
    lines = [r.getMessage() for r in caplog.records if r.name == "src.agent.nodes.generate"]
    assert lines == [f"generate format={fmt}"]


async def test_generate_node_empty_sources_gives_no_citations(app_config, mock_llm):
    mock_llm.response.content = "Sources:"
    node = make_generate_node(app_config, llm=mock_llm)
    assert await node(_state_with_chunks()) == {"answer": "", "citations": []}

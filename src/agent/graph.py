"""Assembles the LangGraph StateGraph.

Node factories are called at startup with shared dependencies injected.
Conditional edges use pure routing functions from src/agent/routing/.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.vectorstores import VectorStore
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph

from src.agent.nodes.escalate import make_escalate_node
from src.agent.nodes.generate import make_generate_node
from src.agent.nodes.refuse import refuse_node
from src.agent.nodes.retrieve import make_retrieve_node
from src.agent.routing.check_confidence import check_confidence_node, make_route_confidence
from src.agent.routing.grade_relevance import make_grade_relevance
from src.agent.routing.intent_router import route_intent
from src.agent.state import AgentState
from src.channels.base import AgentInput
from src.config import AppConfig


def build_graph(
    app_config: AppConfig,
    llm: BaseChatModel,
    vector_store: VectorStore,
    escalation_handler: object,
    checkpointer: BaseCheckpointSaver,
) -> object:
    """Build and compile the LangGraph StateGraph.

    checkpointer must already be an opened BaseCheckpointSaver instance
    (not a context manager) — caller is responsible for its lifecycle.
    """
    retrieve_node = make_retrieve_node(app_config, vector_store=vector_store)
    generate_node = make_generate_node(app_config, llm=llm)
    escalate_node = make_escalate_node(app_config, escalation_handler=escalation_handler)
    grade_relevance = make_grade_relevance(app_config)

    builder = StateGraph(AgentState)

    builder.add_node("retrieve", retrieve_node)
    builder.add_node("generate", generate_node)
    builder.add_node("check_confidence_node", check_confidence_node)
    builder.add_node("refuse", refuse_node)
    builder.add_node("escalate", escalate_node)

    # Entry: detect escalation intent before retrieval
    builder.set_conditional_entry_point(
        route_intent,
        {"retrieve": "retrieve", "escalate": "escalate"},
    )

    builder.add_conditional_edges(
        "retrieve",
        grade_relevance,
        {"sufficient": "generate", "insufficient": "refuse"},
    )
    builder.add_edge("generate", "check_confidence_node")
    builder.add_conditional_edges(
        "check_confidence_node",
        make_route_confidence(app_config),
        {"confident": END, "uncertain": "refuse"},
    )
    builder.add_edge("refuse", END)
    builder.add_edge("escalate", END)

    return builder.compile(checkpointer=checkpointer)


def _build_initial_state(agent_input: AgentInput) -> AgentState:
    import uuid
    return {
        "query": agent_input.query,
        "channel_id": agent_input.channel_id,
        "corpus_id": agent_input.corpus_id,
        "session_id": agent_input.session_id,
        "request_id": str(uuid.uuid4()),
        "retrieved_chunks": [],
        "answer": None,
        "citations": [],
        "confidence": 0.0,
        "refusal_triggered": False,
        "escalation_flag": False,
        "transcript": agent_input.raw_transcript,
    }


def invoke_graph(
    graph: object,
    agent_input: AgentInput,
    app_config: AppConfig,  # named app_config to avoid collision with LangGraph's config: RunnableConfig
) -> AgentState:
    """Synchronous graph invocation — used by eval.py via the HTTP /chat endpoint."""
    langgraph_config = {"configurable": {"thread_id": agent_input.session_id}}
    result = graph.invoke(_build_initial_state(agent_input), config=langgraph_config)  # type: ignore[union-attr]
    return result


async def ainvoke_graph(
    graph: object,
    agent_input: AgentInput,
    app_config: AppConfig,
) -> AgentState:
    """Async graph invocation — used by the WebSocket and HTTP /chat handlers."""
    langgraph_config = {"configurable": {"thread_id": agent_input.session_id}}
    result = await graph.ainvoke(_build_initial_state(agent_input), config=langgraph_config)  # type: ignore[union-attr]
    return result


async def astream_graph(
    graph: object,
    agent_input: AgentInput,
    app_config: AppConfig,
) -> AsyncIterator[tuple[str, Any]]:
    """Streamed graph run — used by /ws when the client sends `stream: true`.

    Yields `("custom", event)` for each event a node emits (see
    src/agent/stream_events.py) and `("values", state)` after each step; the
    last `values` state is the same final state `ainvoke_graph` returns.
    """
    langgraph_config = {"configurable": {"thread_id": agent_input.session_id}}
    async for mode, chunk in graph.astream(  # type: ignore[union-attr]
        _build_initial_state(agent_input),
        config=langgraph_config,
        stream_mode=["custom", "values"],
    ):
        yield mode, chunk

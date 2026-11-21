"""Assembles the LangGraph StateGraph.

Node factories are called at startup with shared dependencies injected.
Conditional edges use pure routing functions from src/agent/routing/.
"""
from __future__ import annotations

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.vectorstores import VectorStore
from langgraph.graph import END, StateGraph
from langgraph.checkpoint.postgres import PostgresSaver

from src.agent.nodes.escalate import make_escalate_node
from src.agent.nodes.generate import make_generate_node
from src.agent.nodes.refuse import refuse_node
from src.agent.nodes.retrieve import make_retrieve_node
from src.agent.routing.check_confidence import check_confidence_node, route_confidence
from src.agent.routing.grade_relevance import make_grade_relevance
from src.agent.state import AgentState
from src.channels.base import AgentInput
from src.config import AppConfig


def build_graph(
    app_config: AppConfig,
    llm: BaseChatModel,
    vector_store: VectorStore,
    escalation_handler: object,
) -> tuple[object, PostgresSaver]:
    """Build and compile the LangGraph StateGraph.

    Returns (compiled_graph, checkpointer).
    The checkpointer must be opened as a context manager by the caller
    before the graph can be invoked.
    """
    # Node factories
    retrieve_node = make_retrieve_node(app_config, vector_store=vector_store)
    generate_node = make_generate_node(app_config, llm=llm)
    escalate_node = make_escalate_node(app_config, escalation_handler=escalation_handler)
    grade_relevance = make_grade_relevance(app_config)

    # Build graph
    builder = StateGraph(AgentState)

    builder.add_node("retrieve", retrieve_node)
    builder.add_node("generate", generate_node)
    builder.add_node("check_confidence_node", check_confidence_node)
    builder.add_node("refuse", refuse_node)
    builder.add_node("escalate", escalate_node)

    builder.set_entry_point("retrieve")

    builder.add_conditional_edges(
        "retrieve",
        grade_relevance,
        {"sufficient": "generate", "insufficient": "refuse"},
    )
    builder.add_edge("generate", "check_confidence_node")
    builder.add_conditional_edges(
        "check_confidence_node",
        route_confidence,
        {"confident": END, "uncertain": "refuse"},
    )
    builder.add_edge("refuse", END)
    builder.add_edge("escalate", END)

    # PostgreSQL checkpointer — psycopg3 (psycopg[binary]>=3.1.1)
    checkpointer = PostgresSaver.from_conn_string(app_config.supabase_db_url)

    compiled = builder.compile(checkpointer=checkpointer)
    return compiled, checkpointer


def invoke_graph(
    graph: object,
    agent_input: AgentInput,
    app_config: AppConfig,  # named app_config to avoid collision with LangGraph's config: RunnableConfig
) -> AgentState:
    """Invoke the compiled graph for one chat turn."""
    import uuid

    # Build initial state for this turn
    initial_state: AgentState = {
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

    # LangGraph checkpointer thread config
    langgraph_config = {"configurable": {"thread_id": agent_input.session_id}}

    result = graph.invoke(initial_state, config=langgraph_config)  # type: ignore[union-attr]
    return result

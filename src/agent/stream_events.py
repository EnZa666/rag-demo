"""Custom stream events emitted by graph nodes (PER-47).

Nodes call `emit` with a small dict; `/ws` with `stream: true` runs the graph
with `astream(..., stream_mode=["custom", "values"])` and forwards each event to
the client. Under `ainvoke` (`POST /chat`, non-stream `/ws`) LangGraph drops
them. Outside any graph run (a node called directly in a unit test) `emit` does
nothing.
"""
from __future__ import annotations

from typing import Any

from langgraph.config import get_stream_writer

STAGE_RETRIEVING = "retrieving"
STAGE_GENERATING = "generating"


def emit(payload: dict[str, Any]) -> None:
    try:
        writer = get_stream_writer()
    except RuntimeError:  # not inside a graph run
        return
    writer(payload)

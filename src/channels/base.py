"""Channel adapter interface.

Each entry point normalises its raw request format to AgentInput
before invoking the graph. The graph never inspects the raw request.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class AgentInput:
    query: str
    session_id: str
    channel_id: str    # "web" | "email"
    corpus_id: str
    raw_transcript: str


class ChannelAdapter(Protocol):
    def normalise(self, raw_input: object) -> AgentInput: ...

"""generate node — builds answer + citations from retrieved chunks."""
from __future__ import annotations

import re
from typing import Callable

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from src.agent.state import AgentState
from src.config import AppConfig

_SYSTEM_TEMPLATES: dict[str, str] = {
    "customer_support": (
        "You are a helpful customer support agent for Meridian Labs, a project "
        "management SaaS platform. Answer the user's question using ONLY the "
        "document passages provided below. If the passages do not contain the "
        "answer, say so and do not invent information.\n\n"
        "{context}\n\n"
        "You MUST end your response with a Sources block. "
        "If you used ANY information from the passages (even partially), "
        "cite every passage you drew on, one per line, in this exact format:\n"
        "Sources: [Document Title — Section Name]\n"
        "If the passages contain NO relevant information at all, write only: Sources:"
    ),
    "hr_portal": (
        "You are an HR assistant for Meridian Labs. Answer questions about "
        "company policies, benefits, and procedures using ONLY the document "
        "passages provided below. Do not invent policy details.\n\n"
        "{context}\n\n"
        "You MUST end your response with a Sources block. "
        "If you used ANY information from the passages (even partially), "
        "cite every passage you drew on, one per line, in this exact format:\n"
        "Sources: [Document Title — Section Name]\n"
        "If the passages contain NO relevant information at all, write only: Sources:"
    ),
    "internal_it": (
        "You are an IT help desk assistant for Meridian Labs. Answer questions "
        "about IT processes, tools, and security policies using ONLY the "
        "document passages provided below. Do not invent technical details.\n\n"
        "{context}\n\n"
        "You MUST end your response with a Sources block. "
        "If you used ANY information from the passages (even partially), "
        "cite every passage you drew on, one per line, in this exact format:\n"
        "Sources: [Document Title — Section Name]\n"
        "If the passages contain NO relevant information at all, write only: Sources:"
    ),
}
_DEFAULT_SYSTEM = _SYSTEM_TEMPLATES["customer_support"]

_CITATION_RE = re.compile(r"\[([^\]]+)\]")


def make_generate_node(
    app_config: AppConfig,
    llm: BaseChatModel,
) -> Callable[[AgentState], dict]:
    def generate(state: AgentState) -> dict:
        chunks = state["retrieved_chunks"]
        context_parts = []
        for chunk in chunks:
            title = chunk.get("doc_id", "Unknown")
            section = chunk.get("section_title", "")
            context_parts.append(f"[{title} — {section}]\n{chunk['text']}")
        context = "\n\n---\n\n".join(context_parts)

        template = _SYSTEM_TEMPLATES.get(state["corpus_id"], _DEFAULT_SYSTEM)
        system_prompt = template.format(context=context)

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=state["query"]),
        ]
        response = llm.invoke(messages)
        content = response.content if hasattr(response, "content") else response
        if isinstance(content, list):
            # Gemini returns a list of content parts; join text parts
            raw = "".join(
                part["text"] if isinstance(part, dict) else str(part)
                for part in content
            )
        else:
            raw = str(content)

        answer, citations = _parse_response(raw)
        return {"answer": answer, "citations": citations}

    return generate


def _parse_response(raw: str) -> tuple[str, list[str]]:
    """Split on the FIRST 'Sources:' occurrence and collect all citations after it."""
    marker = "Sources:"
    idx = raw.find(marker)
    if idx == -1:
        return raw.strip(), []

    answer = raw[:idx].strip()
    sources_block = raw[idx + len(marker):]

    # Grab every [...] bracketed citation anywhere in the sources block
    citations = [c.strip() for c in _CITATION_RE.findall(sources_block)]

    # Fallback: unbracketed "Doc — Section" lines
    if not citations:
        for line in sources_block.splitlines():
            line = line.strip()
            if line and (" — " in line or " - " in line):
                citations.append(line.lstrip("•- ").strip())

    return answer, citations

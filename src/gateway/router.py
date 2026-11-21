"""LLM factory.

Uses LangChain's init_chat_model with correct provider name strings.

IMPORTANT — provider name strings:
  "google_genai"  for Gemini (NOT "google")
  "ollama"        for Ollama (NOT "ollama/llama3.2" or similar)
  "anthropic"     for Claude
  "openai"        for GPT
"""
from __future__ import annotations

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from src.config import AppConfig


def build_llm(config: AppConfig) -> BaseChatModel:
    """Return a BaseChatModel for the configured provider."""
    return init_chat_model(
        model=config.llm.model,
        model_provider=config.llm.provider,
        temperature=config.llm.temperature,
    )

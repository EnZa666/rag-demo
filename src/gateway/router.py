"""LLM factory.

Uses LangChain's init_chat_model for standard providers, or ChatOpenAI
directly when a custom api_base_url is set (OpenAI-compatible endpoints).

IMPORTANT — provider name strings:
  "google_genai"  for Gemini (NOT "google")
  "ollama"        for Ollama (NOT "ollama/llama3.2" or similar)
  "anthropic"     for Claude
  "openai"        for GPT or any OpenAI-compatible endpoint
"""
from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from src.config import AppConfig


def build_llm(config: AppConfig) -> BaseChatModel:
    """Return a BaseChatModel for the configured provider."""
    if config.llm.provider == "openai" and config.llm.api_base_url:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=config.llm.model,
            temperature=config.llm.temperature,
            base_url=config.llm.api_base_url,
            api_key=config.ark_api_key or "placeholder",  # type: ignore[arg-type]
        )

    from langchain.chat_models import init_chat_model
    kwargs: dict = dict(
        model=config.llm.model,
        model_provider=config.llm.provider,
        temperature=config.llm.temperature,
    )
    if config.llm.provider == "google_genai":
        kwargs["google_api_key"] = config.google_api_key
    return init_chat_model(**kwargs)

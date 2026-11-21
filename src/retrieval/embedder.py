"""Embedder factory.

Returns a LangChain Embeddings instance based on config.
Changing the model or provider requires dropping and recreating the chunks table.
"""
from __future__ import annotations

from langchain_core.embeddings import Embeddings

from src.config import AppConfig


def build_embedder(config: AppConfig) -> Embeddings:
    if config.embedder.provider == "google_genai":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        kwargs: dict = dict(
            model=config.embedder.model,
            google_api_key=config.google_api_key,  # type: ignore[arg-type]
        )
        if config.embedder.output_dimensionality is not None:
            kwargs["task_type"] = "RETRIEVAL_DOCUMENT"
            kwargs["output_dimensionality"] = config.embedder.output_dimensionality
        return GoogleGenerativeAIEmbeddings(**kwargs)

    if config.embedder.provider == "openai":
        from langchain_openai import OpenAIEmbeddings

        kwargs: dict = dict(
            model=config.embedder.model,
            api_key=config.ark_api_key or "placeholder",  # type: ignore[arg-type]
            # Disable length-checking so LangChain sends plain strings rather
            # than tiktoken integer-array batches, which Ark rejects.
            check_embedding_ctx_length=False,
        )
        if config.embedder.api_base_url:
            kwargs["base_url"] = config.embedder.api_base_url
        if config.embedder.output_dimensionality is not None:
            kwargs["dimensions"] = config.embedder.output_dimensionality
        return OpenAIEmbeddings(**kwargs)

    raise ValueError(f"Unknown embedder provider: {config.embedder.provider!r}")

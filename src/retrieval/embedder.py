"""Embedder factory.

Returns a LangChain Embeddings instance based on config.
Embedding dimension is fixed at 768 (text-embedding-004).
Changing the model requires dropping and recreating the chunks table.
"""
from __future__ import annotations

from langchain_core.embeddings import Embeddings

from src.config import AppConfig


def build_embedder(config: AppConfig) -> Embeddings:
    if config.embedder.provider == "google_genai":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(
            model=config.embedder.model,
            google_api_key=config.google_api_key,  # type: ignore[arg-type]
        )
    raise ValueError(f"Unknown embedder provider: {config.embedder.provider!r}")

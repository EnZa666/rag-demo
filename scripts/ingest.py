"""Corpus ingestion CLI.

Usage:
  python scripts/ingest.py --corpus-id customer_support
  python scripts/ingest.py --corpus-id customer_support --file billing-faq.md
  python scripts/ingest.py --corpus-id customer_support --drop-and-recreate
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow running as a script from repo root
sys.path.insert(0, str(Path(__file__).parent.parent))

from langchain_core.documents import Document

from src.config import load_config
from src.ingestion.chunker import chunk_document
from src.ingestion.parsers.markdown_parser import MarkdownParser
from src.retrieval.embedder import build_embedder
from src.retrieval.vector_store import build_vector_store

_ROOT = Path(__file__).parent.parent


def ingest_file(
    file_path: Path,
    vector_store: object,
    parser: MarkdownParser,
    verbose: bool = True,
    chunking: str = "section",
) -> int:
    """Parse, chunk, and add one file to the vector store. Returns chunk count."""
    parsed = parser.parse(file_path)
    chunks = chunk_document(parsed, style=chunking)

    docs = [
        Document(
            page_content=chunk.content,
            metadata={
                "doc_id": chunk.doc_id,
                "corpus_id": chunk.corpus_id,
                "source_filename": chunk.source_filename,
                "section_title": chunk.section_title,
                "chunk_index": chunk.chunk_index,
            },
        )
        for chunk in chunks
    ]

    if docs:
        vector_store.add_documents(docs)  # type: ignore[attr-defined]

    if verbose:
        print(f"  {file_path.name}: {len(chunks)} chunks")
    return len(chunks)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest corpus documents into Supabase pgvector.")
    parser.add_argument("--corpus-id", required=True, choices=["customer_support", "hr_portal", "internal_it"])
    parser.add_argument("--file", default=None, help="Single filename within the corpus directory.")
    parser.add_argument(
        "--drop-and-recreate",
        action="store_true",
        help="Drop and recreate the chunks table (use when swapping embedding model).",
    )
    args = parser.parse_args()

    print("Loading config...")
    config = load_config()

    print(
        f"Building embedder and vector store (table {config.vector_store.table_name}, "
        f"chunking {config.vector_store.chunking})..."
    )
    embedder = build_embedder(config)
    vs = build_vector_store(config, embedder, write=True)

    if args.drop_and_recreate:
        print("WARNING: --drop-and-recreate is not automated. Run migrations/001_create_chunks_table.sql manually.")
        print("Proceeding with ingestion into existing table.")

    corpus_dir = _ROOT / "data" / "corpus" / args.corpus_id
    if not corpus_dir.exists():
        print(f"Corpus directory not found: {corpus_dir}", file=sys.stderr)
        sys.exit(1)

    md_parser = MarkdownParser()
    total_docs = 0
    total_chunks = 0
    errors: list[str] = []

    if args.file:
        files = [corpus_dir / args.file]
    else:
        files = sorted(corpus_dir.glob("*.md"))

    print(f"Ingesting {len(files)} file(s) from {corpus_dir}...")
    for i, fp in enumerate(files):
        try:
            n = ingest_file(fp, vs, md_parser, chunking=config.vector_store.chunking)
            total_docs += 1
            total_chunks += n
        except Exception as exc:
            errors.append(f"{fp.name}: {exc}")
            print(f"  ERROR {fp.name}: {exc}", file=sys.stderr)
        # Free tier: 100 embed requests/min. Wait between files to avoid 429s.
        if i < len(files) - 1:
            time.sleep(30)

    print(f"\nDone. {total_docs} documents, {total_chunks} chunks.")
    if errors:
        print(f"{len(errors)} error(s):")
        for e in errors:
            print(f"  {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()

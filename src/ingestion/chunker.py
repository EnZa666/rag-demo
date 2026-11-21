"""Splits ParsedDocuments into Chunks for embedding."""
from __future__ import annotations

from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .parsers.base import ParsedDocument

_SPLITTER = RecursiveCharacterTextSplitter(
    chunk_size=2000,
    chunk_overlap=200,
    length_function=len,
)


@dataclass
class Chunk:
    doc_id: str
    corpus_id: str
    source_filename: str
    section_title: str
    chunk_index: int
    content: str


def chunk_document(doc: ParsedDocument) -> list[Chunk]:
    """Split a ParsedDocument into Chunks, one or more per section."""
    chunks: list[Chunk] = []
    global_index = 0

    for section_title, section_body in doc.sections:
        # Prepend section title so each chunk can be cited in isolation.
        full_text = f"{section_title}\n\n{section_body}"
        split_texts = _SPLITTER.split_text(full_text)
        for text in split_texts:
            chunks.append(
                Chunk(
                    doc_id=doc.doc_id,
                    corpus_id=doc.corpus_id,
                    source_filename=doc.source_filename,
                    section_title=section_title,
                    chunk_index=global_index,
                    content=text,
                )
            )
            global_index += 1

    return chunks

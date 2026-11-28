"""Splits ParsedDocuments into Chunks for embedding.

Two styles (vector_store.chunking in config.yaml):

  section  The original style. Each chunk is the section title, a blank line,
           then up to 2000 characters of the section body. A document's text
           before its first ## heading becomes an "Overview" section, even when
           that text is only the "# Title" line.
  titled   PER-41. Every chunk, including each piece of a long section, starts
           with "Document Title — Section", so it says which document and
           section it comes from. The "# Title" line is dropped from the text
           before the first heading, and an "Overview" left with no other text
           makes no chunk.

A table holds one style; changing style means ingesting into a new table.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .parsers.base import ParsedDocument

CHUNK_SIZE = 2000
CHUNK_OVERLAP = 200
CHUNKING_STYLES = ("section", "titled")

_SPLITTER = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
    length_function=len,
)

# A leading Markdown H1 line ("# Remote Work Policy").
_H1_RE = re.compile(r"\A#[ \t]+[^\n]*(?:\n|\Z)")


@dataclass
class Chunk:
    doc_id: str
    corpus_id: str
    source_filename: str
    section_title: str
    chunk_index: int
    content: str


def chunk_document(doc: ParsedDocument, style: str = "section") -> list[Chunk]:
    """Split a ParsedDocument into Chunks, one or more per section."""
    if style == "section":
        pieces = _section_pieces(doc)
    elif style == "titled":
        pieces = _titled_pieces(doc)
    else:
        raise ValueError(f"Unknown chunking style {style!r}; expected one of {CHUNKING_STYLES}")
    return [
        Chunk(
            doc_id=doc.doc_id,
            corpus_id=doc.corpus_id,
            source_filename=doc.source_filename,
            section_title=section_title,
            chunk_index=index,
            content=text,
        )
        for index, (section_title, text) in enumerate(pieces)
    ]


def _section_pieces(doc: ParsedDocument) -> list[tuple[str, str]]:
    pieces: list[tuple[str, str]] = []
    for section_title, section_body in doc.sections:
        # Prepend section title so each chunk can be cited in isolation.
        full_text = f"{section_title}\n\n{section_body}"
        pieces.extend((section_title, text) for text in _SPLITTER.split_text(full_text))
    return pieces


def _titled_pieces(doc: ParsedDocument) -> list[tuple[str, str]]:
    pieces: list[tuple[str, str]] = []
    for section_title, section_body in doc.sections:
        body = section_body
        if section_title == "Overview":
            body = _H1_RE.sub("", body, count=1).strip()
            if not body:
                continue  # heading-only preamble: no facts to retrieve
        header = f"{doc.title} — {section_title}"
        # Size the body pieces so header + body stays within CHUNK_SIZE.
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=max(CHUNK_SIZE - len(header) - 2, CHUNK_OVERLAP + 1),
            chunk_overlap=CHUNK_OVERLAP,
            length_function=len,
        )
        pieces.extend((section_title, f"{header}\n\n{text}") for text in splitter.split_text(body))
    return pieces


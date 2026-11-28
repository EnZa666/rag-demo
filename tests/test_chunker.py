"""Chunking styles (PER-41): "section" is unchanged; "titled" heads every chunk with
'Document Title — Section' and drops heading-only Overview chunks."""
from __future__ import annotations

import pytest

from src.ingestion.chunker import CHUNK_SIZE, chunk_document
from src.ingestion.parsers.base import ParsedDocument


def _doc(sections, title="Remote Work Policy"):
    return ParsedDocument(
        title=title,
        corpus_id="hr_portal",
        doc_id="hr-remote-work-policy",
        source_filename="remote-work-policy.md",
        sections=sections,
        metadata={},
    )


HEADING_ONLY = _doc([
    ("Overview", "# Remote Work Policy"),
    ("Eligible Work Locations", "Work from your home country without approval."),
])


def test_section_style_is_the_default_and_unchanged():
    chunks = chunk_document(HEADING_ONLY)
    assert chunk_document(HEADING_ONLY, style="section") == chunks
    assert [(c.section_title, c.content, c.chunk_index) for c in chunks] == [
        ("Overview", "Overview\n\n# Remote Work Policy", 0),
        ("Eligible Work Locations",
         "Eligible Work Locations\n\nWork from your home country without approval.", 1),
    ]
    assert {(c.doc_id, c.corpus_id, c.source_filename) for c in chunks} == {
        ("hr-remote-work-policy", "hr_portal", "remote-work-policy.md")
    }


def test_titled_drops_heading_only_overview_and_heads_each_chunk():
    chunks = chunk_document(HEADING_ONLY, style="titled")
    assert [(c.section_title, c.content, c.chunk_index) for c in chunks] == [
        ("Eligible Work Locations",
         "Remote Work Policy — Eligible Work Locations\n\n"
         "Work from your home country without approval.", 0),
    ]


def test_titled_keeps_overview_text_without_the_h1_line():
    doc = _doc([("Overview", "# Approved Software List\n\nTools listed here are pre-approved.")],
               title="Approved Software List")
    [chunk] = chunk_document(doc, style="titled")
    assert chunk.section_title == "Overview"
    assert chunk.content == "Approved Software List — Overview\n\nTools listed here are pre-approved."


def test_titled_keeps_overview_with_no_h1():
    doc = _doc([("Overview", "Just a flat document with no headings.")])
    [chunk] = chunk_document(doc, style="titled")
    assert chunk.content == "Remote Work Policy — Overview\n\nJust a flat document with no headings."


def test_titled_heads_every_piece_of_a_long_section_and_stays_within_size():
    body = "\n\n".join(f"Paragraph {i}. " + "word " * 60 for i in range(40))
    chunks = chunk_document(_doc([("Equipment and Internet", body)]), style="titled")
    assert len(chunks) > 1
    header = "Remote Work Policy — Equipment and Internet\n\n"
    assert all(c.content.startswith(header) for c in chunks)
    assert all(len(c.content) <= CHUNK_SIZE for c in chunks)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert {c.section_title for c in chunks} == {"Equipment and Internet"}


def test_unknown_style_raises():
    with pytest.raises(ValueError, match="Unknown chunking style"):
        chunk_document(HEADING_ONLY, style="semantic")

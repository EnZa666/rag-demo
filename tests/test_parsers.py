from pathlib import Path

import pytest
from src.ingestion.parsers.markdown_parser import MarkdownParser


# Frontmatter keys match the real corpus files under data/corpus/ (title, doc_id, corpus, ...).
SIMPLE_DOC = """\
---
title: Test Document
doc_id: test-doc
corpus: customer_support
category: returns
---

This is the preamble text.

## Section One

Content of section one.

## Section Two

Content of section two.
"""

NO_FRONTMATTER = """\
## Only Section

Content here.
"""

NO_HEADINGS = """\
Just a flat document with no headings.
"""


def _write(tmp_path: Path, text: str, name: str = "test.md") -> Path:
    """MarkdownParser.parse reads from a file path, like scripts/ingest.py and /admin/upload."""
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_parser_extracts_sections(tmp_path):
    parser = MarkdownParser()
    doc = parser.parse(_write(tmp_path, SIMPLE_DOC))
    section_titles = [title for title, _ in doc.sections]
    assert section_titles == ["Overview", "Section One", "Section Two"]
    assert dict(doc.sections)["Section One"] == "Content of section one."


def test_parser_preamble_becomes_overview(tmp_path):
    parser = MarkdownParser()
    doc = parser.parse(_write(tmp_path, SIMPLE_DOC))
    overview = dict(doc.sections).get("Overview", "")
    assert "preamble" in overview.lower()


def test_parser_frontmatter_metadata(tmp_path):
    parser = MarkdownParser()
    doc = parser.parse(_write(tmp_path, SIMPLE_DOC))
    # title, doc_id and corpus are promoted to ParsedDocument fields...
    assert doc.title == "Test Document"
    assert doc.doc_id == "test-doc"
    assert doc.corpus_id == "customer_support"
    assert doc.source_filename == "test.md"
    # ...and the remaining frontmatter keys stay in metadata.
    assert doc.metadata == {"category": "returns"}


def test_parser_no_frontmatter(tmp_path):
    parser = MarkdownParser()
    doc = parser.parse(_write(tmp_path, NO_FRONTMATTER, name="only-section.md"))
    assert doc.sections == [("Only Section", "Content here.")]
    assert doc.metadata == {}
    # Without frontmatter, title and doc_id fall back to the filename.
    assert doc.title == "Only Section"
    assert doc.doc_id == "only-section"


def test_parser_no_headings(tmp_path):
    parser = MarkdownParser()
    doc = parser.parse(_write(tmp_path, NO_HEADINGS))
    assert doc.sections == [("Overview", "Just a flat document with no headings.")]

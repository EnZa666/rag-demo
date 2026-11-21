import pytest
from src.ingestion.parsers.markdown_parser import MarkdownParser


SIMPLE_DOC = """\
---
title: Test Document
doc_id: test-doc
corpus_id: customer_support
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


def test_parser_extracts_sections():
    parser = MarkdownParser()
    doc = parser.parse(SIMPLE_DOC, source_filename="test.md")
    section_titles = [title for title, _ in doc.sections]
    assert "Overview" in section_titles
    assert "Section One" in section_titles
    assert "Section Two" in section_titles


def test_parser_preamble_becomes_overview():
    parser = MarkdownParser()
    doc = parser.parse(SIMPLE_DOC, source_filename="test.md")
    overview = dict(doc.sections).get("Overview", "")
    assert "preamble" in overview.lower()


def test_parser_frontmatter_metadata():
    parser = MarkdownParser()
    doc = parser.parse(SIMPLE_DOC, source_filename="test.md")
    assert doc.metadata.get("title") == "Test Document"
    assert doc.metadata.get("doc_id") == "test-doc"


def test_parser_no_frontmatter():
    parser = MarkdownParser()
    doc = parser.parse(NO_FRONTMATTER, source_filename="test.md")
    assert len(doc.sections) >= 1
    assert doc.metadata == {}


def test_parser_no_headings():
    parser = MarkdownParser()
    doc = parser.parse(NO_HEADINGS, source_filename="test.md")
    assert len(doc.sections) >= 1

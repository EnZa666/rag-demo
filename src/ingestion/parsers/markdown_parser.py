"""Markdown document parser.

Splits on ## headings; parses YAML frontmatter into metadata.
Falls back to the full body as a single section when no headings exist.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from .base import ParsedDocument

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_HEADING_RE = re.compile(r"^## (.+)$", re.MULTILINE)


class MarkdownParser:
    def parse(self, file_path: Path) -> ParsedDocument:
        raw = file_path.read_text(encoding="utf-8")

        # Extract YAML frontmatter
        metadata: dict = {}
        body = raw
        m = _FRONTMATTER_RE.match(raw)
        if m:
            try:
                metadata = yaml.safe_load(m.group(1)) or {}
            except yaml.YAMLError:
                metadata = {}
            body = raw[m.end():]

        title = metadata.get("title") or file_path.stem.replace("-", " ").title()
        corpus_id = metadata.get("corpus", "")
        doc_id = metadata.get("doc_id", file_path.stem)

        sections = _split_sections(body)
        return ParsedDocument(
            title=title,
            corpus_id=corpus_id,
            doc_id=doc_id,
            source_filename=file_path.name,
            sections=sections,
            metadata={k: v for k, v in metadata.items() if k not in ("title", "corpus", "doc_id")},
        )


def _split_sections(body: str) -> list[tuple[str, str]]:
    """Split body on ## headings into [(heading, body_text), ...].

    Returns [(NO_HEADING_SECTION, full_body)] if no headings found.
    """
    headings = list(_HEADING_RE.finditer(body))
    if not headings:
        content = body.strip()
        return [("Overview", content)] if content else []

    sections: list[tuple[str, str]] = []

    # Text before the first heading
    preamble = body[: headings[0].start()].strip()
    if preamble:
        sections.append(("Overview", preamble))

    for i, heading in enumerate(headings):
        section_title = heading.group(1).strip()
        start = heading.end()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(body)
        section_body = body[start:end].strip()
        if section_body:
            sections.append((section_title, section_body))

    return sections

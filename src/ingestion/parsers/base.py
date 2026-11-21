"""Base types for the ingestion pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


@dataclass
class ParsedDocument:
    title: str
    corpus_id: str
    doc_id: str
    source_filename: str
    sections: list[tuple[str, str]]  # [(section_title, section_body), ...]
    metadata: dict = field(default_factory=dict)


class DocumentParser(Protocol):
    def parse(self, file_path: Path) -> ParsedDocument: ...

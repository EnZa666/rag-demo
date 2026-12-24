"""GET /corpora: each configured corpus id and its Markdown file count."""
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from src.api import app as app_module

REPO_ROOT = Path(__file__).parent.parent


@pytest.fixture
def client(app_config):
    """TestClient without lifespan (no DB); app state is populated by hand."""
    app_module._app_state.clear()
    app_module._app_state.update(config=app_config)
    yield TestClient(app_module.app)
    app_module._app_state.clear()


def add_files(root: Path, corpus_id: str, *names: str) -> None:
    folder = root / "data" / "corpus" / corpus_id
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# Title\n", encoding="utf-8")


def listed(*counts: tuple[str, int]) -> dict:
    return {"corpora": [{"corpus_id": i, "document_count": n} for i, n in counts]}


def test_lists_configured_ids_with_document_counts(client, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "_ROOT", tmp_path)
    add_files(tmp_path, "customer_support", "a.md", "b.md", "notes.txt")
    add_files(tmp_path, "hr_portal", "a.md", "sub/nested.md")
    add_files(tmp_path, "internal_it", "a.md", "b.md", "c.md")
    add_files(tmp_path, "not_configured", "a.md")

    resp = client.get("/corpora")

    assert resp.status_code == 200
    assert resp.json() == listed(("customer_support", 2), ("hr_portal", 1), ("internal_it", 3))


def test_missing_or_empty_folder_counts_zero(client, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "_ROOT", tmp_path)
    add_files(tmp_path, "customer_support", "a.md")
    add_files(tmp_path, "hr_portal")

    resp = client.get("/corpora")

    assert resp.status_code == 200
    assert resp.json() == listed(("customer_support", 1), ("hr_portal", 0), ("internal_it", 0))


def test_ids_come_from_config(client, app_config, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "_ROOT", tmp_path)
    corpus = replace(app_config.corpus, ids=["legal", "hr_portal"])
    app_module._app_state["config"] = replace(app_config, corpus=corpus)
    add_files(tmp_path, "legal", "a.md")

    resp = client.get("/corpora")

    assert resp.json() == listed(("legal", 1), ("hr_portal", 0))


def test_shipped_config_and_corpus_files(client, app_config):
    raw = yaml.safe_load((REPO_ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
    ids = raw["corpus"]["ids"]
    corpus = replace(app_config.corpus, ids=ids)
    app_module._app_state["config"] = replace(app_config, corpus=corpus)
    counts = [
        (i, sum(name.endswith(".md") for name in os.listdir(REPO_ROOT / "data" / "corpus" / i)))
        for i in ids
    ]

    resp = client.get("/corpora")

    assert resp.status_code == 200
    assert resp.json() == listed(*counts)
    assert all(n > 0 for _, n in counts)

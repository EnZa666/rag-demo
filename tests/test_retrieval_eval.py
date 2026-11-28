"""scripts/retrieval_eval.py (PER-30): recall@K scoring with canned search results, no network."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent / "scripts" / "retrieval_eval.py"


@pytest.fixture(scope="module")
def reval():
    spec = importlib.util.spec_from_file_location("retrieval_eval_script", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _case(case_id, expected, corpus="internal_it", category="answerable"):
    return {
        "id": case_id,
        "corpus_id": corpus,
        "category": category,
        "query": f"question {case_id}",
        "expected_citation_docs": expected,
    }


def _ranked(*pairs):
    """Build a 20-passage ranking with each doc_id inserted at its rank.

    The other slots hold the same fillers in the same order in every ranking,
    so two rankings differ only in where the named documents sit.
    """
    out = [f"filler-{i}" for i in range(1, 21)]
    for rank, doc in sorted(pairs):
        out.insert(rank - 1, doc)
    return out[:20]


# ── select_cases ─────────────────────────────────────────────────────────────

def test_select_cases_skips_empty_expected_docs_and_non_answerable(reval):
    items = [
        _case("a", ["d1"]),
        _case("cs-05", []),
        _case("missing", None),
        _case("ref-01", [], category="refusal"),
        _case("esc-01", None, category="escalation"),
    ]
    scored, skipped = reval.select_cases(items)
    assert [c["id"] for c in scored] == ["a"]
    assert [c["id"] for c in skipped] == ["cs-05", "missing"]


# ── ranks and scores ─────────────────────────────────────────────────────────

def test_first_ranks_uses_best_passage_per_document(reval):
    ranked = ["x", "d2", "d1", "d2", "y"]
    assert reval.first_ranks(["d1", "d2", "d3"], ranked) == {"d1": 3, "d2": 2, "d3": None}


def test_score_at_k_any_hit_and_full_recall(reval):
    ranks = {"d1": 3, "d2": 9, "d3": None}
    at5 = reval.score_at_k(ranks, 5)
    assert at5 == {"any_hit": True, "full_recall": pytest.approx(1 / 3), "found": ["d1"]}
    at10 = reval.score_at_k(ranks, 10)
    assert at10["full_recall"] == pytest.approx(2 / 3)
    assert at10["found"] == ["d1", "d2"]
    assert reval.score_at_k({"d1": 6}, 5) == {"any_hit": False, "full_recall": 0.0, "found": []}
    # Boundary: rank == K counts as in the top K.
    assert reval.score_at_k({"d1": 8}, 8)["any_hit"] is True


def test_score_case_reports_every_k_from_one_search(reval):
    case = _case("it-04", ["d-a", "d-b", "d-c"])
    run = _ranked((6, "d-a"), (9, "d-b"))
    result = reval.score_case(case, [run, run, run])
    assert result["ranks"] == {"d-a": 6, "d-b": 9, "d-c": None}
    hits = {k: s["any_hit"] for k, s in result["scores"].items()}
    recall = {k: s["full_recall"] for k, s in result["scores"].items()}
    assert hits == {"5": False, "8": True, "10": True, "20": True}
    assert recall == pytest.approx({"5": 0.0, "8": 1 / 3, "10": 2 / 3, "20": 2 / 3})
    assert result["unstable"] is False
    assert result["unstable_ks"] == []


# ── stability ────────────────────────────────────────────────────────────────

def test_unstable_ks_flags_only_ks_where_top_documents_differ(reval):
    run1 = _ranked((1, "d1"), (7, "d2"))
    run2 = _ranked((1, "d1"), (9, "d2"))  # d2 crosses the K=8 cut-off
    assert reval.unstable_ks([run1, run2, run1], (5, 8, 10, 20)) == [8]


def test_reordering_within_top_k_is_stable(reval):
    run1 = ["d1", "d2", "d3"]
    run2 = ["d2", "d1", "d3"]
    assert reval.unstable_ks([run1, run2], (2, 3)) == []


def test_score_case_scores_run_one_and_flags_instability(reval):
    case = _case("c", ["d1"])
    result = reval.score_case(case, [_ranked((4, "d1")), _ranked((6, "d1")), _ranked((4, "d1"))])
    assert result["scores"]["5"]["any_hit"] is True
    assert result["unstable"] is True
    assert result["unstable_ks"] == [5]
    assert [r["ranks"]["d1"] for r in result["runs"]] == [4, 6, 4]


# ── summarize / evaluate ─────────────────────────────────────────────────────

def test_summarize_overall_any_hit_rate_and_mean_full_recall(reval):
    results = [
        reval.score_case(_case("a", ["d1"]), [_ranked((2, "d1"))]),
        reval.score_case(_case("b", ["d1", "d2"]), [_ranked((7, "d1"))]),
        {"id": "err", "error": "Boom"},
    ]
    overall = reval.summarize(results)
    assert overall["5"] == {"any_hit": 1, "cases": 2, "any_hit_rate": 0.5, "full_recall": 0.5}
    assert overall["8"]["any_hit"] == 2
    assert overall["8"]["full_recall"] == pytest.approx((1 + 0.5) / 2)


def test_evaluate_searches_each_case_runs_times_at_max_k_with_its_corpus(reval):
    calls = []

    def search(query, corpus_id, k):
        calls.append((query, corpus_id, k))
        return _ranked((1, "d1"))

    cases = [_case("a", ["d1"], corpus="hr_portal"), _case("b", ["d1"])]
    results = reval.evaluate(cases, search, ks=(5, 8, 10, 20), runs=3)
    assert len(calls) == 6
    assert set(calls) == {("question a", "hr_portal", 20), ("question b", "internal_it", 20)}
    assert all(r["scores"]["5"]["any_hit"] for r in results)


def test_evaluate_records_a_short_redacted_error_and_continues(reval):
    def search(query, corpus_id, k):
        if query == "question a":
            raise ConnectionError("failed to reach https://user:secret@db.example.com/x\nmore")
        return ["d1"]

    results = reval.evaluate([_case("a", ["d1"]), _case("b", ["d1"])], search, ks=(5,), runs=1)
    assert results[0]["error"] == "ConnectionError: failed to reach <url>"
    assert "secret" not in json.dumps(results)
    assert results[1]["scores"]["5"]["any_hit"] is True


# ── main ─────────────────────────────────────────────────────────────────────

def test_main_prints_table_and_saves_json(reval, tmp_path, capsys):
    dataset = tmp_path / "ds.json"
    dataset.write_text(json.dumps({
        "version": "t",
        "items": [
            _case("it-01", ["d1", "d2"]),
            _case("cs-05", [], corpus="customer_support"),
            _case("ref-01", [], category="refusal"),
        ],
    }), encoding="utf-8")
    out = tmp_path / "out" / "r.json"
    rankings = iter([_ranked((3, "d1")), _ranked((3, "d1")), _ranked((12, "d1"))])

    reval.main(
        ["--dataset", str(dataset), "--output", str(out)],
        search=lambda q, c, k: next(rankings),
    )

    text = capsys.readouterr().out
    assert "1 scored, 1 skipped" in text
    assert "K=5   any-hit 1/1 (100%)   full recall 0.50" in text
    assert "it-01: K = 5, 8, 10" in text
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["skipped"] == ["cs-05"]
    assert report["unstable"] == ["it-01"]
    assert report["search_k"] == 20
    assert report["overall"]["20"]["full_recall"] == 0.5
    assert report["results"][0]["ranks"] == {"d1": 3, "d2": None}


def test_parse_ks_rejects_bad_values(reval):
    import argparse

    assert reval.parse_ks("20,5,8,5") == (5, 8, 20)
    with pytest.raises(argparse.ArgumentTypeError):
        reval.parse_ks("0,5")
    with pytest.raises(argparse.ArgumentTypeError):
        reval.parse_ks("five")


# ── sections (PER-41) ────────────────────────────────────────────────────────

def _section_case(case_id, docs, sections, corpus="customer_support"):
    return dict(_case(case_id, docs, corpus=corpus), expected_sections=sections)


def test_passage_label_and_doc_of(reval):
    assert reval.passage_label("cs-sla-terms", "Service Credits") == "cs-sla-terms — Service Credits"
    assert reval.passage_label("cs-sla-terms", "") == "cs-sla-terms"
    assert reval.doc_of("cs-sla-terms — Service Credits") == "cs-sla-terms"
    assert reval.doc_of("cs-pricing-tiers — Enterprise — Custom pricing") == "cs-pricing-tiers"
    assert reval.doc_of("d1") == "d1"


def test_score_case_scores_sections_from_passage_labels(reval):
    case = _section_case("cs-04", ["cs-sla-terms"], [
        "cs-sla-terms — Uptime Commitment",
        "cs-sla-terms — Service Credits",
        "cs-sla-terms — Scope",
    ])
    run = [
        "cs-status-page-guide — Historical Uptime",
        "cs-sla-terms — Uptime Commitment",
        "cs-sla-terms — Exclusions",
        "cs-sla-terms — Uptime Commitment",  # a second chunk of the same section
        "cs-contact-support-hours — Response Time Expectations",
        "cs-sla-terms — Service Credits",
    ]
    result = reval.score_case(case, [run], ks=(2, 5, 8))
    # Documents still come from the doc part of each label.
    assert result["ranks"] == {"cs-sla-terms": 2}
    assert result["runs"][0]["doc_ids"][0] == "cs-status-page-guide"
    assert result["runs"][0]["passages"] == run
    assert result["section_ranks"] == {
        "cs-sla-terms — Uptime Commitment": 2,
        "cs-sla-terms — Service Credits": 6,
        "cs-sla-terms — Scope": None,
    }
    s = result["section_scores"]
    assert s["2"] == {"all_hit": False, "recall": pytest.approx(1 / 3), "missing": [
        "cs-sla-terms — Service Credits", "cs-sla-terms — Scope",
    ]}
    assert s["8"]["recall"] == pytest.approx(2 / 3)
    assert s["8"]["missing"] == ["cs-sla-terms — Scope"]
    assert s["8"]["all_hit"] is False


def test_score_case_without_expected_sections_has_no_section_scores(reval):
    result = reval.score_case(_case("a", ["d1"]), [_ranked((1, "d1"))])
    assert "section_scores" not in result
    assert "sections" not in reval.summarize([result])["5"]


def test_summarize_counts_cases_with_every_section_in_top_k(reval):
    hit = reval.score_case(_section_case("a", ["d1"], ["d1 — A", "d1 — B"]), [["d1 — A", "x", "d1 — B"]], ks=(1, 3))
    miss = reval.score_case(_section_case("b", ["d1"], ["d1 — A", "d1 — C"]), [["d1 — A", "x", "y"]], ks=(1, 3))
    plain = reval.score_case(_case("c", ["d1"]), [["d1"]], ks=(1, 3))
    overall = reval.summarize([hit, miss, plain], ks=(1, 3))
    assert overall["3"]["sections"] == {"all_hit": 1, "cases": 2, "recall": pytest.approx(0.75)}
    assert overall["1"]["sections"] == {"all_hit": 0, "cases": 2, "recall": pytest.approx(0.5)}
    assert overall["3"]["cases"] == 3  # document scores still cover every case


def test_main_prints_section_hits_and_saves_them(reval, tmp_path, capsys):
    dataset = tmp_path / "ds.json"
    dataset.write_text(json.dumps({"version": "t", "items": [
        _section_case("cs-05", ["cs-refund-policy"], [
            "cs-refund-policy — Monthly Plans", "cs-refund-policy — How to Request a Refund",
        ]),
    ]}), encoding="utf-8")
    out = tmp_path / "r.json"
    ranking = ["cs-refund-policy — Monthly Plans"] + [f"filler-{i}" for i in range(9)] + [
        "cs-refund-policy — How to Request a Refund"
    ]

    reval.main(["--dataset", str(dataset), "--output", str(out), "--runs", "1"],
               search=lambda q, c, k: ranking)

    text = capsys.readouterr().out
    assert "── Sections (all-hit" in text
    assert "cs-refund-policy — How to Request a Refund=11" in text
    assert "K=10  all sections 0/1   section recall 0.50" in text
    assert "K=20  all sections 1/1   section recall 1.00" in text
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["overall"]["20"]["sections"]["all_hit"] == 1
    assert report["results"][0]["section_scores"]["8"]["missing"] == [
        "cs-refund-policy — How to Request a Refund"
    ]
    assert report["vector_store"] is None  # an injected search names no table


def test_live_search_labels_passages_and_names_the_table(reval, app_config, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    import src.config
    import src.retrieval.embedder
    import src.retrieval.vector_store

    config = replace(app_config, vector_store=replace(
        app_config.vector_store, table_name="chunks_exp", query_name="match_chunks_exp",
    ))
    calls = []

    class FakeStore:
        def similarity_search_with_relevance_scores(self, query, k, filter):
            calls.append((query, k, filter))
            return [
                (SimpleNamespace(metadata={"doc_id": "d1", "section_title": "Scope"}), 0.9),
                (SimpleNamespace(metadata={"doc_id": "d2"}), 0.8),
            ]

    monkeypatch.setattr(src.config, "load_config", lambda: config)
    monkeypatch.setattr(src.retrieval.embedder, "build_embedder", lambda cfg: object())
    monkeypatch.setattr(src.retrieval.vector_store, "build_vector_store", lambda cfg, emb: FakeStore())

    search, model, store_info = reval.make_live_search()
    assert search("q", "internal_it", 20) == ["d1 — Scope", "d2"]
    assert calls == [("q", 20, {"corpus_id": "internal_it"})]
    assert model == config.embedder.model
    assert store_info == {"table_name": "chunks_exp", "query_name": "match_chunks_exp"}

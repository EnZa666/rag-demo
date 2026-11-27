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

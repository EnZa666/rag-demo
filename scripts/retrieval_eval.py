"""Retrieval-only eval (PER-30).

For each answerable case with expected_citation_docs, embed the query, search
its corpus the same way the retrieve node does, and report where the expected
documents rank. No model calls: only embedding requests and match_chunks
searches (read-only, anon key).

Two scores per case and K:
  any-hit      at least one expected document is in the top K passages
               (the model can answer). This is the primary number.
  full recall  the share of expected documents in the top K passages.

One search per run at the largest K gives the scores for every K. Each query
runs --runs times (default 3); a case whose top-K documents differ between
runs, at any K, is flagged unstable. Scores come from run 1.

Usage (owner-run; needs .env with the Supabase and embedding settings):
  python scripts/retrieval_eval.py
  python scripts/retrieval_eval.py --dataset data/eval/eval_dataset_v3.json
  python scripts/retrieval_eval.py --output data/eval/retrieval_eval.json
  python scripts/retrieval_eval.py --runs 1
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, Callable, Sequence

_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(_ROOT))

DEFAULT_KS: tuple[int, ...] = (5, 8, 10, 20)
DEFAULT_RUNS = 3

# A search takes (query, corpus_id, k) and returns the doc_id of each passage,
# best first.
Search = Callable[[str, str, int], list[str]]


def _load_eval_module():
    """scripts/eval.py, for its dataset loader and output helpers."""
    spec = importlib.util.spec_from_file_location("_e2e_eval", _ROOT / "scripts" / "eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


_eval = _load_eval_module()


# ── Case selection ───────────────────────────────────────────────────────────

def select_cases(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split answerable cases into (scored, skipped).

    Only answerable cases are considered. One with an empty or missing
    expected_citation_docs is skipped (there is nothing to look for).
    """
    scored: list[dict] = []
    skipped: list[dict] = []
    for item in items:
        if item.get("category") != "answerable":
            continue
        if item.get("expected_citation_docs"):
            scored.append(item)
        else:
            skipped.append(item)
    return scored, skipped


# ── Scoring (pure) ───────────────────────────────────────────────────────────

def first_ranks(expected: Sequence[str], ranked_doc_ids: Sequence[str]) -> dict[str, int | None]:
    """1-based passage rank of each expected document's best passage, or None."""
    ranks: dict[str, int | None] = {doc: None for doc in expected}
    for rank, doc_id in enumerate(ranked_doc_ids, 1):
        if doc_id in ranks and ranks[doc_id] is None:
            ranks[doc_id] = rank
    return ranks


def score_at_k(ranks: dict[str, int | None], k: int) -> dict[str, Any]:
    """Any-hit and full recall for one case at one K."""
    found = sorted(doc for doc, r in ranks.items() if r is not None and r <= k)
    return {
        "any_hit": bool(found),
        "full_recall": len(found) / len(ranks) if ranks else 0.0,
        "found": found,
    }


def top_k_docs(ranked_doc_ids: Sequence[str], k: int) -> list[str]:
    """Distinct documents among the top K passages, sorted."""
    return sorted(set(ranked_doc_ids[:k]))


def unstable_ks(runs: Sequence[Sequence[str]], ks: Sequence[int]) -> list[int]:
    """The Ks whose set of top-K documents is not the same in every run."""
    unstable = []
    for k in ks:
        sets = {tuple(top_k_docs(run, k)) for run in runs}
        if len(sets) > 1:
            unstable.append(k)
    return unstable


def score_case(
    case: dict, runs: Sequence[Sequence[str]], ks: Sequence[int] = DEFAULT_KS
) -> dict[str, Any]:
    """Score one case from its runs' ranked doc_ids. Scores use run 1."""
    expected = list(case["expected_citation_docs"])
    primary = runs[0]
    ranks = first_ranks(expected, primary)
    unstable = unstable_ks(runs, ks)
    return {
        "id": case["id"],
        "corpus_id": case["corpus_id"],
        "query": case["query"],
        "expected_docs": expected,
        "ranks": ranks,
        "scores": {str(k): score_at_k(ranks, k) for k in ks},
        "unstable": bool(unstable),
        "unstable_ks": unstable,
        "runs": [
            {"ranks": first_ranks(expected, run), "doc_ids": list(run)} for run in runs
        ],
    }


def summarize(results: Sequence[dict], ks: Sequence[int] = DEFAULT_KS) -> dict[str, Any]:
    """Overall any-hit rate and mean full recall for each K (errored cases excluded)."""
    scored = [r for r in results if "error" not in r]
    overall: dict[str, Any] = {}
    for k in ks:
        key = str(k)
        hits = sum(1 for r in scored if r["scores"][key]["any_hit"])
        recall = sum(r["scores"][key]["full_recall"] for r in scored)
        n = len(scored)
        overall[key] = {
            "any_hit": hits,
            "cases": n,
            "any_hit_rate": hits / n if n else 0.0,
            "full_recall": recall / n if n else 0.0,
        }
    return overall


def evaluate(
    cases: Sequence[dict],
    search: Search,
    ks: Sequence[int] = DEFAULT_KS,
    runs: int = DEFAULT_RUNS,
    log: Callable[[str], None] = lambda _msg: None,
) -> list[dict]:
    """Search each case `runs` times at max(ks) and score it.

    A failed search marks the case as errored with a short, redacted message.
    """
    max_k = max(ks)
    results: list[dict] = []
    for i, case in enumerate(cases, 1):
        log(f"  [{i:2d}/{len(cases)}] {case['id']}: {case['query'][:55]}")
        try:
            case_runs = [search(case["query"], case["corpus_id"], max_k) for _ in range(runs)]
        except Exception as exc:  # noqa: BLE001 - report and continue
            message = short_error(exc)
            log(f"           ERROR: {message}")
            results.append({
                "id": case["id"],
                "corpus_id": case["corpus_id"],
                "query": case["query"],
                "expected_docs": list(case["expected_citation_docs"]),
                "error": message,
            })
            continue
        results.append(score_case(case, case_runs, ks))
    return results


_URL_RE = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.IGNORECASE)


def short_error(exc: BaseException, limit: int = 120) -> str:
    """Exception type and a short message with URLs removed (they may hold credentials)."""
    message = _URL_RE.sub("<url>", str(exc)).splitlines()[0] if str(exc) else ""
    if len(message) > limit:
        message = message[:limit] + "…"
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


# ── Output ───────────────────────────────────────────────────────────────────

def _rank_text(rank: int | None) -> str:
    return str(rank) if rank is not None else "-"


def print_table(
    results: Sequence[dict],
    skipped: Sequence[dict],
    ks: Sequence[int] = DEFAULT_KS,
) -> None:
    """Per-case ranks and scores, then overall numbers, unstable and skipped cases."""
    k_cols = " ".join(f"@{k:<9}" for k in ks)
    print(f"\n{'ID':<8} {'Stable':<7} {k_cols}  Expected document ranks (run 1)")
    print("-" * 100)
    for r in results:
        if "error" in r:
            print(f"{r['id']:<8} {'ERROR':<7} {r['error']}")
            continue
        cells = []
        for k in ks:
            s = r["scores"][str(k)]
            cells.append(f"{'hit' if s['any_hit'] else 'miss':<4} {s['full_recall']:.2f}")
        stable = "no" if r["unstable"] else "yes"
        ranks = ", ".join(f"{doc}={_rank_text(rank)}" for doc, rank in r["ranks"].items())
        print(f"{r['id']:<8} {stable:<7} {' '.join(f'{c:<10}' for c in cells)}  {ranks}")

    overall = summarize(results, ks)
    print("\n── Overall (any-hit = primary; full recall = mean share of expected docs) ──")
    for k in ks:
        o = overall[str(k)]
        print(
            f"  K={k:<3} any-hit {o['any_hit']}/{o['cases']} ({o['any_hit_rate']:.0%})"
            f"   full recall {o['full_recall']:.2f}"
        )

    unstable = [r for r in results if r.get("unstable")]
    print("\n── Unstable (top-K documents differ between runs) ──")
    if unstable:
        for r in unstable:
            print(f"  {r['id']}: K = {', '.join(str(k) for k in r['unstable_ks'])}")
    else:
        print("  none")

    print("\n── Skipped (no expected_citation_docs) ──")
    print("  " + (", ".join(c["id"] for c in skipped) if skipped else "none"))

    errors = [r for r in results if "error" in r]
    if errors:
        print("\n── Errors ──")
        for r in errors:
            print(f"  {r['id']}: {r['error']}")


def build_report(
    dataset_info: dict,
    results: Sequence[dict],
    skipped: Sequence[dict],
    ks: Sequence[int],
    runs: int,
    embedder_model: str | None = None,
) -> dict[str, Any]:
    return {
        "date": date.today().isoformat(),
        "dataset": dataset_info,
        "embedder_model": embedder_model,
        "ks": list(ks),
        "runs": runs,
        "search_k": max(ks),
        "overall": summarize(results, ks),
        "unstable": [r["id"] for r in results if r.get("unstable")],
        "skipped": [c["id"] for c in skipped],
        "errors": [r["id"] for r in results if "error" in r],
        "results": list(results),
    }


# ── Live search ──────────────────────────────────────────────────────────────

def make_live_search() -> tuple[Search, str]:
    """Search the live vector store like the retrieve node: anon key, corpus filter."""
    from src.config import load_config
    from src.retrieval.embedder import build_embedder
    from src.retrieval.vector_store import build_vector_store

    config = load_config()
    embedder = build_embedder(config)
    store = build_vector_store(config, embedder)  # write=False: anon key, read-only

    def search(query: str, corpus_id: str, k: int) -> list[str]:
        hits = store.similarity_search_with_relevance_scores(
            query, k=k, filter={"corpus_id": corpus_id}
        )
        return [doc.metadata.get("doc_id", "") for doc, _score in hits]

    return search, config.embedder.model


def parse_ks(value: str) -> tuple[int, ...]:
    try:
        ks = tuple(sorted({int(v) for v in value.split(",") if v.strip()}))
    except ValueError:
        raise argparse.ArgumentTypeError(f"--ks must be comma-separated integers: {value!r}")
    if not ks or ks[0] < 1:
        raise argparse.ArgumentTypeError("--ks needs at least one K >= 1")
    return ks


def main(argv: Sequence[str] | None = None, search: Search | None = None) -> None:
    _eval.make_output_safe()
    parser = argparse.ArgumentParser(description="Retrieval-only eval: recall@K per case.")
    parser.add_argument("--dataset", default=None, help="Eval dataset JSON (default: v3).")
    parser.add_argument("--output", default=None, help="Save the results as JSON.")
    parser.add_argument("--ks", type=parse_ks, default=DEFAULT_KS, help="Default: 5,8,10,20.")
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS, help="Searches per query (default 3).")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be at least 1")

    try:
        loaded = _eval.load_dataset(_eval.resolve_dataset_path(args.dataset))
    except _eval.DatasetError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
    info = loaded.describe()
    cases, skipped = select_cases(loaded.items)
    print(
        f"Dataset: {info['path']} (version {info['version'] or 'unknown'}): "
        f"{len(cases)} scored, {len(skipped)} skipped. "
        f"K = {', '.join(map(str, args.ks))}; {args.runs} run(s) per query.\n"
    )

    model = None
    if search is None:
        try:
            search, model = make_live_search()
        except Exception as exc:  # noqa: BLE001 - never print a full traceback
            print(f"Could not set up the vector store: {short_error(exc)}", file=sys.stderr)
            sys.exit(2)

    results = evaluate(cases, search, args.ks, args.runs, log=print)
    print_table(results, skipped, args.ks)

    if args.output:
        report = build_report(info, results, skipped, args.ks, args.runs, model)
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"\nResults saved to {out_path}")


if __name__ == "__main__":
    main()

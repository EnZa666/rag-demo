"""Evaluation script.

Usage:
  python scripts/eval.py
  python scripts/eval.py --base-url http://localhost:8000
  python scripts/eval.py --trace --stub-escalation
  python scripts/eval.py --output eval_results.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).parent.parent))

_ROOT = Path(__file__).parent.parent
_DATASET_PATH = _ROOT / "data" / "eval" / "eval_dataset.json"


def load_dataset() -> list[dict]:
    if not _DATASET_PATH.exists():
        print(f"Eval dataset not found: {_DATASET_PATH}", file=sys.stderr)
        sys.exit(1)
    with open(_DATASET_PATH) as f:
        return json.load(f)


def send_question(
    client: httpx.Client,
    base_url: str,
    record: dict,
    stub_escalation: bool,
) -> dict:
    payload = {
        "query": record["question"],
        "corpus_id": record["corpus_id"],
        "session_id": f"eval-{record['id']}",
    }
    resp = client.post(f"{base_url}/chat", json=payload, timeout=60.0)
    resp.raise_for_status()
    return resp.json()


def score_record(record: dict, response: dict) -> dict[str, Any]:
    expected_path = record.get("expected_path", "generate")
    should_refuse = record.get("should_refuse", False)
    should_escalate = record.get("should_escalate", False)

    actual_refused = response.get("refusal", False)
    actual_escalated = response.get("escalated", False)
    answer = response.get("answer", "")
    citations = response.get("citations", [])

    result: dict[str, Any] = {
        "id": record["id"],
        "question": record["question"],
        "corpus_id": record["corpus_id"],
        "expected_path": expected_path,
        "answer": answer,
        "citations": citations,
        "refused": actual_refused,
        "escalated": actual_escalated,
    }

    if should_refuse:
        result["pass"] = actual_refused
        result["score_type"] = "refusal"
    elif should_escalate:
        result["pass"] = actual_escalated
        result["score_type"] = "escalation"
    else:
        # Answerable — check citations
        expected_docs = record.get("expected_citation_docs", [])
        if expected_docs:
            cited_doc_ids = {c.split(" — ")[0].strip() for c in citations}
            citation_hit = any(d in cited_doc_ids for d in expected_docs)
        else:
            citation_hit = True
        result["pass"] = not actual_refused and bool(answer) and citation_hit
        result["score_type"] = "answerable"

    return result


def print_table(results: list[dict[str, Any]]) -> None:
    header = f"{'ID':<12} {'Type':<12} {'Pass':<6} {'Citations'}"
    print("\n" + header)
    print("-" * 60)
    for r in results:
        icon = "✓" if r["pass"] else "✗"
        cites = "; ".join(r["citations"][:2]) or "—"
        print(f"{r['id']:<12} {r['score_type']:<12} {icon:<6} {cites}")

    # Sub-scores
    types = ["answerable", "refusal", "escalation"]
    print("\n── Sub-scores ──────────────────────────────")
    for t in types:
        subset = [r for r in results if r["score_type"] == t]
        if not subset:
            continue
        passed = sum(1 for r in subset if r["pass"])
        pct = 100 * passed // len(subset)
        print(f"  {t:<14} {passed}/{len(subset)} ({pct}%)")

    total = len(results)
    total_pass = sum(1 for r in results if r["pass"])
    print(f"\n  Total          {total_pass}/{total} ({100 * total_pass // total}%)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the RAG demo agent.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--trace", action="store_true", help="Enable LangSmith tracing.")
    parser.add_argument(
        "--stub-escalation",
        action="store_true",
        help="Use stub escalation handler (no live Slack messages).",
    )
    parser.add_argument("--output", default=None, help="Save results to JSON file.")
    args = parser.parse_args()

    if args.trace:
        os.environ["LANGSMITH_TRACING"] = "true"
    if args.stub_escalation:
        # Signal to the server via a custom header (server ignores unknown headers)
        print("Note: --stub-escalation prevents live Slack messages (server must be started with stub backend).")

    dataset = load_dataset()
    print(f"Loaded {len(dataset)} eval records from {_DATASET_PATH}")

    results: list[dict[str, Any]] = []
    with httpx.Client() as client:
        for i, record in enumerate(dataset, 1):
            print(f"  [{i}/{len(dataset)}] {record['id']}: {record['question'][:60]}...")
            try:
                response = send_question(client, args.base_url, record, args.stub_escalation)
                scored = score_record(record, response)
                results.append(scored)
            except Exception as exc:
                print(f"    ERROR: {exc}", file=sys.stderr)
                results.append({
                    "id": record["id"],
                    "question": record["question"],
                    "corpus_id": record["corpus_id"],
                    "expected_path": record.get("expected_path", "?"),
                    "pass": False,
                    "score_type": "error",
                    "error": str(exc),
                    "answer": "",
                    "citations": [],
                    "refused": False,
                    "escalated": False,
                })
            time.sleep(0.5)  # gentle rate limit

    print_table(results)

    if args.output:
        out_path = Path(args.output)
        with open(out_path, "w") as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to {out_path}")


if __name__ == "__main__":
    main()

"""Evaluation script.

Usage:
  python scripts/eval.py                      # key from env CHAT_API_KEY
  python scripts/eval.py --api-key <key>
  python scripts/eval.py --base-url http://localhost:8000
  python scripts/eval.py --trace
  python scripts/eval.py --output eval_results.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx

# Phrases that indicate the LLM refused at generation layer rather than
# the retrieval pipeline refusing (refusal_triggered=True).
# Covers both straight (') and curly (’) apostrophes.
_GENERATION_REFUSAL_RE = re.compile(
    r"^I (can['’]t|cannot|['’]m unable|am unable|don['’]t have access|won['’]t|will not)\b",
    re.IGNORECASE,
)

sys.path.insert(0, str(Path(__file__).parent.parent))

_ROOT = Path(__file__).parent.parent
_DATASET_PATH = _ROOT / "data" / "eval" / "eval_dataset_v2.json"


def load_dataset() -> list[dict]:
    if not _DATASET_PATH.exists():
        print(f"Eval dataset not found: {_DATASET_PATH}", file=sys.stderr)
        sys.exit(1)
    with open(_DATASET_PATH) as f:
        raw = json.load(f)
    # Dataset may be a plain list or wrapped in {"items": [...]}
    return raw["items"] if isinstance(raw, dict) else raw


def auth_headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}


def send_question(client: httpx.Client, base_url: str, record: dict) -> dict:
    payload = {
        "query": record["query"],
        "corpus_id": record["corpus_id"],
        "session_id": f"eval-{record['id']}",
    }
    resp = client.post(f"{base_url}/chat", json=payload, timeout=60.0)
    resp.raise_for_status()
    return resp.json()


def score_record(record: dict, response: dict) -> dict[str, Any]:
    should_refuse = record.get("expect_refusal", False)
    should_escalate = record.get("expect_escalation", False)
    expect_citations = record.get("expect_citations", False)

    actual_refused = response.get("refusal", False)
    actual_escalated = response.get("escalated", False)
    answer = response.get("answer", "")
    citations = response.get("citations", [])

    result: dict[str, Any] = {
        "id": record["id"],
        "question": record["query"],
        "corpus_id": record["corpus_id"],
        "category": record.get("category", "?"),
        "answer": answer,
        "citations": citations,
        "refused": actual_refused,
        "escalated": actual_escalated,
    }

    # Generation-layer refusal: LLM explicitly declined even though retrieval
    # found chunks (refusal_triggered stays False in that path).
    generation_refused = bool(_GENERATION_REFUSAL_RE.match(answer.strip()))

    if should_escalate:
        result["pass"] = actual_escalated
        result["score_type"] = "escalation"
    elif should_refuse:
        result["pass"] = actual_refused or generation_refused
        result["score_type"] = "refusal"
    else:
        # Answerable — must not refuse, must have answer, citations if expected
        citation_ok = (not expect_citations) or bool(citations)
        result["pass"] = not actual_refused and bool(answer) and citation_ok
        result["score_type"] = "answerable"

    return result


def print_table(results: list[dict[str, Any]]) -> None:
    header = f"{'ID':<12} {'Type':<12} {'Pass':<6} {'Citations / Answer snippet'}"
    print("\n" + header)
    print("-" * 72)
    for r in results:
        icon = "✓" if r["pass"] else "✗"
        cites = "; ".join(r["citations"][:2]) if r["citations"] else (r["answer"][:40] + "…" if r["answer"] else "—")
        print(f"{r['id']:<12} {r['score_type']:<12} {icon:<6} {cites}")

    types = ["answerable", "refusal", "escalation"]
    print("\n── Sub-scores ──────────────────────────────")
    for t in types:
        subset = [r for r in results if r["score_type"] == t]
        if not subset:
            continue
        passed = sum(1 for r in subset if r["pass"])
        pct = 100 * passed // len(subset)
        bar = "█" * passed + "░" * (len(subset) - passed)
        print(f"  {t:<14} {passed}/{len(subset)} ({pct:3d}%)  {bar}")

    total = len(results)
    total_pass = sum(1 for r in results if r["pass"])
    print(f"\n  Total          {total_pass}/{total} ({100 * total_pass // total}%)")

    # List failures
    failures = [r for r in results if not r["pass"]]
    if failures:
        print("\n── Failures ────────────────────────────────")
        for r in failures:
            print(f"  {r['id']}: {r['question'][:60]}")
            if r["answer"]:
                print(f"    → {r['answer'][:80]}…")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the RAG demo agent.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--trace", action="store_true", help="Enable LangSmith tracing.")
    parser.add_argument("--output", default=None, help="Save results to JSON file.")
    parser.add_argument(
        "--api-key",
        default=os.getenv("CHAT_API_KEY", ""),
        help="API key for POST /chat (default: env CHAT_API_KEY).",
    )
    args = parser.parse_args()

    if not args.api_key:
        print(
            "No API key. Pass --api-key <key> or set CHAT_API_KEY; "
            "POST /chat returns 401 without it.",
            file=sys.stderr,
        )
        sys.exit(2)

    if args.trace:
        os.environ["LANGSMITH_TRACING"] = "true"

    dataset = load_dataset()
    print(f"Loaded {len(dataset)} eval records from {_DATASET_PATH}")
    print(f"Sending to {args.base_url}/chat …\n")

    results: list[dict[str, Any]] = []
    with httpx.Client(headers=auth_headers(args.api_key)) as client:
        for i, record in enumerate(dataset, 1):
            print(f"  [{i:2d}/{len(dataset)}] {record['id']}: {record['query'][:55]}…")
            try:
                response = send_question(client, args.base_url, record)
                scored = score_record(record, response)
                results.append(scored)
                icon = "✓" if scored["pass"] else "✗"
                print(f"           {icon} {scored['score_type']}")
            except Exception as exc:
                print(f"    ERROR: {exc}", file=sys.stderr)
                results.append({
                    "id": record["id"],
                    "question": record["query"],
                    "corpus_id": record["corpus_id"],
                    "category": record.get("category", "?"),
                    "pass": False,
                    "score_type": "error",
                    "error": str(exc),
                    "answer": "",
                    "citations": [],
                    "refused": False,
                    "escalated": False,
                })
            time.sleep(0.5)

    print_table(results)

    if args.output:
        out_path = Path(args.output)
        with open(out_path, "w") as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to {out_path}")


if __name__ == "__main__":
    main()

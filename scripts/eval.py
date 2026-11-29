"""Evaluation script.

Usage:
  python scripts/eval.py                      # key from env CHAT_API_KEY
  python scripts/eval.py --dataset data/eval/eval_dataset_v2.json
  python scripts/eval.py --api-key <key>
  python scripts/eval.py --base-url http://localhost:8000
  python scripts/eval.py --trace
  python scripts/eval.py --output eval_results.json
  python scripts/eval.py --rate 10           # max requests/minute (default: config)
  python scripts/eval.py --repeat 5          # run each case 5 times, report pass rates
  python scripts/eval.py --rescore results.json  # re-score saved replies, no requests
  python scripts/eval.py --no-judge          # skip the Claude correctness judge
  python scripts/eval.py --resume results.json  # finish a run that stopped early

With --output, the results file is saved after every attempt, so a crash loses
at most the attempt in flight; "complete" says whether every attempt finished.
"target" records the build under test, read from the service's GET /health
before the first request: its commit and retrieval.top_k (PER-44).

By default a Claude judge grades each answerable reply against the case's
gold_answer (settings: eval.judge in config/config.yaml); the run stops before
any request if an answerable case has none. That needs
ANTHROPIC_API_KEY and the optional "eval" extra:
  uv run --extra eval --env-file .env python scripts/eval.py
"""
from __future__ import annotations

import argparse
import contextlib
import json
import math
import os
import re
import sys
import tempfile
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, NamedTuple

import httpx
import yaml

# Phrases that indicate the LLM refused at generation layer rather than
# the retrieval pipeline refusing (refusal_triggered=True).
# Covers both straight (') and curly (’) apostrophes.
# The "don't have" forms are a closed list on purpose: a bare "I don't have"
# prefix would also match answers such as "I don't have to restart…".
_GENERATION_REFUSAL_RE = re.compile(
    r"^I(?:['’]m unable| (?:can['’]t|cannot|am unable|won['’]t|will not"
    r"|(?:don['’]t|do not) have (?:access"
    r"|(?:that|this|the|those|any) (?:information|details|data))))\b",
    re.IGNORECASE,
)

sys.path.insert(0, str(Path(__file__).parent.parent))

_ROOT = Path(__file__).parent.parent
# The dataset the published README score is measured on.
DEFAULT_DATASET_PATH = _ROOT / "data" / "eval" / "eval_dataset_v3.json"
_CONFIG_PATH = _ROOT / "config" / "config.yaml"

# Fallback when config/config.yaml has no rate_limit.requests_per_minute.
DEFAULT_REQUESTS_PER_MINUTE = 20
# Pace slightly below the server limit so request start jitter never trips it.
_PACING_SAFETY = 1.05
DEFAULT_MAX_RETRIES = 5
_MAX_BACKOFF_SECONDS = 60.0


def make_output_safe(*streams: Any) -> None:
    """Make text streams replace characters their encoding cannot represent.

    A piped Windows console defaults to cp1252, which has no glyph for the
    check marks and box-drawing characters printed below; without this,
    print() raises UnicodeEncodeError and the run crashes.
    """
    for stream in streams or (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors="replace")
        except (ValueError, OSError):
            pass


def configured_requests_per_minute(config_path: Path = _CONFIG_PATH) -> int:
    """Read rate_limit.requests_per_minute from config.yaml, or fall back to 20.

    Reads the YAML directly: src.config.load_config also requires server secrets
    that the eval client does not need.
    """
    try:
        with open(config_path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        value = int(raw["rate_limit"]["requests_per_minute"])
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
        return DEFAULT_REQUESTS_PER_MINUTE
    return value if value > 0 else DEFAULT_REQUESTS_PER_MINUTE


def pacing_interval(requests_per_minute: float) -> float:
    """Minimum seconds between request starts to stay under the rate limit."""
    if requests_per_minute <= 0:
        return 0.0
    return 60.0 / requests_per_minute * _PACING_SAFETY


class Pacer:
    """Spaces calls so consecutive starts are at least `interval` seconds apart."""

    def __init__(
        self,
        interval: float,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.interval = interval
        # Resolve time.* lazily so tests can monkeypatch the module's time.
        self._clock = clock or (lambda: time.monotonic())
        self._sleep = sleep or (lambda s: time.sleep(s))
        self._last: float | None = None

    def wait(self) -> None:
        if self._last is not None:
            remaining = self.interval - (self._clock() - self._last)
            if remaining > 0:
                self._sleep(remaining)
        self._last = self._clock()


def retry_after_seconds(response: httpx.Response, attempt: int) -> float:
    """Seconds to wait before retrying a 429.

    Honors Retry-After (delta-seconds or HTTP-date), capped at 60s. A
    non-finite (nan, inf) or negative delta-seconds value is ignored. Without
    a usable header, exponential backoff 2, 4, 8, ... capped at 60s.
    """
    header = response.headers.get("Retry-After")
    if header:
        header = header.strip()
        try:
            seconds = float(header)
        except ValueError:
            seconds = None
        if seconds is not None:
            if math.isfinite(seconds) and seconds >= 0:
                return min(seconds, _MAX_BACKOFF_SECONDS)
            return _default_backoff(attempt)
        try:
            when = parsedate_to_datetime(header)
            delta = when.timestamp() - time.time()
            return min(max(delta, 0.0), _MAX_BACKOFF_SECONDS)
        except (TypeError, ValueError, IndexError, OverflowError):
            pass
    return _default_backoff(attempt)


def _default_backoff(attempt: int) -> float:
    return min(2.0 ** (attempt + 1), _MAX_BACKOFF_SECONDS)


def non_negative_int(value: str) -> int:
    """argparse type: an integer >= 0."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from None
    if number < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {number}")
    return number


def positive_int(value: str) -> int:
    """argparse type: an integer >= 1."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {number}")
    return number


class DatasetError(Exception):
    """The eval dataset file is missing or isn't a valid dataset."""


class Dataset(NamedTuple):
    path: Path
    version: str | None
    items: list[dict]

    def describe(self) -> dict[str, Any]:
        """What ran, as recorded in the results file."""
        return {
            "path": display_path(self.path),
            "version": self.version,
            "cases": len(self.items),
        }


def display_path(path: Path) -> str:
    """The path relative to the repo root when it is inside it, else absolute."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(_ROOT.resolve()).as_posix()
    except ValueError:
        return str(resolved)


def resolve_dataset_path(value: str | None) -> Path:
    """--dataset value -> path. Relative paths resolve from the current directory."""
    if value is None:
        return DEFAULT_DATASET_PATH
    return Path(value).expanduser().resolve()


_REQUIRED_FIELDS = ("id", "query", "corpus_id")


def load_dataset(path: Path = DEFAULT_DATASET_PATH) -> Dataset:
    """Read and validate an eval dataset: a list of cases, or {"items": [...]}.

    Raises DatasetError if the file is missing, isn't JSON, or has no cases,
    or a case lacks a string id, query or corpus_id.
    """
    if not path.is_file():
        raise DatasetError(f"Eval dataset not found: {path}")
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetError(f"Eval dataset {path} is not valid JSON: {exc}") from None

    version = None
    if isinstance(raw, dict):
        items = raw.get("items")
        if raw.get("version") is not None:
            version = str(raw["version"])
    else:
        items = raw
    if not isinstance(items, list) or not items:
        raise DatasetError(
            f"Eval dataset {path} has no cases: expected a non-empty JSON list, "
            'or an object with a non-empty "items" list.'
        )
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise DatasetError(f"Eval dataset {path}: case {n} is not a JSON object.")
        missing = [k for k in _REQUIRED_FIELDS if not isinstance(item.get(k), str) or not item[k]]
        if missing:
            raise DatasetError(
                f"Eval dataset {path}: case {n} ({item.get('id', 'no id')}) "
                f"is missing {', '.join(missing)}."
            )
    return Dataset(path=path, version=version, items=items)


def cases_missing_gold_answer(items: list[dict]) -> list[str]:
    """Ids of answerable cases (not refusal or escalation) with no usable gold_answer.

    A judged run grades every answerable case against its gold answer, so main()
    stops before any request when this is not empty. It is not part of
    load_dataset: datasets without gold answers (v1) still run with --no-judge.
    """
    missing = []
    for item in items:
        if item.get("expect_refusal") or item.get("expect_escalation"):
            continue
        gold = item.get("gold_answer")
        if not isinstance(gold, str) or not gold.strip():
            missing.append(item["id"])
    return missing


def auth_headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}


def send_question(
    client: httpx.Client,
    base_url: str,
    record: dict,
    max_retries: int = DEFAULT_MAX_RETRIES,
    sleep: Callable[[float], None] | None = None,
) -> dict:
    """POST one eval record; on HTTP 429, wait and retry up to max_retries times.

    A negative max_retries is treated as 0 (a single attempt, no retries).
    """
    max_retries = max(max_retries, 0)
    payload = {
        "query": record["query"],
        "corpus_id": record["corpus_id"],
        "session_id": f"eval-{record['id']}",
    }
    for attempt in range(max_retries + 1):
        resp = client.post(f"{base_url}/chat", json=payload, timeout=60.0)
        if resp.status_code != 429 or attempt == max_retries:
            break
        delay = retry_after_seconds(resp, attempt)
        print(
            f"           rate limited (429); retrying in {delay:.1f}s "
            f"({attempt + 1}/{max_retries})",
            file=sys.stderr,
        )
        (sleep or time.sleep)(delay)
    resp.raise_for_status()
    return resp.json()


def contains_expected_content(answer: str, expected: list[str] | None) -> bool:
    """True when the answer contains at least one expected term (case-insensitive).

    At least one, not all: correct answers in the --repeat 5 run often give
    only part of the listed facts (hr-05 once answered with "remote-first"
    alone), while answers that say the information isn't available contain
    none of them (it-04). A case with no expected terms always passes.
    """
    if not expected:
        return True
    text = answer.casefold()
    return any(term.casefold() in text for term in expected)


# ── Correctness judge ─────────────────────────────────────────────────────
# A Claude judge grades answerable replies against the case's gold_answer.
# `anthropic` is an optional extra ("eval") and is imported only when a judged
# run starts, so the server and --no-judge runs never need it.

JUDGE_VERDICTS = ("correct", "partial", "incorrect")
DEFAULT_JUDGE_CONFIG: dict[str, Any] = {
    "model": "claude-opus-5-5",
    "effort": "low",
    "max_tokens": 16000,
}
JUDGE_API_KEY_ENV = "ANTHROPIC_API_KEY"

JUDGE_SYSTEM_PROMPT = """\
You grade a support agent's answer against a gold answer written by the \
person who built the eval. You get the user's question, the gold answer and \
the agent's answer. Grade only whether the answer is correct; don't judge \
citations or style.

Verdicts:
- correct: the answer states every key fact of the gold answer that bears on \
the question, and contradicts none. Different wording, order or extra detail \
that doesn't contradict the gold answer is fine.
- partial: nothing in the answer contradicts the gold answer, but at least one \
key fact is missing.
- incorrect: the answer contradicts the gold answer, answers a different \
question, or misses the main point.

Write your reasoning first, briefly, then the verdict."""

# reasoning comes first so the model reasons before it commits to a verdict.
JUDGE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "reasoning": {"type": "string"},
        "verdict": {"type": "string", "enum": list(JUDGE_VERDICTS)},
    },
    "required": ["reasoning", "verdict"],
    "additionalProperties": False,
}

# A judge is any callable (question, gold_answer, answer) -> {"verdict", "reasoning"}
# that raises on failure. It may add "usage": {"input_tokens", "output_tokens"}
# for its API call, and an exception it raises may carry the same as .usage;
# JudgeMeter sums both. Tests inject a fake one.
Judge = Callable[[str, str, str], dict[str, Any]]


class JudgeError(Exception):
    """The judge returned no usable verdict (refusal, max_tokens, bad JSON)."""

    def __init__(self, message: str, usage: dict[str, int] | None = None) -> None:
        super().__init__(message)
        self.usage = usage


def configured_judge(config_path: Path = _CONFIG_PATH) -> dict[str, Any]:
    """eval.judge from config.yaml, with defaults for missing or invalid values."""
    try:
        with open(config_path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        section = raw.get("eval", {}).get("judge", {}) or {}
    except (OSError, AttributeError, yaml.YAMLError):
        section = {}
    if not isinstance(section, dict):
        section = {}
    config = dict(DEFAULT_JUDGE_CONFIG)
    if isinstance(section.get("model"), str) and section["model"]:
        config["model"] = section["model"]
    if isinstance(section.get("effort"), str) and section["effort"]:
        config["effort"] = section["effort"]
    max_tokens = section.get("max_tokens")
    if isinstance(max_tokens, int) and not isinstance(max_tokens, bool) and max_tokens > 0:
        config["max_tokens"] = max_tokens
    return config


def build_judge_request(
    config: dict[str, Any], question: str, gold_answer: str, answer: str
) -> dict[str, Any]:
    """Keyword arguments for client.messages.create for one judged answer.

    Sends the question, gold answer and answer only (never the expected terms).
    No temperature and no thinking setting: effort is the only depth control.
    """
    user = (
        f"<question>\n{question}\n</question>\n\n"
        f"<gold_answer>\n{gold_answer}\n</gold_answer>\n\n"
        f"<answer>\n{answer}\n</answer>"
    )
    return {
        "model": config["model"],
        "max_tokens": config["max_tokens"],
        "system": JUDGE_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": user}],
        "output_config": {
            "effort": config["effort"],
            "format": {"type": "json_schema", "schema": JUDGE_OUTPUT_SCHEMA},
        },
    }


def parse_judge_response(response: Any) -> dict[str, str]:
    """{"verdict", "reasoning"} from a Messages API response, or JudgeError.

    stop_reason is checked before the content is read: a refusal or a reply cut
    off at max_tokens has no complete verdict.
    """
    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None) if details is not None else None
        suffix = f" (category: {category})" if category else ""
        raise JudgeError(f"judge refused to grade{suffix}")
    if stop_reason == "max_tokens":
        raise JudgeError("judge reply hit max_tokens before a complete verdict")
    blocks = getattr(response, "content", None) or []
    text = next((b.text for b in blocks if getattr(b, "type", None) == "text"), None)
    if text is None:
        raise JudgeError(f"judge reply has no text block (stop_reason: {stop_reason})")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise JudgeError(f"judge reply is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise JudgeError("judge reply is not a JSON object")
    verdict, reasoning = data.get("verdict"), data.get("reasoning")
    if verdict not in JUDGE_VERDICTS:
        raise JudgeError(f"judge returned an unknown verdict: {verdict!r}")
    if not isinstance(reasoning, str):
        raise JudgeError("judge reply has no reasoning string")
    return {"verdict": verdict, "reasoning": reasoning}


def anthropic_client() -> Any:
    """The SDK client, keyed only from ANTHROPIC_API_KEY. Imports anthropic lazily."""
    import anthropic  # optional "eval" extra

    return anthropic.Anthropic(api_key=os.environ[JUDGE_API_KEY_ENV])


def response_usage(response: Any) -> dict[str, int]:
    """input_tokens and output_tokens from a Messages API response's usage (0 if absent)."""
    usage = getattr(response, "usage", None)
    return {key: int(getattr(usage, key, 0) or 0) for key in ("input_tokens", "output_tokens")}


def make_claude_judge(config: dict[str, Any], client: Any = None) -> Judge:
    """A Judge that calls Claude through the official SDK and reports token usage.

    A reply without a usable verdict is still billed, so its usage rides on the
    JudgeError.
    """
    client = client if client is not None else anthropic_client()

    def judge(question: str, gold_answer: str, answer: str) -> dict[str, Any]:
        request = build_judge_request(config, question, gold_answer, answer)
        response = client.messages.create(**request)
        usage = response_usage(response)
        try:
            graded = parse_judge_response(response)
        except JudgeError as exc:
            exc.usage = usage
            raise
        return {**graded, "usage": usage}

    return judge


class JudgeMeter:
    """Wraps a Judge and counts its calls, errors and tokens for the results file."""

    def __init__(self, judge: Judge, config: dict[str, Any]) -> None:
        self._judge = judge
        self.model = config["model"]
        self.effort = config["effort"]
        self.calls = 0
        self.errors = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def __call__(self, question: str, gold_answer: str, answer: str) -> dict[str, Any]:
        self.calls += 1
        try:
            graded = self._judge(question, gold_answer, answer)
        except Exception as exc:
            self.errors += 1
            self._add(getattr(exc, "usage", None))
            raise
        self._add(graded.get("usage"))
        return graded

    def add_saved(self, saved: Any) -> None:
        """Add a resumed run's saved judge totals (calls, errors, tokens) to this meter."""
        if not isinstance(saved, dict):
            return
        for key in ("calls", "errors", "input_tokens", "output_tokens"):
            value = saved.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                setattr(self, key, getattr(self, key) + value)

    def _add(self, usage: Any) -> None:
        if isinstance(usage, dict):
            self.input_tokens += int(usage.get("input_tokens") or 0)
            self.output_tokens += int(usage.get("output_tokens") or 0)

    def report(self) -> dict[str, Any]:
        """The top-level "judge" object of the results file."""
        return {
            "model": self.model,
            "effort": self.effort,
            "calls": self.calls,
            "errors": self.errors,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }


def score_record(record: dict, response: dict, judge: Judge | None = None) -> dict[str, Any]:
    """Score one reply. With a judge, answerable replies must also be graded correct.

    Only answerable replies that pass the refusal, answer, citation and
    expected-term checks reach the judge. A case without a gold_answer is not
    judged; the attempt records judge: {"skipped": "no gold_answer"} and keeps
    the result of those checks. A judged run never gets here without one (main()
    requires a gold_answer for every answerable case); --rescore still can. A
    judge failure fails that attempt alone with score_type "judge_error".
    """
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
        # Answerable — must not refuse, must have answer, citations if expected,
        # and must contain at least one of the expected terms.
        citation_ok = (not expect_citations) or bool(citations)
        content_ok = contains_expected_content(answer, record.get("expected_answer_contains"))
        checks_ok = not actual_refused and bool(answer) and citation_ok and content_ok
        result["pass"] = checks_ok
        result["score_type"] = "answerable"
        if checks_ok and judge is not None:
            _apply_judge(result, record, answer, judge)

    return result


def _apply_judge(result: dict[str, Any], record: dict, answer: str, judge: Judge) -> None:
    gold_answer = record.get("gold_answer")
    if not isinstance(gold_answer, str) or not gold_answer.strip():
        # Nothing to grade against: keep the checks' result, say it wasn't judged.
        result["judge"] = {"skipped": "no gold_answer"}
        return
    try:
        graded = judge(record["query"], gold_answer, answer)
    except Exception as exc:  # any judge failure fails this attempt only
        result["pass"] = False
        result["score_type"] = "judge_error"
        result["judge"] = {"error": str(exc) or type(exc).__name__}
        return
    result["judge"] = {"verdict": graded["verdict"], "reasoning": graded["reasoning"]}
    result["pass"] = graded["verdict"] == "correct"


def error_result(record: dict, exc: Exception) -> dict[str, Any]:
    """The result recorded for a case whose request failed."""
    return {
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
    }


def _rate(passes: int, runs: int) -> dict[str, Any]:
    return {"passes": passes, "runs": runs, "pass_rate": passes / runs if runs else 0.0}


def summarize(records: list[dict], attempts: list[dict[str, Any]], repeat: int) -> dict[str, Any]:
    """Pass rates over `repeat` runs: per case, per dataset category and overall.

    `attempts` holds every scored attempt (error attempts count as failures).
    A case is inconsistent when it passed in some runs and failed in others.
    """
    by_id: dict[str, list[bool]] = {r["id"]: [] for r in records}
    for a in attempts:
        by_id.setdefault(a["id"], []).append(bool(a["pass"]))

    cases: list[dict[str, Any]] = []
    categories: dict[str, list[int]] = {}
    for record in records:
        outcomes = by_id[record["id"]]
        passes = sum(outcomes)
        category = record.get("category", "?")
        cases.append({
            "id": record["id"],
            "category": category,
            **_rate(passes, len(outcomes)),
        })
        totals = categories.setdefault(category, [0, 0])
        totals[0] += passes
        totals[1] += len(outcomes)

    total_passes = sum(c["passes"] for c in cases)
    total_runs = sum(c["runs"] for c in cases)
    return {
        "repeat": repeat,
        "overall": _rate(total_passes, total_runs),
        "by_category": {k: _rate(p, n) for k, (p, n) in categories.items()},
        "cases": cases,
        "inconsistent": [c["id"] for c in cases if 0 < c["passes"] < c["runs"]],
        "verdicts_by_category": verdict_counts(records, attempts),
    }


VERDICT_COUNT_KEYS = (*JUDGE_VERDICTS, "judge_error")


def verdict_counts(records: list[dict], attempts: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Judge outcomes per dataset category: correct, partial, incorrect, judge_error.

    Only categories with at least one judged attempt appear, in dataset order,
    so an unjudged run gives {}. Attempts skipped for lack of a gold answer
    aren't counted.
    """
    category_of = {r["id"]: r.get("category", "?") for r in records}
    counts: dict[str, dict[str, int]] = {
        c: dict.fromkeys(VERDICT_COUNT_KEYS, 0) for c in category_of.values()
    }
    for a in attempts:
        judged = a.get("judge")
        if not isinstance(judged, dict):
            continue
        if judged.get("verdict") in JUDGE_VERDICTS:
            key = judged["verdict"]
        elif "error" in judged:
            key = "judge_error"
        else:
            continue
        category = category_of.get(a.get("id"), a.get("category", "?"))
        counts.setdefault(category, dict.fromkeys(VERDICT_COUNT_KEYS, 0))[key] += 1
    return {c: n for c, n in counts.items() if any(n.values())}


def unjudged_attempts(results: list[dict[str, Any]]) -> int:
    """Answerable attempts that passed the checks but carry no judge outcome.

    In a judged run every such attempt has a verdict, a judge error or a
    "skipped" note, so a count above 0 means the run was not judged.
    """
    return sum(
        1 for r in results
        if r.get("score_type") == "answerable" and r.get("pass") and "judge" not in r
    )


def _pct(passes: int, runs: int) -> int:
    return 100 * passes // runs if runs else 0


def print_repeat_summary(summary: dict[str, Any], records: list[dict]) -> None:
    """Console report for --repeat N > 1."""
    repeat = summary["repeat"]
    questions = {r["id"]: r["query"] for r in records}
    print(f"\n── Pass rate per case ({repeat} runs) ─────────────")
    print(f"{'ID':<12} {'Category':<12} {'Passes':<8} {'Rate'}")
    print("-" * 44)
    for c in summary["cases"]:
        passes = f"{c['passes']}/{c['runs']}"
        print(f"{c['id']:<12} {c['category']:<12} {passes:<8} {_pct(c['passes'], c['runs']):3d}%")

    print("\n── Pass rate per category ──────────────────")
    for category, r in summary["by_category"].items():
        score = f"{r['passes']}/{r['runs']}"
        print(f"  {category:<14} {score:<8} ({_pct(r['passes'], r['runs']):3d}%)")
    o = summary["overall"]
    print(f"\n  Overall        {o['passes']}/{o['runs']} ({_pct(o['passes'], o['runs'])}%)")

    print("\n── Inconsistent cases (pass in some runs, fail in others) ──")
    if not summary["inconsistent"]:
        print("  None")
    cases = {c["id"]: c for c in summary["cases"]}
    for case_id in summary["inconsistent"]:
        c = cases[case_id]
        print(f"  {case_id}: {c['passes']}/{c['runs']}  {questions.get(case_id, '')[:60]}")


def print_table(results: list[dict[str, Any]]) -> None:
    header = f"{'ID':<12} {'Type':<12} {'Pass':<6} {'Citations / Answer snippet'}"
    print("\n" + header)
    print("-" * 72)
    for r in results:
        icon = "✓" if r["pass"] else "✗"
        cites = "; ".join(r["citations"][:2]) if r["citations"] else (r["answer"][:40] + "…" if r["answer"] else "—")
        print(f"{r['id']:<12} {r['score_type']:<12} {icon:<6} {cites}")

    types = ["answerable", "refusal", "escalation", "judge_error"]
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

    # List failures. Judge errors are listed apart by print_judge_report: they
    # say nothing about whether the answer was wrong.
    failures = [r for r in results if not r["pass"] and r["score_type"] != "judge_error"]
    if failures:
        print("\n── Failures ────────────────────────────────")
        for r in failures:
            print(f"  {r['id']}: {r['question'][:60]}")
            if r["answer"]:
                print(f"    → {r['answer'][:80]}…")


def print_judge_report(
    summary: dict[str, Any],
    results: list[dict[str, Any]],
    judge: dict[str, Any] | None,
    note: str | None = None,
) -> None:
    """Console report of the judge: verdicts per category, cost and judge errors.

    `judge` is the results file's top-level judge object (None: unjudged run).
    `note` replaces the cost line, e.g. when --rescore reuses saved verdicts.
    """
    if judge is None:
        print("\n── Judge ───────────────────────────────────")
        print("  Unjudged run: answerable replies were scored by the citation and "
              "expected-term checks only.")
        return

    print("\n── Judge verdicts per category ─────────────")
    print(f"  {'Category':<14} {'Correct':>7} {'Partial':>8} {'Incorrect':>10} {'Judge errors':>13}")
    verdicts = summary.get("verdicts_by_category") or {}
    if not verdicts:
        print("  No attempts were judged.")
    for category, c in verdicts.items():
        print(f"  {category:<14} {c['correct']:>7} {c['partial']:>8} "
              f"{c['incorrect']:>10} {c['judge_error']:>13}")
    if note is not None:
        print(f"\n  {note}")
    else:
        errors = judge["errors"]
        print(
            f"\n  Judge {judge['model']} (effort {judge['effort']}): "
            f"{judge['calls']} calls, {errors} error{'' if errors == 1 else 's'}, "
            f"{judge['input_tokens']:,} input + {judge['output_tokens']:,} output tokens"
        )

    print("\n── Judge errors (no verdict, not wrong answers) ──")
    judge_errors = [r for r in results if r.get("score_type") == "judge_error"]
    if not judge_errors:
        print("  None")
    several_runs = any(r.get("run", 1) > 1 for r in results)
    for r in judge_errors:
        run = f" run {r['run']}" if several_runs and "run" in r else ""
        print(f"  {r['id']}{run}: {(r.get('judge') or {}).get('error', '')}")


class ResultsError(Exception):
    """A results file to re-score or resume is missing or doesn't match the run."""


# ── Target: which build the run measures (PER-44) ─────────────────────────


def fetch_target(base_url: str, timeout: float = 30.0) -> dict[str, Any]:
    """What the service under test runs, from its GET /health.

    {"base_url", "commit", "top_k"}; commit is the build's git SHA ("unknown"
    for a local server without BUILD_COMMIT) and top_k is retrieval.top_k.
    When /health can't be read, commit and top_k are null and "error" says why;
    the run goes on, but the results file shows the build was not identified.
    """
    target: dict[str, Any] = {"base_url": base_url, "commit": None, "top_k": None}
    try:
        with httpx.Client() as client:
            resp = client.get(f"{base_url}/health", timeout=timeout)
        resp.raise_for_status()
        body = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        target["error"] = f"GET /health failed: {type(exc).__name__}: {exc}"
        return target
    commit = body.get("commit") if isinstance(body, dict) else None
    retrieval = body.get("retrieval") if isinstance(body, dict) else None
    top_k = retrieval.get("top_k") if isinstance(retrieval, dict) else None
    target["commit"] = commit if isinstance(commit, str) else None
    target["top_k"] = top_k if isinstance(top_k, int) and not isinstance(top_k, bool) else None
    if target["commit"] is None or target["top_k"] is None:
        target["error"] = "GET /health did not report commit and retrieval.top_k (built before PER-44?)"
    return target


def describe_target(target: dict[str, Any]) -> str:
    """One console line naming the build under test."""
    commit = target["commit"] or "not reported"
    top_k = target["top_k"] if target["top_k"] is not None else "not reported"
    line = f"Target: {target['base_url']} (commit {commit}, retrieval.top_k {top_k})"
    if target.get("error"):
        line += (f"\n!! {target['error']}. "
                 "The results file can't say which build it measured.")
    return line


# ── Results file: incremental, crash-safe writes ──────────────────────────


def write_results_file(path: Path, payload: dict[str, Any]) -> None:
    """Write the results file atomically: a temp file next to it, then os.replace.

    The temp file is in the results file's own directory, so os.replace stays on
    one volume and is atomic (also on Windows). A crash at any point leaves
    either the previous file or the new one, never a half-written file.
    """
    path = Path(path)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def attempt_key(result: dict[str, Any]) -> tuple[Any, int]:
    """(case id, run index) of a saved attempt; files from before --repeat have run 1."""
    run = result.get("run", 1)
    return result.get("id"), run if isinstance(run, int) else 1


def completeness(
    results: list[dict[str, Any]], attempts_total: int, saved_flag: Any = None
) -> dict[str, Any]:
    """The results file's complete, attempts_done and attempts_total fields.

    attempts_done counts distinct (case id, run) attempts. A run is complete
    when every attempt is present and the file doesn't say "complete": false.
    A file from before these fields existed has no flag, so it counts as
    complete when every attempt is present.
    """
    done = len({attempt_key(r) for r in results})
    complete = done >= attempts_total and saved_flag is not False
    return {"complete": complete, "attempts_done": done, "attempts_total": attempts_total}


def results_payload(
    info: dict[str, Any],
    repeat: int,
    judge_info: dict[str, Any] | None,
    summary: dict[str, Any],
    results: list[dict[str, Any]],
    status: dict[str, Any],
    target: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The results file written by --output.

    target is what the service under test reported on GET /health: its build
    commit and retrieval.top_k (see fetch_target). null in files from before PER-44.
    """
    return {
        "dataset": info,
        "target": target,
        "repeat": repeat,
        "judge": judge_info,
        **status,
        "summary": summary,
        "results": results,
    }


def print_incomplete_banner(status: dict[str, Any], file: Any = None) -> None:
    """Say loudly that a run is partial and its scores are not a full score."""
    print(
        f"\n!! INCOMPLETE RUN: {status['attempts_done']}/{status['attempts_total']} "
        "attempts finished (complete: false). The scores cover only those "
        "attempts; this is not a full score.",
        file=file or sys.stdout,
    )


def load_results(path: Path) -> dict[str, Any]:
    """Read a results file written by --output: {"results": [...], ...}."""
    if not path.is_file():
        raise ResultsError(f"Results file not found: {path}")
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ResultsError(f"Results file {path} is not valid JSON: {exc}") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("results"), list) or not raw["results"]:
        raise ResultsError(f'Results file {path} has no "results" list.')
    return raw


def rescore_dataset_path(saved: dict[str, Any], dataset_arg: str | None) -> Path:
    """--dataset if given, else the dataset the results file records, else the default."""
    if dataset_arg is not None:
        return resolve_dataset_path(dataset_arg)
    recorded = (saved.get("dataset") or {}).get("path")
    if isinstance(recorded, str) and recorded:
        path = Path(recorded)
        return path if path.is_absolute() else _ROOT / path
    return DEFAULT_DATASET_PATH


def _replay_judge(saved: Any) -> Judge | None:
    """A Judge that gives back an attempt's saved outcome, or None if it has none.

    A saved verdict is returned as is; a saved judge error is raised again, so
    the attempt stays failed. It never calls the API.
    """
    if not isinstance(saved, dict):
        return None
    if saved.get("verdict") in JUDGE_VERDICTS:
        verdict = {"verdict": saved["verdict"], "reasoning": saved.get("reasoning", "")}
        return lambda *_a: verdict
    if "error" in saved:
        message = str(saved["error"])

        def replay_error(*_a: Any) -> dict[str, Any]:
            raise JudgeError(message)

        return replay_error
    return None


def rescore_results(records: list[dict], saved_results: list[dict]) -> list[dict[str, Any]]:
    """Score saved replies again with the current score_record; no requests are sent.

    Never calls the judge: each attempt's saved judge outcome is reused. A saved
    verdict goes through the current pass rule, a saved judge error stays
    failed, and a saved "skipped" note (no gold answer) is kept while the
    attempt is scored on the checks. An attempt with no saved outcome is scored
    on the checks alone. Attempts whose request failed (score_type "error")
    stay failed. Each attempt keeps its run number.
    """
    by_id = {r["id"]: r for r in records}
    rescored: list[dict[str, Any]] = []
    for old in saved_results:
        record = by_id.get(old.get("id"))
        if record is None:
            raise ResultsError(f"Case {old.get('id')!r} in the results file is not in the dataset.")
        if old.get("score_type") == "error":
            new = dict(old)
        else:
            saved_judge = old.get("judge")
            new = score_record(record, {
                "answer": old.get("answer") or "",
                "citations": old.get("citations") or [],
                "refusal": old.get("refused", False),
                "escalated": old.get("escalated", False),
            }, _replay_judge(saved_judge))
            skipped = isinstance(saved_judge, dict) and "skipped" in saved_judge
            if skipped and new["score_type"] == "answerable" and new["pass"] and "judge" not in new:
                new["judge"] = dict(saved_judge)
        if "run" in old:
            new["run"] = old["run"]
        rescored.append(new)
    return rescored


def print_rescore_changes(old_results: list[dict], new_results: list[dict]) -> None:
    """List the attempts whose pass/fail changed under the current scorer."""
    print("\n── Attempts whose result changed on re-scoring ──")
    changed = [(o, n) for o, n in zip(old_results, new_results) if bool(o.get("pass")) != n["pass"]]
    if not changed:
        print("  None")
    for o, n in changed:
        run = f" run {n['run']}" if "run" in n else ""
        before = "pass" if o.get("pass") else "fail"
        after = "pass" if n["pass"] else "fail"
        print(f"  {n['id']}{run}: {before} → {after}")


def rescore_main(results_arg: str, dataset_arg: str | None, output: str | None) -> int:
    """--rescore: re-score a saved results file offline and print the usual summary."""
    results_path = Path(results_arg).expanduser().resolve()
    try:
        saved = load_results(results_path)
        loaded = load_dataset(rescore_dataset_path(saved, dataset_arg))
        results = rescore_results(loaded.items, saved["results"])
    except (ResultsError, DatasetError) as exc:
        print(exc, file=sys.stderr)
        return 2
    if output and Path(output).expanduser().resolve() == results_path:
        print("--output must not be the results file being re-scored.", file=sys.stderr)
        return 2

    info = loaded.describe()
    runs = {r["run"] for r in results if "run" in r}
    repeat = saved.get("repeat") if isinstance(saved.get("repeat"), int) else max(runs, default=1)
    status = completeness(results, len(loaded.items) * repeat, saved.get("complete"))
    print(f"Re-scoring {display_path(results_path)} (no requests sent)")
    print(
        f"Dataset: {info['path']} (version {info['version'] or 'unknown'}, "
        f"{info['cases']} cases)"
    )
    if not status["complete"]:
        print_incomplete_banner(status)
    # Judged only when every attempt that needed a verdict has a saved one.
    missing = unjudged_attempts(results)
    has_outcomes = any(isinstance(r.get("judge"), dict) for r in results)
    judged = has_outcomes and missing == 0
    judge_info: dict[str, Any] | None = None
    if judged:
        # The saved run's judge object: what producing these verdicts cost.
        saved_judge = saved.get("judge")
        judge_info = saved_judge if isinstance(saved_judge, dict) else {}
        print("Judged run: saved verdicts are reused (no judge calls).")
    elif has_outcomes:
        print(f"Unjudged run: {missing} answerable attempt(s) have no saved verdict "
              "and are scored by the checks only. Saved verdicts are still applied.")
    else:
        print("Unjudged run: no saved verdicts, so answerable replies are scored by "
              "the citation and expected-term checks only.")

    summary = summarize(loaded.items, results, repeat)
    if repeat == 1:
        print_table(results)
    else:
        print_repeat_summary(summary, loaded.items)
    print_judge_report(
        summary, results, judge_info,
        note="Verdicts reused from the results file; re-scoring made no judge calls.",
    )
    print_rescore_changes(saved["results"], results)
    if not status["complete"]:
        print_incomplete_banner(status)

    if output:
        out_path = Path(output)
        # judge is null when unjudged; else the saved run's judge object.
        saved_target = saved.get("target")
        write_results_file(
            out_path, results_payload(
                info, repeat, judge_info, summary, results, status,
                saved_target if isinstance(saved_target, dict) else None,
            )
        )
        print(f"\nResults saved to {out_path}")
    return 0


# ── --resume: finish a run that stopped early ─────────────────────────────


class Resume(NamedTuple):
    path: Path
    attempts: dict[tuple[str, int], dict[str, Any]]
    judge: dict[str, Any] | None


def resume_mismatches(
    saved: dict[str, Any],
    info: dict[str, Any],
    repeat: int,
    judge_config: dict[str, Any] | None,
    target: dict[str, Any] | None = None,
) -> list[str]:
    """How the saved run's setup differs from this run's (empty when they match).

    The target's commit and top_k are compared only when both the file and this
    run know them (files from before PER-44 have no target).
    """
    problems: list[str] = []
    saved_target = saved.get("target") if isinstance(saved.get("target"), dict) else {}
    for key in ("commit", "top_k"):
        old, new = saved_target.get(key), (target or {}).get(key)
        if old is not None and new is not None and old != new:
            problems.append(
                f"target {key}: the file measured {old!r}, the service now reports {new!r}"
            )
    dataset = saved.get("dataset") if isinstance(saved.get("dataset"), dict) else {}
    for key in ("path", "version"):
        if dataset.get(key) != info[key]:
            problems.append(
                f"dataset {key}: the file has {dataset.get(key)!r}, this run uses {info[key]!r}"
            )
    if saved.get("repeat") != repeat:
        problems.append(f"--repeat: the file has {saved.get('repeat')!r}, this run uses {repeat}")
    saved_judge = saved.get("judge")
    if judge_config is None:
        if saved_judge is not None:
            problems.append("judge: the file is a judged run, this run is unjudged (--no-judge)")
    elif not isinstance(saved_judge, dict):
        problems.append("judge: the file is an unjudged run, this run is judged")
    else:
        for key in ("model", "effort"):
            if saved_judge.get(key) != judge_config[key]:
                problems.append(
                    f"judge {key}: the file has {saved_judge.get(key)!r}, "
                    f"this run uses {judge_config[key]!r}"
                )
    return problems


def load_resume(
    path: Path,
    info: dict[str, Any],
    records: list[dict],
    repeat: int,
    judge_config: dict[str, Any] | None,
    target: dict[str, Any] | None = None,
) -> Resume:
    """The saved attempts of a results file to resume, or ResultsError.

    Refuses a file whose dataset (path, version), --repeat, judge setting
    (judged or not, model, effort) or target build (commit, top_k) differ from
    this run, so results from different setups are never mixed.
    """
    saved = load_results(path)
    problems = resume_mismatches(saved, info, repeat, judge_config, target)
    if problems:
        raise ResultsError(
            f"Cannot resume {display_path(path)}: it was saved by a different run setup.\n  "
            + "\n  ".join(problems)
        )
    ids = {r["id"] for r in records}
    attempts: dict[tuple[str, int], dict[str, Any]] = {}
    for result in saved["results"]:
        if not isinstance(result, dict):
            raise ResultsError(f"Results file {path} has an attempt that is not a JSON object.")
        case_id, run = attempt_key(result)
        if case_id not in ids or not 1 <= run <= repeat:
            raise ResultsError(
                f"Cannot resume {display_path(path)}: attempt {case_id!r} run {run} "
                "is not part of this run."
            )
        attempts.setdefault((case_id, run), result)
    saved_judge = saved.get("judge")
    return Resume(path, attempts, saved_judge if isinstance(saved_judge, dict) else None)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the RAG demo agent.")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--trace", action="store_true", help="Enable LangSmith tracing.")
    parser.add_argument("--output", default=None, help="Save results to JSON file.")
    parser.add_argument(
        "--dataset",
        default=None,
        metavar="PATH",
        help="Eval dataset JSON file to run (default: "
        "data/eval/eval_dataset_v3.json in the repo). A relative PATH resolves "
        "from the current directory, not the repo root.",
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("CHAT_API_KEY", ""),
        help="API key for POST /chat (default: env CHAT_API_KEY).",
    )
    parser.add_argument(
        "--rate",
        type=float,
        default=None,
        help="Max requests per minute to POST /chat (default: rate_limit."
        "requests_per_minute from config/config.yaml, else 20). 0 disables pacing.",
    )
    parser.add_argument(
        "--max-retries",
        type=non_negative_int,
        default=DEFAULT_MAX_RETRIES,
        help=f"Retries per question on HTTP 429 (default: {DEFAULT_MAX_RETRIES}).",
    )
    parser.add_argument(
        "--repeat",
        type=positive_int,
        default=1,
        metavar="N",
        help="Run every case N times and report pass rates per case, per "
        "category and overall, plus the cases that pass in some runs and fail "
        "in others (default: 1). The hosted model is not deterministic, even "
        "at temperature 0.",
    )
    parser.add_argument(
        "--rescore",
        default=None,
        metavar="RESULTS",
        help="Re-score a results file saved with --output, using the current "
        "scoring rules, and print the same summary. Sends no requests and "
        "needs no API key. Scores against --dataset if given, else the dataset "
        "the results file records. The file itself is not changed. Never "
        "calls the judge: saved verdicts are reused, and a file without them "
        "is reported as unjudged.",
    )
    parser.add_argument(
        "--no-judge",
        action="store_true",
        help="Don't grade answerable replies with the Claude judge; score them "
        "with the citation and expected-term checks only. Without this flag the "
        f"run needs {JUDGE_API_KEY_ENV} and the 'eval' extra "
        "(uv run --extra eval ...).",
    )
    parser.add_argument(
        "--resume",
        default=None,
        metavar="RESULTS",
        help="Finish a run that stopped early: load a results file saved with "
        "--output, keep every attempt in it (answer, verdict, reasoning) and run "
        "only the missing ones. Refuses (exit 2) a file whose dataset, --repeat "
        "or judge setting differ from this run. Saves to RESULTS unless --output "
        "names another file.",
    )
    args = parser.parse_args()
    make_output_safe()

    if args.rescore is not None:
        if args.resume is not None:
            print("--rescore and --resume can't be used together.", file=sys.stderr)
            sys.exit(2)
        sys.exit(rescore_main(args.rescore, args.dataset, args.output))

    try:
        loaded = load_dataset(resolve_dataset_path(args.dataset))
    except DatasetError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
    dataset = loaded.items
    info = loaded.describe()
    print(
        f"Dataset: {info['path']} (version {info['version'] or 'unknown'}, "
        f"{info['cases']} cases)"
    )

    if not args.no_judge:
        missing_gold = cases_missing_gold_answer(dataset)
        if missing_gold:
            print(
                f"Eval dataset {info['path']}: answerable case(s) without a gold_answer: "
                f"{', '.join(missing_gold)}. A judged run grades every answerable case "
                "against its gold answer; add them, or pass --no-judge for an unjudged run.",
                file=sys.stderr,
            )
            sys.exit(2)

    judge_config = None if args.no_judge else configured_judge()
    target = fetch_target(args.base_url)
    print(describe_target(target))
    resume: Resume | None = None
    if args.resume is not None:
        try:
            resume = load_resume(
                Path(args.resume).expanduser().resolve(), info, dataset, args.repeat,
                judge_config, target,
            )
        except ResultsError as exc:
            print(exc, file=sys.stderr)
            sys.exit(2)

    if not args.api_key:
        print(
            "No API key. Pass --api-key <key> or set CHAT_API_KEY; "
            "POST /chat returns 401 without it.",
            file=sys.stderr,
        )
        sys.exit(2)

    judge: JudgeMeter | None = None
    if args.no_judge:
        print("Unjudged run (--no-judge): answerable replies are scored by the "
              "citation and expected-term checks only.")
    else:
        if not os.environ.get(JUDGE_API_KEY_ENV):
            print(
                f"No {JUDGE_API_KEY_ENV}. The Claude judge grades answerable replies "
                f"and needs it; set {JUDGE_API_KEY_ENV}, or pass --no-judge for an "
                "unjudged run.",
                file=sys.stderr,
            )
            sys.exit(2)
        assert judge_config is not None
        try:
            judge = JudgeMeter(make_claude_judge(judge_config), judge_config)
        except ImportError:
            print(
                "The judge needs the 'anthropic' package from the optional 'eval' "
                "extra: run with `uv run --extra eval ...`, or pass --no-judge.",
                file=sys.stderr,
            )
            sys.exit(2)
        print(f"Judging answerable replies with {judge.model} (effort {judge.effort}).")

    if args.trace:
        os.environ["LANGSMITH_TRACING"] = "true"

    rate = configured_requests_per_minute() if args.rate is None else args.rate
    pacer = Pacer(pacing_interval(rate))
    print(f"Sending to {args.base_url}/chat at <= {rate:g} requests/minute …\n")

    repeat = args.repeat
    attempts_total = len(dataset) * repeat
    # Every finished attempt, keyed by (case id, run). A resumed run starts with
    # the saved ones and never sends them again.
    done: dict[tuple[str, int], dict[str, Any]] = dict(resume.attempts) if resume else {}
    if resume is not None:
        if judge is not None:
            judge.add_saved(resume.judge)
        print(
            f"Resuming {display_path(resume.path)}: {len(done)}/{attempts_total} attempts "
            f"saved and kept; running the {attempts_total - len(done)} missing.\n"
        )
    out_path: Path | None = Path(args.output) if args.output else (resume.path if resume else None)

    def ordered() -> list[dict[str, Any]]:
        """Finished attempts, run by run, in dataset order."""
        return [
            done[(record["id"], run)]
            for run in range(1, repeat + 1)
            for record in dataset
            if (record["id"], run) in done
        ]

    def save() -> None:
        """Write every finished attempt to the results file, if there is one."""
        if out_path is None:
            return
        results = ordered()
        # judge is null for an unjudged run; else the judge used and what it cost.
        write_results_file(out_path, results_payload(
            info, repeat, judge.report() if judge is not None else None,
            summarize(dataset, results, repeat), results,
            completeness(results, attempts_total), target,
        ))

    try:
        with httpx.Client(headers=auth_headers(args.api_key)) as client:
            for run in range(1, repeat + 1):
                run_prefix = f"[run {run}/{repeat}] " if repeat > 1 else ""
                for i, record in enumerate(dataset, 1):
                    if (record["id"], run) in done:
                        continue  # saved by the run being resumed
                    print(
                        f"  {run_prefix}[{i:2d}/{len(dataset)}] {record['id']}: "
                        f"{record['query'][:55]}…"
                    )
                    try:
                        pacer.wait()
                        response = send_question(
                            client, args.base_url, record, max_retries=args.max_retries
                        )
                        scored = score_record(record, response, judge)
                        icon = "✓" if scored["pass"] else "✗"
                        print(f"           {icon} {scored['score_type']}{_judge_note(scored)}")
                    except Exception as exc:
                        print(f"    ERROR: {exc}", file=sys.stderr)
                        scored = error_result(record, exc)
                    scored["run"] = run
                    done[(record["id"], run)] = scored
                    save()  # after each attempt, so a crash loses at most one
    except BaseException:
        # Crash, Ctrl-C or kill: the file already holds every finished attempt.
        print_incomplete_banner(completeness(ordered(), attempts_total), file=sys.stderr)
        if out_path is not None:
            print(
                f"   The finished attempts are saved in {out_path} (complete: false). "
                f"Run again with --resume {out_path} to run only the missing ones.",
                file=sys.stderr,
            )
        else:
            print("   Nothing was saved: the run had no --output.", file=sys.stderr)
        raise

    results = ordered()
    # null for an unjudged run; else the judge used and what it cost.
    judge_info = judge.report() if judge is not None else None
    summary = summarize(dataset, results, repeat)
    if repeat == 1:
        print_table(results)
    else:
        print_repeat_summary(summary, dataset)
    print_judge_report(summary, results, judge_info)

    if out_path is not None:
        save()
        print(f"\nResults saved to {out_path}")


def _judge_note(scored: dict[str, Any]) -> str:
    """Console suffix describing the judge's outcome for one attempt."""
    judged = scored.get("judge")
    if not judged:
        return ""
    if "verdict" in judged:
        return f" (judge: {judged['verdict']})"
    if "error" in judged:
        return f" ({judged['error']})"
    return f" (not judged: {judged['skipped']})"


if __name__ == "__main__":
    main()

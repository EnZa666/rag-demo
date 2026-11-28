# Eval answer-correctness judge

* Author: Michael Massicks
* Status: Delivered (PR #42, #43, #44; judged score recorded in PR #45)
* Date: 2026-11-28

## Problem

`scripts/eval.py` passes an answerable case when the agent did not refuse, gave a non-empty answer, returned at least one citation, and the answer contains at least one of the case's `expected_answer_contains` terms (PER-34, a case-insensitive substring match). The term check is weak. Terms like `5`, `US` or `Settings` match almost any answer (PER-35), and a wrong answer that shares one word with the right one passes. No code reads `gold_answer`. So the published 140/140 means "answered with a citation and a matching word", not "answered correctly". A client who reads the harness can see this. The demo exists to prove the quality of the work, so the score must measure correctness.

## Goals

* Each answerable attempt is graded against its `gold_answer` by an LLM judge from a different model family than the agent (Claude judges DeepSeek).
* An answerable attempt passes only if the current checks pass and the judge's verdict is `correct`.
* Every judged attempt saves the judge's reasoning and verdict in the results file, so a reader can audit any grade.
* Each run reports the judge model and the tokens it used.
* The README records a new `--repeat 5` score under the new rule, and states how well the judge agrees with a human on one run.

## Non-goals

* Faithfulness (whether the answer sticks to the retrieved passages). That is the next ticket, and it needs `/chat` to return passages.
* Changing `/chat`, the agent, or retrieval.
* Growing the dataset to 50 cases. That is a separate ticket that comes after this one.
* A quality page or dashboard.
* Judging refusal, escalation, or adversarial cases. Their current checks stay as they are.
* Removing the unused `ragas` and `datasets` dependencies.
* Running the eval in CI.

## User journeys

### J-1: Owner runs a judged eval

* Given: the stack is running, and `CHAT_API_KEY` and `ANTHROPIC_API_KEY` are set.
* When: the owner runs `scripts/eval.py --repeat 5 --output <file>`.
* Then: each answerable attempt is judged. The console shows pass rates as before, plus the count of `correct`, `partial` and `incorrect` verdicts per category, and the judge model and tokens used. The output file holds the verdict and reasoning for each attempt.

### J-2: Owner runs a free, unjudged eval

* Given: the stack is running, and `ANTHROPIC_API_KEY` may be unset.
* When: the owner runs `scripts/eval.py --no-judge`.
* Then: scoring works as it does today, with no judge calls. The console and the output file say the run is unjudged, so the run can't be mistaken for a published score.

### J-3: Judge key missing

* Given: `ANTHROPIC_API_KEY` is unset.
* When: the owner runs `scripts/eval.py` without `--no-judge`.
* Then: the script exits with a message naming the missing variable and `--no-judge`, before it sends any request to `/chat`.

### J-4: Judge call fails

* Given: a judged run is in progress.
* When: a judge call fails after the SDK's retries, the model refuses (`stop_reason: "refusal"`), or the response doesn't match the schema.
* Then: that attempt fails with `score_type: "judge_error"` and the error text. The run continues. The console lists judge errors separately from wrong answers.

### J-5: Owner checks the judge against a human

* Given: a judged `--repeat 1` results file.
* When: the owner grades each answerable answer by hand, using the same rubric, without looking at the judge's verdict first.
* Then: the owner counts how often their verdict matches the judge's. The README records that count (for example "14/15").

## Technical design

```mermaid
sequenceDiagram
    actor Owner
    participant Eval as scripts/eval.py
    participant Chat as POST /chat
    participant Judge as Claude (Anthropic API)
    Owner->>Eval: run (--repeat N, --output)
    Eval->>Eval: check CHAT_API_KEY and ANTHROPIC_API_KEY
    loop each case, each run
        Eval->>Chat: query, corpus_id
        Chat-->>Eval: answer, citations, refusal, escalated
        alt answerable and current checks pass
            Eval->>Judge: rubric + question + gold_answer + answer
            Judge-->>Eval: {reasoning, verdict}
        end
        Eval->>Eval: score attempt
    end
    Eval-->>Owner: pass rates, verdict counts, judge tokens, results file
```

**Judge call.** Use the official `anthropic` Python SDK, `client.messages.create` with structured outputs (`output_config.format`, a JSON schema). Don't use the OpenAI-compatible shim or LangChain. The schema is `{"reasoning": string, "verdict": "correct" | "partial" | "incorrect"}`, with `reasoning` first so the model reasons before it picks a verdict. Check `stop_reason` before reading content: `refusal` or `max_tokens` is a judge error (J-4). The rubric is a fixed system prompt (in the eval script or a file next to it). Each request sends the question, the `gold_answer` and the agent's answer. It does not send `expected_answer_contains`, because some of those terms are too generic to serve as facts (PER-35).

**Rubric.**
* `correct`: the answer states every key fact of the gold answer that bears on the question, and contradicts none of them. Different wording, order, or extra detail that doesn't contradict the gold answer is fine.
* `partial`: nothing contradicts the gold answer, but at least one key fact is missing.
* `incorrect`: the answer contradicts the gold answer, answers a different question, or misses the main point.

Do not judge the citations or style. Citations keep their own check.

**Judge only when it can change the result.** If the current checks already fail (refused, empty answer, no citations, or no expected term), skip the judge and keep the current failure. This saves cost and keeps the failure reasons separate. The expected-term check stays as a cheap first filter, and it is the whole correctness check in a `--no-judge` run.

**`--rescore` (PER-34).** `--rescore` stays offline and never calls the judge. For each saved attempt, it keeps the saved `judge` object and applies the pass rule with that verdict. An attempt with no saved verdict, from a `--no-judge` run or from before this change, is scored without one, and the rescored run is reported as unjudged. A saved `judge_error` stays failed.

**Config.** Add an `eval.judge` block to `config/config.yaml`: `model` (default `claude-opus-5-5`), `effort` (default `low`), `max_tokens` (default 16000). Opus 5.5 always thinks, and thinking counts toward `max_tokens`. A tight cap would turn long verdicts into judge errors. Billing counts only the tokens used. The script reads it the same way it already reads `rate_limit` (YAML directly, not `load_config()`). The key comes from `ANTHROPIC_API_KEY` only.

**Dependency.** Add `anthropic` as a new optional extra `eval` in `pyproject.toml`, and update `uv.lock`. The server doesn't import it. Document `uv run --extra eval ...` in the README.

**Flags.** Judging is on by default. `--no-judge` turns it off.

**Results file.** Each answerable attempt that was judged gets a `judge` object with `verdict` and `reasoning`. A judge error sets `score_type: "judge_error"` and `judge.error`. The top level gets a `judge` object: `null` for a `--no-judge` run, otherwise `{"model", "effort", "calls", "errors", "input_tokens", "output_tokens"}`, with tokens summed from `response.usage`. `summary` gets verdict counts per category. All existing fields stay.

**Dataset.** `cs-05` ("How do I cancel my subscription?") is answerable in v3 but has `gold_answer: null`. The corpus has no cancellation steps. It documents only what happens after cancelling (`cs-refund-policy`). So the correct answer says the steps aren't documented and gives what is documented. An answer that invents steps (for example "go to Settings → Billing → Cancel") contradicts the gold answer and is `incorrect`. That makes this case a hallucination test. Set these values:

* `gold_answer`: "The documentation does not describe how to cancel a subscription, so the user should contact Meridian support for the steps. What is documented is the effect of cancelling: on a monthly plan, the plan stays active until the end of the current billing cycle and no partial refund is issued. On an annual plan, the user gets a prorated refund for unused full months, calculated as annual amount paid × (months remaining ÷ 12); cancellations with fewer than 30 days remaining get no refund. Refunds are requested by emailing support@meridianapp.com with the subject 'Refund Request — [Workspace Name]' and the invoice number."
* `expected_citation_docs`: `["cs-refund-policy"]`
* `expected_answer_contains`: unchanged (`["cancel", "refund", "billing"]`). Correct answers word "not documented" in many ways, so a stricter term would fail them at the filter before the judge sees them.

The dataset becomes v3.1, with a changelog entry. When judging is on, an answerable case without a `gold_answer` is a dataset error, and the script exits before any request. With `--no-judge`, the check is skipped, because the v1 dataset (`eval_dataset.json`) has no gold answers and must still run.

**Testing seams.** Scoring takes the judge as an injected callable `(question, gold_answer, key_facts, answer) -> verdict result`. Tests use a fake judge plus the existing fake `/chat` in `tests/test_eval.py`. Tests make no network calls. Cover:
* the pass rule for each verdict
* skipping the judge when the current checks fail
* the judge-error path
* the missing-key exit
* the missing-`gold_answer` exit
* `--no-judge`
* the results-file shape

One more test builds the real request from the real rubric and checks the schema and fields, without sending it.

**Docs.** Update the `scripts/eval.py` row and the "Evals report pass rates" principle in `ARCHITECTURE.md`. Update the README Eval section: the pass rule, the judge, the cost per run, `--no-judge`, the new score, and the human-agreement count.

## Decisions

| Decision | Chosen | Instead of | Why | Cost |
|---|---|---|---|---|
| How to grade correctness | LLM judge against `gold_answer`, after the PER-34 term check | Term check only, made stricter (PER-35) | Stricter terms still miss correct paraphrases and can't tell a right answer from a wrong one that uses the same words | Costs money per run; the judge varies between runs |
| Judge family | Claude | DeepSeek (the agent's family) | Avoids a model grading its own family's output; the owner has Anthropic credits | Needs a second API key |
| Judge model | `claude-opus-5-5`, effort `low` | `claude-sonnet-5-5` | The most capable default; grading against a gold answer is easy, so `low` effort is enough | About twice Sonnet's price; set in config, so easy to change |
| Scale | 3 verdicts, only `correct` passes | Pass/fail, or a 1–5 score | Small scales agree best with humans; `partial` shows near-misses without counting them as passes | Stricter than today; the score may drop |
| Framework | Own code in `eval.py` | Ragas or DeepEval | The grading logic stays short and readable for a client; no new framework | No ready-made metrics |
| Judge on by default | Yes, with `--no-judge` | Off by default | The published score must be the judged one | Each default run costs money |
| Judge input | Question, gold answer and answer only | Also the retrieved passages | `/chat` doesn't return passages; faithfulness is the next ticket | Doesn't catch claims that are correct but not in the sources |

## Risks and rollout

* **Cost.** Estimate at Opus 5.5 rates ($4 / $20 per million tokens): 15 answerable × 5 runs = 75 calls at about 1.5k input and up to about 500 output tokens each. That is about $1.20 per `--repeat 5` run. The README states the measured figure from the first real run.
* **Score drop.** Answers that were passing may now fail. Record the honest number. Don't tune the rubric to hit 100%.
* **Judge variance.** Opus 5.5 takes no `temperature`, so verdicts can vary between runs. `--repeat` already reports inconsistent cases, and the human-agreement check catches a judge that is too lenient or too strict.
* **Secrets.** `ANTHROPIC_API_KEY` stays in `.env`. Don't write it to the results file or the console.
* **Rollback.** `--no-judge` restores the old scoring with no code change.

## Acceptance

| ID | Done when | Proves | How to check |
|---|---|---|---|
| AC-1 | With a fake judge returning `correct`, `partial`, `incorrect` in turn, only `correct` attempts pass, and the summary counts each verdict per category | J-1 | `pytest tests/test_eval.py` |
| AC-2 | A judged run against the real stack writes `judge.verdict` and `judge.reasoning` on every judged answerable attempt, and a top-level `judge` object with model and token totals | J-1 | Owner runs `uv run --extra eval --env-file .env python scripts/eval.py --repeat 1 --output ...` and inspects the file |
| AC-3 | An attempt that fails the current checks has no `judge` object, and the fake judge is not called | J-1 | `pytest` |
| AC-4 | `--no-judge` makes no judge calls, writes `"judge": null`, and prints that the run is unjudged | J-2 | `pytest` |
| AC-5 | With `ANTHROPIC_API_KEY` unset and no `--no-judge`, the script exits non-zero before any `/chat` request, and the message names the variable and `--no-judge` | J-3 | `pytest` (fake `/chat` records no request) |
| AC-6 | A judge that raises, or returns a refusal or bad JSON, gives that attempt `score_type: "judge_error"`, and the run finishes | J-4 | `pytest` |
| AC-7 | With judging on, an answerable case with no `gold_answer` makes the script exit before any request; with `--no-judge`, the v1 dataset still runs; v3.1 has a gold answer for `cs-05` | J-1, J-2 | `pytest`; inspect `eval_dataset_v3.json` |
| AC-8 | The README shows a judged `--repeat 5` score with date, dataset version, judge model, cost, and the human-agreement count from J-5 | J-1, J-5 | Read the README; the linked results file exists in `data/eval/` |
| AC-9 | The request built from the real rubric uses the configured model, structured output with the schema above, and includes the question, gold answer and answer | J-1 | `pytest` (request built, not sent) |
| AC-10 | `--rescore` of a judged results file makes no judge calls and keeps each saved verdict. `--rescore` of an unjudged file (such as `eval_results_k8_filestorage_repeat5.json`) still gives 140/140 and reports the run as unjudged | J-2 | `pytest`; `scripts/eval.py --rescore data/eval/eval_results_k8_filestorage_repeat5.json` |

## Open decisions

None.

Settled: the `cs-05` gold answer under **Dataset**, approved by the owner on 2026-11-28. It leaves out plan downgrades on purpose, because downgrading isn't cancelling. The judge model is `claude-opus-5-5`, chosen by the owner on 2026-11-28. If cost is a problem after the first run, switch `eval.judge.model` to `claude-sonnet-5-5`.

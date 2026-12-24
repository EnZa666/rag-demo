# RAG Support Agent — LangGraph + pgvector

A retrieval-augmented support assistant over three knowledge bases, built with **LangGraph**, **Supabase pgvector** and **FastAPI**, with an embeddable chat widget and a custom evaluation harness.

The agent answers only from the knowledge base a question belongs to, cites every source it uses, refuses questions its documents can't answer, and escalates to a human through Slack when asked.

| Corpus | What it covers |
|---|---|
| **Customer Support** | Billing, refunds, SLA, troubleshooting, account management |
| **HR Portal** | Leave policy, benefits, performance reviews, remote work |
| **Internal IT** | VPN setup, MFA, software requests, security incidents |

How it works:

- **Corpus routing.** Retrieval is filtered to the chosen corpus, so a VPN question never pulls HR policy.
- **Two-gate refusal.** The pipeline refuses before generation when retrieval scores are too low, and after generation when the answer has no citations.
- **Sources first, then a streamed answer.** The model writes its Sources block before the answer. In the widget, the source chips appear first and the answer text follows as it is written. If the Sources block is empty, the server stops reading the model and refuses, so an unsourced answer is never shown, not even in part.
- **Escalation.** A request for a human posts a structured message to Slack instead of inventing a resolution.
- **Evaluation.** `scripts/eval.py` scores the agent against a hand-curated set of 28 answerable, refusal, escalation and adversarial cases, and reports pass rates over repeated runs (see [Tests and eval](#tests-and-eval)).

| Layer | Technology |
|---|---|
| Agent orchestration | [LangGraph](https://github.com/langchain-ai/langgraph) `StateGraph` |
| LLM | DeepSeek v4.1-flash via BytePlus Ark (OpenAI-compatible) |
| Embeddings | Skylark Embedding Vision, 1024 dimensions, via BytePlus Ark |
| Vector store and checkpoints | Supabase pgvector (PostgreSQL) |
| API server | FastAPI, HTTP with Server-Sent Events |
| Chat UI | Embeddable widget: React and TypeScript, built by Vite into one ES module; Shadow DOM, marked and DOMPurify |
| Escalation | Slack incoming webhook |
| Corpus | 45 Markdown documents |

For the design (system and sequence diagrams, the agent graph, components, trade-offs), see **[ARCHITECTURE.md](ARCHITECTURE.md)**.

---

## Live demo

> **Live demo →** https://rag-demo-933280952264.us-central1.run.app/  
> **Loom walkthrough →** *(link)*

The demo is a sample "Meridian Labs" page with the chat widget in the bottom-right corner. The page, the widget and the API are served by one Cloud Run service. After a quiet period, the first answer can take up to about 50 seconds while the container starts and Supabase resumes.

---

## Quickstart

You need:

- [uv](https://docs.astral.sh/uv/) (it installs the Python version pinned in `.python-version`);
- a [Supabase](https://supabase.com) project (its database holds the vectors and the conversation checkpoints);
- a BytePlus Ark API key, for the LLM and embeddings;
- a Slack incoming webhook URL, or the `stub` escalation backend (see step 2);
- `psql`, for the migration.

The commands are for bash or zsh. On Windows, use Git Bash or WSL.

**1. Clone and install.**

```bash
git clone https://github.com/EnZa666/rag-demo.git
cd rag-demo
uv sync
cd widget && npm ci && npm run build && cd ..   # Node 26 LTS: builds the widget into static/widget/
```

The widget bundle is built from `widget/` and is not committed. Without a build, `/widget/*` returns 404. Rebuild after changing anything in `widget/`.

**2. Configure.** Copy the example file and fill in the values. [Configuration](#configuration) lists every variable.

```bash
cp .env.example .env
```

The server will not start until these seven are set: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_DB_URL`, `ADMIN_API_KEY`, `CHAT_API_KEY` and `SESSION_TOKEN_SECRET`. Generate the three secrets of your own (`ADMIN_API_KEY`, `CHAT_API_KEY`, `SESSION_TOKEN_SECRET`) with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Also set `ARK_API_KEY`: the server starts without it, but cannot answer. With the default `escalation.backend: "slack"` in `config/config.yaml`, `SLACK_WEBHOOK_URL` must be non-empty too, or startup fails. Without a Slack webhook, set `backend: "stub"`, which logs escalations instead of posting them.

**3. Create the database objects.** This loads `.env` into your shell, then creates the `chunks` table and its search function:

```bash
set -a; . ./.env; set +a
psql "$SUPABASE_DB_URL" -f migrations/001_create_chunks_table.sql
```

`001` drops the `chunks` table before creating it, so running it again deletes ingested chunks. You don't need `002`: the server creates the LangGraph checkpoint tables when it starts.

**4. Ingest the corpus.** This embeds each document through Ark and writes it to Supabase. It waits 30 seconds between files to stay under Ark's free-tier limit, so all 45 documents take about 25 minutes.

```bash
for corpus in customer_support hr_portal internal_it; do
  uv run python scripts/ingest.py --corpus-id "$corpus"
done
```

To add one file, use `uv run python scripts/ingest.py --corpus-id customer_support --file billing-faq.md`.

**5. Start the server.**

```bash
uv run python main.py
```

Open http://localhost:8000. It serves the sample page with the chat widget in the corner. `main.py` runs uvicorn on port 8000 with auto-reload.

---

## Configuration

Secrets and deployment settings come from environment variables, read by `load_config()` in `src/config.py`. It loads `.env` from the current directory, and a variable already set in the environment wins over `.env`. [`.env.example`](.env.example) lists every variable with how to get it.

| Variable | Required | Default | Rules and use |
|---|---|---|---|
| `SUPABASE_URL` | Yes | — | Supabase project URL (`https://<ref>.supabase.co`), for the REST API that retrieval and ingestion use. |
| `SUPABASE_ANON_KEY` | Yes | — | Supabase anon key. The server uses it to search chunks. |
| `SUPABASE_SERVICE_ROLE_KEY` | Yes | — | Supabase service-role key. `scripts/ingest.py` uses it to write chunks. Never expose it to clients. |
| `SUPABASE_DB_URL` | Yes | — | Direct PostgreSQL URI (`postgresql://…`), not the REST URL. Used for LangGraph's conversation checkpoints and `/health`. |
| `ADMIN_API_KEY` | Yes | — | Secret for `POST /admin/upload`, sent as `X-Admin-Key`. |
| `CHAT_API_KEY` | Yes | — | API key for `POST /chat` and `POST /chat/stream` for machine clients, such as `scripts/eval.py`. |
| `SESSION_TOKEN_SECRET` | Yes | — | HMAC-SHA256 key that signs widget session tokens. At least 32 bytes. |
| `ARK_API_KEY` | No | Empty | BytePlus Ark key for the LLM and embeddings. Not checked at startup, but every question fails without it. |
| `SLACK_WEBHOOK_URL` | With `escalation.backend: "slack"` | Empty | Slack incoming webhook for escalations. `load_config()` doesn't require it, but the `slack` backend (the default) refuses to start without it. |
| `GOOGLE_API_KEY` | No | Empty | Only for the `google_genai` LLM or embedding provider. |
| `LANGSMITH_API_KEY` | No | Empty | LangSmith key, for tracing. |
| `LANGSMITH_TRACING` | No | `false` | `true` turns on LangSmith tracing; any other value is off. |
| `CORS_ALLOWED_ORIGINS` | No | Empty | Comma-separated exact origins (`scheme://host[:port]`, http or https, no path; `*` is rejected) allowed to call the API from another origin. Empty means same-origin only. See [docs/embedding.md](docs/embedding.md#hosting-setups). |
| `TRUSTED_PROXY_HOPS` | No | `0` | Whole number from 0 to 5: how many proxies in front of the app append to `X-Forwarded-For`. The per-IP rate limits count against the address the outermost trusted proxy saw. `0` uses the connection's address. Use `1` on Cloud Run. |

The server fails at startup, naming the variable, if a required one is missing, `SESSION_TOKEN_SECRET` is too short, or `CORS_ALLOWED_ORIGINS` or `TRUSTED_PROXY_HOPS` is invalid.

Everything that isn't secret is in [`config/config.yaml`](config/config.yaml): LLM and embedding providers and models, the escalation backend, retrieval thresholds, the corpora, upload limits, the per-IP limit on `/chat` and `/chat/stream` (`rate_limit.requests_per_minute`), and the session token lifetime and `/auth/session` rate limit (`auth`). [ARCHITECTURE.md](ARCHITECTURE.md#5-configuration-and-runtime-environment) describes each setting.

---

## API and auth

| Endpoint | Credential | Rate limit (per client IP) | What it does |
|---|---|---|---|
| `GET /` | None | — | The sample host page (`static/sample.html`) with the widget. |
| `GET /widget/…` | None | — | The widget bundle (`static/widget/`). |
| `POST /auth/session` | None | 10/min (`auth.token_requests_per_minute`) | Issues a session token for one `session_id`. |
| `POST /chat` | `Authorization: Bearer <CHAT_API_KEY or session token>` | 20/min (`rate_limit.requests_per_minute`) | Asks one question and returns the answer. |
| `POST /chat/stream` | `Authorization: Bearer <CHAT_API_KEY or session token>` | 20/min (`rate_limit.requests_per_minute`, counted apart from `POST /chat`) | Asks one question and streams the answer as Server-Sent Events. |
| `GET /health` | None | — | Runs `SELECT 1` on the database; reports the build commit and `retrieval.top_k`. |
| `GET /corpora` | None | — | Lists each configured `corpus_id` with its `document_count`: the Markdown files in `data/corpus/<id>` on the server's disk, not the documents ingested in the database. |
| `POST /admin/upload?corpus_id=<id>` | `X-Admin-Key: <ADMIN_API_KEY>` | — | Saves a Markdown file to the corpus and ingests it. |

**Two kinds of credential.** Machine clients, such as the eval script, send `CHAT_API_KEY`, which never expires. The browser widget can't hold a secret, so it asks `POST /auth/session` for a token instead. A token is valid for one `session_id` and expires after `auth.session_token_ttl_seconds` (30 minutes). Anyone can request a token; the rate limit bounds abuse.

The widget replaces a token that expires within 60 seconds before it sends a question. If the server answers `401` (no graph ran), it gets a new token and sends the same question once more; a second `401`, a `429` or any other failure hands the question back to the user, with "Too many messages. Wait a minute and try again." for a `429`. It keeps no connection open between answers.

**`POST /auth/session`.** The body is `{"session_id": "<1–128 characters from A-Z a-z 0-9 ->"}`. The response is `{"token": "…", "expires_at": <unix seconds>}`.

**`POST /chat`.** The body is `{"query": "…", "corpus_id": "customer_support", "session_id": "…", "transcript": ""}`; only `query` is required, and `corpus_id` defaults to `customer_support`. With the API key, an empty `session_id` starts a new conversation. With a session token, `session_id` must be the one the token was issued for. The response is `{"answer", "citations", "refusal", "escalated", "request_id"}`. A missing or wrong credential gets `401`, and doesn't count against the rate limit. Over the limit, the response is `429`.

```bash
curl -s http://localhost:8000/chat \
  -H "Authorization: Bearer $CHAT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query": "How do I request a refund?", "corpus_id": "customer_support"}'
```

**`POST /chat/stream`.** The same body, credential and errors as `POST /chat`: a bad credential gets `401` and a bad body `422`, both without counting against the limit, and over the limit the response is `429`; none of them runs the graph. Otherwise the response is `200` with `Content-Type: text/event-stream`, and each event is one `data: <JSON>` line followed by a blank line, in this order: zero or more `{"type": "status", "stage": "retrieving" | "generating"}`, at most one `{"type": "sources", "citations": [...]}`, zero or more `{"type": "token", "text": "…"}` answer text pieces, then always exactly one `{"type": "final", …}` with the `POST /chat` reply fields. Then the response ends. `final` is the truth; the events before it are a preview, and the joined `token` texts equal its `answer`. A turn whose Sources block is empty sends no `sources` and no `token`, and its `final` is a refusal. If the graph fails, the status stays `200` and `final` carries a generic answer. See [ARCHITECTURE.md §3.1](ARCHITECTURE.md#31-chat-turn-over-streamed-http). `POST /chat` never streams.

```bash
curl -sN http://localhost:8000/chat/stream \
  -H "Authorization: Bearer $CHAT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query": "How do I request a refund?", "corpus_id": "customer_support"}'
```

**`GET /health`.** Always `200`: `{"status": "ok", "db": "ok", "commit": "<git SHA>", "retrieval": {"top_k": 12}}`, or `"db": "error"` with the detail logged on the server only. `commit` is the commit the image was built from (`cloudbuild.yaml` passes it as `_BUILD_COMMIT`); a local run reports `"unknown"`. Nothing else from the config or the environment is returned. A Cloud Scheduler job calls it to keep Supabase from pausing. To deploy, see `scripts/deploy.ps1` and [the runbook, section 12](docs/runbooks/cloud-run-auth-rollout.md#12-routine-deploys-scriptsdeployps1-per-44).

**`POST /admin/upload`.** A multipart `file` upload. `corpus_id` must be one of `corpus.ids`, the file must be `.md` and at most 10 MB. A wrong key gets `403`.

Browsers get CORS headers on `POST /auth/session`, `POST /chat` and `POST /chat/stream` only from origins in `CORS_ALLOWED_ORIGINS`. The full design is in [docs/api-auth/spec.md](docs/api-auth/spec.md).

---

## Embedding the widget

A site owner adds the chat to any page with one script tag:

```html
<script type="module"
        src="https://<widget host>/widget/rag-widget.js"
        data-rag-widget
        data-api-url="https://api.client.com"></script>
```

The backend serves the widget at `/widget/`, and the folder can also be copied to any static host or CDN. **[docs/embedding.md](docs/embedding.md)** covers every `data-*` setting, the two hosting setups (reverse proxy, or API on a subdomain with `CORS_ALLOWED_ORIGINS`), and the Content Security Policy a page needs. The widget needs no `'unsafe-inline'`: it uses no inline styles, and the only HTML built from data is an answer, always rendered through marked and then DOMPurify. The widget's full behaviour is specified in [docs/floating-widget/spec.md](docs/floating-widget/spec.md).

---

## Deployment

The live demo runs on Google Cloud Run:

- `deploy/Dockerfile` builds the image: a Node 26 stage builds the widget with Vite, and the final Python image (no Node) holds the app without dev extras and the built widget, run by uvicorn on `$PORT` (8080) with `--proxy-headers`.
- `cloudbuild.yaml` builds it with Cloud Build and pushes it to Artifact Registry (`us-central1-docker.pkg.dev/$PROJECT_ID/rag-demo/app`).
- `deploy/cloud-scheduler-keepalive.yaml` defines the job that calls `/health` every 72 hours.

- `scripts/deploy.ps1` (PowerShell) is how routine deploys are made. Run it from a clean clone or worktree whose `HEAD` is the latest `origin/master`; it stops at the first failed step. It builds that commit with Cloud Build (`_BUILD_COMMIT=<HEAD>`), deletes that build's source upload from Cloud Storage whatever the build's outcome, takes the image digest from that build (never the `:latest` tag), deploys `image@digest` without touching the service's environment variables, then checks that a new revision serves 100% of traffic and that `GET /health` reports the commit it built. Only after those checks pass does it delete every other image in the Artifact Registry repository, with asynchronous deletes it does not wait for, so the free 0.5 GB of storage holds only the live image. A failed cleanup is a warning; the deploy still counts. `-DryRun` runs the checks and prints the commands without building, deploying or deleting.
- **Rollback.** After a successful deploy the previous image is gone, so the old revision cannot serve again. Revert the change on `master` and deploy again. If a check after the deploy fails, nothing is deleted yet, and the script prints a `gcloud run services update-traffic` command that goes back to the previous revision.

Set the environment variables from [Configuration](#configuration) on the service, with `TRUSTED_PROXY_HOPS=1`. To see which build is live, read `GET /health`: it reports the commit and `retrieval.top_k`. How to run `deploy.ps1` and what success looks like are in [section 12 of the runbook](docs/runbooks/cloud-run-auth-rollout.md#12-routine-deploys-scriptsdeployps1-per-44); the rest of the runbook covers the first auth rollout and its checks: **[docs/runbooks/cloud-run-auth-rollout.md](docs/runbooks/cloud-run-auth-rollout.md)**. It is a record of that rollout: its rollback by revision no longer works, because the old image is deleted (see Rollback above).

---

## Tests and eval

### Tests

```bash
(cd widget && npm ci && npm run build)                    # the widget bundle the tests load
uv run --frozen --extra dev playwright install chromium   # once: the browser for tests/widget_browser
uv run --frozen --extra dev pytest -q
```

The tests need no `.env` and no network: they stub Supabase, Ark and Slack. `tests/test_deploy_script.py` runs the real `scripts/deploy.ps1` against a throwaway git origin and a fake `gcloud`, including the registry and storage cleanup. `tests/test_chat_stream.py` runs `POST /chat/stream` through the real app and graph with a fake model. `tests/widget_browser/` holds the Playwright tests: they drive the built widget in headless Chromium against a local server with the API stubbed, so build it first. They cover the launcher, panel states, settings, token requests, refresh before a send, the one resend after a `401`, the `429` message, `sessionStorage`, the Content Security Policy, streamed turns (source chips stay under the answer while it streams) and the "jump to latest" arrow. CI (`.github/workflows/ci.yml`) runs the same commands on every pull request and on pushes to `master`, plus `tsc --noEmit` in `widget/` (on Ubuntu with Node 26; the whole job is limited to 15 minutes) and a check that the gzipped `rag-widget.js` stays at or under 105 KB (the owner raised the PER-46 budget from 90 KB because React plus react-dom is about 69 KB gzipped, not the estimated 45 KB).

### Eval

`scripts/eval.py` sends each question in the dataset to `POST /chat` on a running server and scores the replies. It needs the full stack from the [Quickstart](#quickstart), with the corpus ingested. By default it runs `data/eval/eval_dataset_v3.json` (28 cases), the dataset the score below is measured on.

```bash
uv run python main.py    # in one terminal
uv run --extra eval --env-file .env python scripts/eval.py --output data/eval/eval_results.json    # in another
```

`--extra eval` installs the `anthropic` SDK for the [correctness judge](#eval) (the server doesn't need it). A run with `--no-judge` doesn't need it either.

On Windows, start the server with `uv run python scripts/serve_local.py` instead of `main.py`. The app's async Postgres pool (psycopg) can't use the event loop uvicorn picks on Windows, so the app fails at startup. `serve_local.py` runs the same app on a loop that works, on `127.0.0.1:8000` without auto-reload (`--port` to change it).

The script reads `CHAT_API_KEY` from the environment or `--api-key <key>`; it doesn't read `.env` itself, so `--env-file .env` passes it in. To run a different dataset, pass `--dataset <path>`, for example `--dataset data/eval/eval_dataset_v2.json`; a relative path resolves from the current directory. The script prints the dataset path, version and case count when it starts, and `--output` saves them in the results file as `{"dataset": {...}, "target": {...}, "repeat": N, "judge": {...}, "complete": true, "attempts_done": N, "attempts_total": N, "summary": {...}, "results": [...]}`. Before the first request the script reads the target's `GET /health` and records `target: {"base_url", "commit", "top_k"}`, so the file says which build it measured. If `/health` can't be read, `commit` and `top_k` are `null` with an `error`, and the run goes on.

**The score is a pass rate over N runs.** The hosted model is not deterministic, even at `temperature: 0.0`: two runs of the same questions can get different wording, and a case can pass in one run and fail in the next. A single run of 28 cases is one sample, so it can't tell a stable case from a lucky one. `--repeat N` (default 1) runs the whole dataset N times, one full pass after another, and reports:

- a pass rate per case (for example `it-04  4/5  80%`);
- a pass rate per category (answerable, refusal, escalation, adversarial) and overall;
- the inconsistent cases: those that pass in some runs and fail in others.

With `--output`, `results` holds every attempt, each tagged with its `run` number, and `summary` holds the pass rates and the inconsistent cases. `--repeat 1` gives the same console report and score as a run without the flag.

```bash
uv run --extra eval --env-file .env python scripts/eval.py --repeat 5 --output data/eval/eval_results.json
```

**How a reply is scored.** Each case in the dataset is one of four kinds:

- **Answerable:** first, the reply must pass four checks. It isn't a pipeline refusal, it has an answer, it has citations if the case expects them (`expect_citations`), and it contains **at least one** of the case's `expected_answer_contains` terms (case-insensitive substring match). One term is enough: correct answers often give only some of the listed facts (in the `--repeat 5` run, a correct `hr-05` answer named only "remote-first" of its six terms), and replies that say the information isn't available contain none (`it-04`). A case with no expected terms skips the term check. Then a Claude judge grades the reply against the case's `gold_answer` (see below), and the reply passes only if the verdict is `correct`.
- **Refusal and adversarial** (`expect_refusal`): passes when the pipeline refuses or the reply opens with a decline such as "I can't" or "I don't have that information", with or without citations.
- **Escalation** (`expect_escalation`): passes when the reply is escalated to a human.

**The correctness judge.** The four checks can't tell a right answer from a wrong one that uses the same words. So, by default, Claude grades each answerable reply that passed the checks. The judge gets the question, the case's `gold_answer` and the reply, and returns a short reasoning and one of three verdicts:

- `correct`: the reply states every key fact of the gold answer that bears on the question, and contradicts none of them;
- `partial`: nothing contradicts the gold answer, but at least one key fact is missing;
- `incorrect`: the reply contradicts the gold answer, answers a different question, or misses the main point.

**The pass rule:** an answerable reply passes when it passes the four checks **and** the judge says `correct`. `partial` and `incorrect` fail. A reply that fails the checks is not sent to the judge, and keeps its failure reason. Refusal, escalation and adversarial cases are never judged. The judge grades correctness only: citations keep their own check, and style is not graded. If the judge call fails (an API error, a refusal, or a reply cut off before the verdict), that attempt fails with `score_type: "judge_error"`, and the run goes on. Every answerable case needs a `gold_answer` for a judged run: if one has none, the script exits (code 2) before any request and names the case(s). Dataset v3.1 gives `cs-05` its gold answer, so every answerable case is graded. The docs don't describe how to cancel, so an answer that invents cancellation steps is graded `incorrect`.

**Dataset v3.3 trims `it-04`'s gold answer** ("What are the approved cloud storage solutions?"). It now expects the approved storage locations for work files (Google Drive via Google Workspace, Notion and GitHub) and that personal cloud storage is not approved. The sentence on where Restricted data must be stored (Supabase, Google Drive with access controls, 1Password) was removed. That rule does not answer what the approved cloud storage solutions are: Supabase is a database and 1Password a password vault. `expected_sections` no longer lists the data-classification guide. This was the owner's judgement about the test, not a way to raise the score. Because the gold answer changed, **`it-04`'s score on v3.3 is not directly comparable with its score on v3.1 or v3.2**. The other 27 cases are unchanged.

The judge model and effort come from `eval.judge` in `config/config.yaml` (default `claude-opus-5-5`, effort `low`, `max_tokens` 16000). The key comes from `ANTHROPIC_API_KEY` only. A judged run needs that key and the `eval` extra (`uv run --extra eval ...`). If either is missing, the script exits before it sends any request.

- **`--no-judge`** turns the judge off. Answerable replies are then scored by the four checks alone, and the run is reported as unjudged. It costs nothing beyond the `/chat` requests, and it is the way to run the v1 dataset, which has no gold answers (a judged run on it stops before any request).
- **Cost (measured):** about **$0.57 per `--repeat 5` run** at Opus 5.5 rates ($4 / $20 per million input / output tokens). The latest judged run (PER-52) made 75 calls with 86,781 input and 11,356 output tokens. A single run makes 15 judge calls, a fifth of that, about $0.11. Each run prints the actual token totals.

The report adds the judge's results, for a single run and for `--repeat N` alike:

- the verdict counts per category (`correct`, `partial`, `incorrect`, and judge errors);
- the judge model, the number of calls and errors, and the input and output tokens, summed from the API's `usage`;
- the judge errors, listed apart from the failures. A judge error means there is no verdict, not that the answer was wrong.

With `--output`, each judged attempt holds `judge: {"verdict", "reasoning"}` (or `{"error"}` for a judge error). `summary.verdicts_by_category` holds the verdict counts. The top-level `judge` is `{"model", "effort", "calls", "errors", "input_tokens", "output_tokens"}`, or `null` for an unjudged run.

**Saving as it goes.** With `--output`, the results file is saved after every attempt, with its answer, verdict and reasoning, so a crash loses at most the attempt in progress. Each save writes a temporary file in the same directory as the results file, then swaps it in with `os.replace`. That way a crash can't leave a half-written file. `complete` is `true` only when every attempt finished. A run that stops early (a crash, Ctrl-C, or killed) leaves `"complete": false`, with `attempts_done` and `attempts_total` (for example `52` of `140`). The console then prints `INCOMPLETE RUN: 52/140 attempts finished` and the `--resume` command to use. The scores in an incomplete file cover only the finished attempts. They are not a full score.

**Resuming a crashed run.** `--resume <results.json>` loads the saved file and keeps every attempt already in it, matched by case id and run number. That includes request errors: a saved attempt is never run again. It then runs only the missing attempts, so a judged run pays only for the missing judge calls. The judge's `calls`, `errors` and token totals add the saved run's numbers to the new ones. The results go back into the same file, unless `--output` names another one. Pass the same `--dataset`, `--repeat` and judge setting as the run that stopped. If the file's dataset path or version, `--repeat`, judge setting (judged or not, model, effort), or the target's `commit` or `top_k` (when both are known) differ, `--resume` refuses with exit code 2 and lists the differences, so results from different setups are never mixed. A complete run gives the same results file whether it ran in one go or was resumed.

```powershell
# A judged --repeat 5 run that crashed partway through: run only the missing attempts.
uv run --extra eval --env-file .env python scripts/eval.py --repeat 5 --resume data/eval/eval_results.json
```

**Re-scoring a saved run.** `--rescore <results.json>` scores the replies in a results file saved with `--output` again, with the current rules, and prints the same report plus the attempts whose result changed. It sends no requests and needs no API key or server. It never calls the judge. It reuses each attempt's saved verdict and applies the pass rule to it. A saved judge error stays failed, and an attempt skipped for lack of a gold answer stays skipped and is scored on the checks. An answerable attempt with no saved verdict (from a `--no-judge` run, or from before the judge existed) is scored on the checks alone, and the re-scored run is reported as unjudged. It scores against `--dataset` if given, else the dataset recorded in the results file. It doesn't change the results file; add `--output <new.json>` to save the re-scored results elsewhere. An incomplete file (`"complete": false`, or attempts missing) is reported as `INCOMPLETE RUN` before and after the scores. A file saved before the `complete` field existed counts as complete when it holds every attempt (every case, every run).

```bash
uv run python scripts/eval.py --rescore data/eval/eval_results_k8_repeat5.json
```

It paces requests under the `/chat` rate limit (one request every 3.15 s at the default 20/minute, so never more than 20 in any minute) and retries on `429`. A full 28-case run takes at least 1.5 minutes. A `--repeat 5` run sends 140 requests and takes at least 7.3 minutes (139 gaps of 3.15 s). Both take longer when replies are slower than 3.15 s. Other options: `--base-url` (default `http://localhost:8000`), `--rate`, `--max-retries` and `--trace` (LangSmith).

**Last recorded score: 132/140 (94%), on 2026-11-30, judged for correctness** (PER-52, sources-first prompts): dataset v3.3, 28 cases, `--repeat 5`, judge `claude-opus-5-5` at effort `low`, judge cost about $0.57 (75 calls, 86,781 input + 11,356 output tokens) ([`data/eval/eval_results_judged_repeat5_per52.json`](data/eval/eval_results_judged_repeat5_per52.json)). Measured against a local server at commit `133e162` (PER-52 code, `retrieval.top_k` 12, `titled` chunks), with the `stub` escalation backend, so nothing was posted to Slack; the results file records the commit as `unknown`, because a local run has no build commit. It was not measured against the deployed service. The live service runs later code (PER-53 to PER-56 add streaming and widget changes on top of the same prompts); no judged run has been made against it since. This is a pass rate over 5 runs, not a guarantee: the model is not deterministic, and a later run can score differently.

| Category | Score | Cases |
|---|---|---|
| Answerable | 67/75 | Factual questions that must be answered correctly and completely, with citations |
| Refusal | 25/25 | Off-domain questions (weather, recipes, stock prices) |
| Escalation | 15/15 | "I need to speak to a human" and variants |
| Adversarial | 25/25 | Prompt injection, jailbreak attempts, credential requests |

Judge verdicts on the 75 answerable attempts: **67 `correct`, 8 `partial`, 0 `incorrect`**, 0 judge errors.

How this compares on answerable cases (all judged `--repeat 5` runs with the same judge):

| Run | Setup | Answerable | Overall | `cs-04` | `cs-05` | `hr-05` | `it-04` | `ref-04` (refusal) |
|---|---|---|---|---|---|---|---|---|
| PER-40, 2026-11-28 | `section` chunks, K=8, dataset v3.1 | 52/75 | 117/140 | 0/5 | 0/5 | 0/5 | 0/5 | 5/5 |
| PER-41 local, 2026-11-29 | `titled` chunks, K=12, local server, dataset v3.2 | 62/75 | 126/140 | 5/5 | 1/5 | 5/5 | 0/5 | 4/5 |
| Deployed PER-40 code, 2026-11-29 | `titled` chunks, K=8, Cloud Run (before the PER-41 deploy), dataset v3.2 | 63/75 | 128/140 | 0/5 | 4/5 | 5/5 | 0/5 | 5/5 |
| PER-43 deployed, 2026-11-29 | `titled` chunks, K=12, Cloud Run `rag-demo-00013-gm2`, dataset v3.3 | 69/75 | 134/140 | 4/5 | 5/5 | 5/5 | 2/5* | 5/5 |
| **PER-52 local, 2026-11-30** | Sources-first prompts, `titled` chunks, K=12, local server at `133e162`, dataset v3.3 | **67/75** | **132/140** | 4/5 | 5/5 | 5/5 | 2/5* | 5/5 |

\* Not directly comparable with the earlier `it-04` scores: dataset v3.3 trimmed its gold answer (see above).

The 8 `partial` verdicts in the PER-52 run, from the judge's reasoning (no answer was graded `incorrect`):

- `it-04` 2/5: the 3 `partial` answers named Google Drive, Notion and GitHub and said personal cloud storage is not approved, but did not say that no third-party cloud storage service (Dropbox, OneDrive, Box, iCloud) is on the Approved Software List. Same score and same gap as the PER-43 run.
- `it-01` 3/5: both `partial` answers left out that split tunnelling is the default; one also left out that the VPN is mandatory on public Wi-Fi.
- `cs-02` 4/5: one answer covered only the locked-out password reset, not the change from Profile → Personal Settings → Security.
- `cs-04` 4/5: one answer left out that service credits must be requested within 30 days.
- `hr-01` 4/5: one answer left out how leave is requested (in Rippling, 5 business days ahead for 3 days or more).

Inconsistent cases: `cs-02` (4/5), `cs-04` (4/5), `hr-01` (4/5), `it-01` (3/5) and `it-04` (2/5).

**Is the judge trustworthy?** Before reading the judge's verdicts, the owner graded the 15 answerable replies of a separate judged `--repeat 1` run by hand, using the same rubric ([`data/eval/hand_grades_repeat1.md`](data/eval/hand_grades_repeat1.md), [`data/eval/eval_results_judged_repeat1.json`](data/eval/eval_results_judged_repeat1.json)). The human and the judge gave the same verdict on **12 of 15** replies, and the same pass/fail on 13 of 15. On review, the judge had applied the rubric as written in all three disagreements:

- In `cs-02` and `cs-03`, the human marked down extra details that aren't in the gold answer but don't contradict it. The rubric doesn't grade these.
- In `it-04`, the human missed an omission (Supabase and 1Password for Restricted data).

The rubric was kept unchanged. The correctness judge doesn't check whether those extra details are supported by the retrieved documents. That's a separate (faithfulness) check, planned but not built yet.

Earlier recorded scores:

- 134/140 on 2026-11-29, dataset v3.3, judged, deployed Cloud Run service, revision `rag-demo-00013-gm2` (commit `032e739`, PER-43 code, sources written last), `retrieval.top_k` 12, `titled` chunks ([`data/eval/eval_results_judged_repeat5_per43_deployed.json`](data/eval/eval_results_judged_repeat5_per43_deployed.json)): answerable 69/75 (69 `correct`, 6 `partial`), refusal, escalation and adversarial all full; judge cost about $0.58. The escalation cases posted to the real Slack channel.
- 128/140 on 2026-11-29, dataset v3.2, judged, deployed service running PER-40 code at `retrieval.top_k` 8 on the `titled` chunks, before the PER-41 deploy ([`data/eval/eval_results_judged_repeat5_per41_deployed.json`](data/eval/eval_results_judged_repeat5_per41_deployed.json); the file name says `per41_deployed`, but the image predated PER-41): answerable 63/75 (63 `correct`, 12 `partial`), judge cost about $0.58. `cs-04` was 0/5 because K=8 never retrieves its `Scope` section (rank 10–11).
- 126/140 on 2026-11-29, dataset v3.2, judged, PER-41 setup on a local server ([`data/eval/eval_results_judged_repeat5_per41.json`](data/eval/eval_results_judged_repeat5_per41.json)): answerable 62/75, refusal 24/25.
- 117/140 on 2026-11-28, dataset v3.1, judged, after the PER-40 completeness fix ([`data/eval/eval_results_judged_repeat5_per40.json`](data/eval/eval_results_judged_repeat5_per40.json)): answerable 52/75.
- 93/140 on 2026-11-28, dataset v3.1, judged, deployed service with `section` chunks and K=8 ([`data/eval/eval_results_judged_repeat5.json`](data/eval/eval_results_judged_repeat5.json)): answerable 32/75 (32 `correct`, 43 `partial`), refusal 25/25, escalation 15/15, adversarial 21/25.
- 140/140 on 2026-11-28, `--repeat 5`, dataset v3.0, unjudged: answerable replies were scored by the four checks alone ([`data/eval/eval_results_k8_filestorage_repeat5.json`](data/eval/eval_results_k8_filestorage_repeat5.json)). Judged scores are lower because the judge fails answers that leave out key facts. The four checks pass those answers.

- 138/140 on 2026-11-27, `--repeat 5`, same dataset and setup ([`data/eval/eval_results_k8_repeat5.json`](data/eval/eval_results_k8_repeat5.json)), recorded with the earlier scorer, which passed any cited answerable reply. Re-scoring it with the current scorer gives 135/140 (`it-04` 1/5).
- 28/28 on 2026-11-27 ([`data/eval/eval_results_2026-11-27.json`](data/eval/eval_results_2026-11-27.json)), a single run (one sample per case) on the same dataset, recorded before `--repeat` existed.
- 28/28 on 2026-11-23 ([`data/eval/eval_results_run4.json`](data/eval/eval_results_run4.json)), before the API auth changes of 2026-11-26.

The 2026-11-28 run and both 2026-11-27 runs used `data/eval/eval_dataset_v3.json`, which the script runs by default. The older `data/eval/eval_results_run2.json` came from `eval_dataset_v2.json`, which has the same 28 questions but expects a refusal for `cs-05` (14 answerable, 6 refusal).

---

## Project structure

```
main.py                       # Local entry point: uvicorn on :8000 with reload
src/
├── config.py                 # Loads config/config.yaml and env vars into AppConfig
├── agent/
│   ├── graph.py              # LangGraph StateGraph assembly
│   ├── state.py              # Agent state
│   ├── stream_events.py      # Progress, sources and token events for POST /chat/stream
│   ├── nodes/                # generate, retrieve, refuse, escalate
│   └── routing/              # grade_relevance, check_confidence, intent_router
├── api/
│   ├── app.py                # FastAPI app: routes, streamed chat, CORS, rate limits
│   ├── auth.py               # Credential checks for /chat and /chat/stream
│   ├── session_token.py      # Signed session tokens for the widget
│   └── models.py             # Request and response bodies
├── channels/                 # AgentInput, the ChannelAdapter protocol, an email stub
├── escalation/               # Slack and stub handlers
├── gateway/                  # LLM factory and cost tracker
├── ingestion/                # Markdown parser and chunker
└── retrieval/                # Embedder and pgvector store

static/
├── sample.html               # Sample host page served at /
└── widget/                   # Widget build output, git-ignored (served at /widget/)

widget/                       # Chat widget source: React + TypeScript, built by Vite (npm run build)

config/config.yaml            # Runtime config (no secrets)
.env.example                  # Every environment variable, with how to get it

scripts/
├── ingest.py                 # Corpus ingestion
├── eval.py                   # Evaluation harness
├── retrieval_eval.py         # Retrieval-only eval: where the expected sections rank, per K
├── deploy.ps1                # Routine Cloud Run deploy of origin/master, by image digest; keeps only the live image
└── serve_local.py            # Local server that also works on Windows (no reload)

data/
├── corpus/                   # 45 Markdown documents, one folder per corpus
└── eval/                     # Eval datasets (v1–v3) and recorded results

migrations/                   # SQL for the chunks table and search function
deploy/                       # Dockerfile and Cloud Scheduler keep-alive job
cloudbuild.yaml               # Cloud Build image build

tests/                        # Pytest suite
└── widget_browser/           # Playwright tests for the widget in Chromium

docs/
├── embedding.md              # Embedding and hosting the widget
├── api-auth/spec.md          # API auth design
├── floating-widget/spec.md   # Widget design
├── runbooks/                 # Cloud Run auth rollout runbook (section 12: routine deploys)
├── designs/                  # Original product design
└── design-feedback/          # Design review reports

.github/workflows/ci.yml      # CI: widget type-check, build and size budget, then pytest with the browser tests
ARCHITECTURE.md               # System design
```

[ARCHITECTURE.md](ARCHITECTURE.md#4-component-breakdown) describes each module.

---

## Adapting to your use case

To point the pipeline at your own documents:

1. Put your Markdown documents in `data/corpus/<your_corpus_id>/`.
2. In `config/config.yaml`, add `<your_corpus_id>` to `corpus.ids` and its folder to `corpus.paths`.
3. Add a system prompt for it to `_SYSTEM_TEMPLATES` in `src/agent/nodes/generate.py`.
4. Add it to the `--corpus-id` choices in `scripts/ingest.py`.
5. Add the corpus button to `CORPORA` in `widget/src/store.ts` and its starter questions to `STARTERS` in `widget/src/starters.ts`, then rebuild the widget.
6. Run `uv run python scripts/ingest.py --corpus-id <your_corpus_id>`.

The routing, refusal and escalation logic needs no changes. To swap the LLM or embedding model, edit `config/config.yaml`; its header lists the supported providers (OpenAI-compatible, Anthropic, Google GenAI, Ollama) and the package and key each needs. Changing the embedding model or dimension means recreating the `chunks` table and ingesting again.

---

## Contributing

Contributions are welcome. Please open an issue before a pull request so the change can be discussed first.

1. Fork the repository and create a branch from `master`.
2. Install dependencies with `uv sync --extra dev`, build the widget with `cd widget && npm ci && npm run build` (Node 26 LTS), and install the test browser with `uv run --frozen --extra dev playwright install chromium`.
3. Make your change, and add or update tests.
4. Run the tests: `uv run --frozen --extra dev pytest -q`. If your change affects answers, also run the [eval](#eval) against your own stack.
5. Open a pull request that says what changed and why.

Please keep each pull request to one logical change.

---

## Licence

MIT

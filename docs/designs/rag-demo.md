# RAG Customer Support Demo

*   **Author:** Michael Massicks
*   **Status:** Proposed
*   **Date:** 2026-11-21

--------------------------------------------------------------------------------

## Overview

This project is a portfolio demonstration for Upwork. It shows how a small company can deploy an AI-powered support agent that answers questions from their own documents, cites its sources, refuses to guess when it does not know, and hands off to a human with the full conversation attached when needed.

The demo runs live at a public URL on Google Cloud Run. A two-minute Loom video walks through the full flow. Everything — the knowledge base documents, the evaluation dataset, the scoring script, and the deployment configuration — is in a public GitHub repository so buyers can inspect it.

The agent is built to be swapped. Each component (the language model, the embedding model, the vector store, the escalation destination) is behind a named factory function and a configuration file. A buyer can point the system at their own documents and their own provider in two file changes.

A vertical switcher in the chat widget lets a buyer see the same agent working across three different document sets without reloading or rebuilding anything: Customer Support, HR Portal, and Internal IT. Each corpus is 15 synthetic documents. The underlying graph does not change.

---

## The Problem

Small SaaS companies spend staff time answering the same support questions repeatedly. Outside business hours, customers get no response. Generic chatbots hallucinate answers or ignore the company's actual policies.

A support agent that retrieves answers directly from the company's own documents removes this problem. If the answer is in the documents, the agent returns it with a citation. If it is not, the agent says so and offers a human. If the customer needs personal help, the agent routes to a person with the conversation attached. No guessing.

This demo makes that pattern concrete and measurable. It shows the architecture, the failure modes, and the eval score in a form a buyer can read and reproduce.

---

## Goals

*   Show a web chat widget that answers support questions from product documents with inline source citations (document title and section shown below each answer).
*   Demonstrate a clean refusal path: the agent says it does not have a confident answer and offers to connect the customer with a human, rather than guessing.
*   Demonstrate escalation to a real Slack channel with the full conversation transcript, escalation reason, and detected intent attached.
*   Let a buyer switch between three document corpora (Customer Support / HR Portal / Internal IT) using a toggle in the widget header, with no code changes.
*   Publish a measured eval score: ragas faithfulness and answer relevancy for answerable questions, plus binary refusal accuracy, escalation accuracy, and citation precision, over a 25–30 question combined dataset.
*   Deploy to GCP Cloud Run (free tier) with a stable public URL and a Cloud Scheduler keep-alive job that prevents the Supabase database from pausing.
*   Put everything in a public GitHub repository: documents, eval dataset, scoring script, Dockerfile, and deployment notes.

---

## Non-Goals

*   Real email ingestion. Email input is simulated in the Loom video by injecting a message directly into the agent API. No IMAP, SMTP, or email provider is wired up.
*   Zendesk or ticketing integration. This is documented in the README as a one-node swap; it is not built.
*   Validated multilingual support. The underlying components — Google `text-embedding-004` and the chosen LLMs — are multilingual-capable. If a client uploads documents in Spanish and their users type in Spanish, retrieval and generation will work without code changes. However, this demo uses English-only synthetic documents and an English-only eval dataset, so multilingual behavior is not tested or scored here. A client deploying in a non-English language should validate retrieval quality for their specific language before going live.
*   Account lookups or live customer data. The agent cannot see any external system; account-specific questions trigger the escalation path.
*   Model training or fine-tuning. The agent uses off-the-shelf models with no parameter updates.
*   Production-grade abuse protection. A basic per-IP rate limiter is included as FastAPI middleware; it is not a WAF or a threat model.
*   Real-time collaborative admin UI. Document updates go through the ingestion script; there is no browser-based knowledge base editor.

---

## Open Questions

None. All design decisions were resolved during the brainstorm phase. See `concepts_brief.md` for the full decision log.

---

## Critical User Journeys (CUJs)

### CUJ 1: Customer asks an answerable question

*   **Given**: The customer has the web chat widget open. The active corpus is Customer Support. The answer exists in one of the 15 documents.
*   **When**: The customer types a question such as "How long do withdrawals take?"
*   **Then**: The agent retrieves the relevant chunk, generates an answer grounded in that chunk, and displays the answer with the document title and section heading shown inline below the response. The LangSmith trace records the retrieved chunks, similarity scores, and the model used.

### CUJ 2: Customer asks a question outside the knowledge base

*   **Given**: The customer has the web chat widget open. No retrieved chunk has a similarity score above the confidence threshold.
*   **When**: The customer types a question the documents do not cover, such as "What are tonight's odds?"
*   **Then**: The agent returns a refusal message ("I don't have a confident answer for that — here's how to reach a human.") and offers a link or button to escalate. No invented answer is returned.

### CUJ 3: Customer escalates

*   **Given**: The customer has the web chat widget open and has clicked the escalation offer shown in a refusal response.
*   **When**: The escalation node fires.
*   **Then**: The agent sends a Slack message to the demo workspace containing: a one-sentence summary, the full conversation transcript, the detected intent, and a timestamp. The widget displays a confirmation ("Your request has been escalated — a support agent will follow up."). A public join link in the README and widget footer lets a buyer open the demo Slack workspace and see the message arrive in real time.

### CUJ 4: Buyer switches vertical

*   **Given**: A buyer has the web chat widget open and is evaluating the demo.
*   **When**: The buyer clicks a different option in the vertical switcher (e.g., switches from Customer Support to HR Portal).
*   **Then**: The active document corpus and system persona update immediately. Subsequent questions are answered from the HR corpus. The LangGraph graph is unchanged; only the corpus identifier passed to the retrieval node changes.

### CUJ 5: Buyer inspects the eval score

*   **Given**: A buyer has opened the GitHub repository.
*   **When**: The buyer reads the README or runs `python scripts/eval.py`.
*   **Then**: The script runs the 25–30 question dataset against the live agent, scores each answer using ragas (faithfulness, answer relevancy) for answerable questions and binary pass/fail for refusal, escalation, and citation cases, and prints a table of four sub-scores. The dataset file at `data/eval/eval_dataset.json` is inspectable so a buyer can read the questions and expected answers.

---

## Technical Plan (Architecture)

### System Overview

The system has four layers: a browser-based chat widget, a FastAPI server running on Cloud Run, a LangGraph agent pipeline, and a set of external services (Supabase, the LLM provider, Slack, LangSmith). All layers communicate over HTTP or WebSocket. No layer holds persistent in-memory state — session memory lives in the PostgreSQL checkpointer in Supabase.

```
┌─────────────────────────────────────────────────────────┐
│  Browser                                                │
│  HTML/JS chat widget + vertical switcher toggle         │
│  WebSocket → FastAPI /ws/{session_id}                   │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────────┐
│  FastAPI (GCP Cloud Run)                                │
│  • /ws/{session_id}   WebSocket chat endpoint           │
│  • /health            Cloud Scheduler keep-alive target │
│  • /static            Serves widget HTML/JS             │
│  Normalises each message to AgentInput, invokes graph   │
└────────────────────────┬────────────────────────────────┘
                         │
┌────────────────────────▼────────────────────────────────┐
│  LangGraph Agent                                        │
│  retrieve → grade_relevance → generate → check_confidence│
│       └─── refuse (terminal)                            │
│       └─── escalate (terminal) ──► Slack Webhook        │
│  PostgreSQL checkpointer stores state between turns     │
└──┬──────────────┬──────────────┬────────────────────────┘
   │              │              │
   ▼              ▼              ▼
Supabase       Gemini Flash   LangSmith
pgvector       (AI Studio)    tracing
+ checkpointer  or Ollama
```

### LangGraph Node Topology

Each node has one responsibility. Routing between nodes is handled by conditional edge functions, not by branching inside a node.

```mermaid
graph TD
    IN[AgentInput] --> RET[retrieve]
    RET --> GR{grade_relevance}
    GR -->|insufficient| REF[refuse — terminal]
    GR -->|sufficient| GEN[generate]
    GEN --> CC{check_confidence}
    CC -->|uncertain| REF
    CC -->|confident| OUT[return answer + citations]
```

| Node | Input state keys consumed | Output state keys written | External call |
|---|---|---|---|
| `retrieve` | `query`, `corpus_id`, `session_id` | `retrieved_chunks` | pgvector top-5 query |
| `grade_relevance` | `retrieved_chunks` | routes to `generate` or `refuse` | none |
| `generate` | `query`, `retrieved_chunks`, `transcript` | `answer`, `citations` | LLM via gateway |
| `check_confidence` | `answer`, `retrieved_chunks` | `confidence`, routes to `refuse` or return | none |
| `refuse` | — | `refusal_triggered: true`, `answer` (refusal message) | none |
| `escalate` | `transcript`, `query`, `session_id` | `escalation_flag: true` | Slack Incoming Webhook |

No node reads `channel_id` to branch on channel type. Channel adapters normalise input before the graph is invoked.

### Agent State Schema

The graph state is a `TypedDict`. All keys must be defined before any node is written. Adding or removing a key after ingestion begins invalidates LangSmith replay traces.

```python
class AgentState(TypedDict):
    query: str
    channel_id: str          # "web" | "email" (Loom simulation only)
    corpus_id: str           # "customer_support" | "hr_portal" | "internal_it"
    session_id: str          # UUID, one per browser session
    request_id: str          # UUID per chat turn; shared across LangSmith spans and Cloud Run logs
    retrieved_chunks: list[dict]  # [{text, doc_id, source_filename, section_title, similarity_score}]
    answer: str | None
    citations: list[str]     # ["Document Title — Section Name", ...]
    confidence: float        # 0.0–1.0, set by check_confidence
    refusal_triggered: bool
    escalation_flag: bool
    transcript: str          # full conversation so far, appended each turn
```

### Channel Adapter Interface

Each entry point normalises its input to `AgentInput` before invoking the graph. The graph never inspects the raw request format.

```python
@dataclass
class AgentInput:
    query: str
    session_id: str
    channel_id: str   # "web" | "email"
    corpus_id: str
    raw_transcript: str
```

For the demo, two adapters exist: `channels/web.py` (FastAPI WebSocket handler) and `channels/email.py` (a thin stub used in the Loom simulation, not deployed).

### Component Factory Pattern

All external dependencies are instantiated through four factory functions in `src/`. Each factory reads a `provider` key from the typed config dataclass. No node or adapter instantiates a provider directly.

| Factory | Config key | Local default | Demo default | Prod swap |
|---|---|---|---|---|
| `build_llm(config)` | `llm.provider` + `llm.model` | provider: `ollama`, model: `llama3.2` | provider: `google_genai`, model: `gemini-2.0-flash` | provider: `anthropic`, model: `claude-sonnet-4-5` |
| `build_embedder(config)` | `embedder.provider` | `google/text-embedding-004` | `google/text-embedding-004` | same (dimension fixed at 768; swap requires re-ingest) |
| `build_vector_store(config)` | `vector_store.provider` | `supabase` | `supabase` | `pgvector` on any Postgres |
| `build_escalation_handler(config)` | `escalation.backend` | `stub` | `slack` | `zendesk` or `email` |

A `# SWAP GUIDE` comment block in `config/config.yaml` lists every valid provider value for each key and the packages required.

### Configuration and Secrets

Runtime configuration splits into two files:

- `config/config.yaml` — behaviour settings (provider choices, retrieval top-k, confidence threshold, corpus paths). Safe to commit.
- `.env` — secrets only (API keys, Supabase URL, Slack webhook URL). Never committed. `.env.example` ships with all required variable names and placeholder values.

`src/config.py` loads both at startup into a single typed `AppConfig` dataclass. All other modules receive config by injection, never by reading environment variables directly.

### Document Corpora and Ingestion

Three corpora, 15 synthetic Markdown documents each, stored under `data/corpus/`:

| Corpus | `corpus_id` | Documents |
|---|---|---|
| Customer Support | `customer_support` | Billing FAQ, Pricing tiers, Feature reference, Onboarding guide, Troubleshooting guide, Account management, API reference summary, Status page guide, Refund policy, SLA terms, Security overview, Integration list, Release notes (current), Release notes (previous — deliberate retrieval trap), Contact and support hours |
| HR Portal | `hr_portal` | Employee handbook, Leave and absence policy, Benefits overview, Onboarding checklist, Performance review process, Remote work policy, Expense reimbursement, Code of conduct, Payroll and pay dates, Equipment and IT setup, Offboarding procedure, Training and development, Health and safety, Internal communications guide, Org chart and team directory |
| Internal IT | `internal_it` | Software access request policy, VPN setup guide, Incident escalation runbook, Password and MFA policy, Approved software list, Hardware request process, Data classification guide, Backup and recovery policy, Cloud resource provisioning, Security incident response, Onboarding IT checklist, Offboarding IT checklist, Network access policy, Acceptable use policy, Help desk SLA |

Each document is a Markdown file with YAML frontmatter:

```yaml
---
doc_id: cs-billing-faq
title: Billing FAQ
corpus: customer_support
category: billing
version: "1.2"
effective_date: "2026-10-01"
---
```

`scripts/ingest.py` splits each document by section heading (target 400–600 tokens per chunk, 50-token overlap), embeds each chunk with `text-embedding-004`, and upserts into the Supabase `chunks` table. The table schema:

```sql
CREATE TABLE chunks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id          TEXT NOT NULL,
    corpus_id       TEXT NOT NULL,
    source_filename TEXT NOT NULL,
    section_title   TEXT NOT NULL,
    chunk_index     INT NOT NULL,
    content         TEXT NOT NULL,
    embedding       vector(768) NOT NULL
);

CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX ON chunks (corpus_id);
```

The `retrieve` node filters by `corpus_id` before the vector similarity search, so corpora are isolated at query time.

### Document Upload (Local Admin Only)

A `POST /admin/upload` endpoint in the FastAPI server accepts a file and a `corpus_id` query parameter. It is protected by a single admin API key read from `.env`. This endpoint is not publicly advertised — it is not reachable from the demo widget and is omitted from the public README's usage section. It is documented in the developer section for anyone running the project locally.

The upload flow:
1. Receive file → validate extension and size (max 10MB)
2. Save to `data/corpus/{corpus_id}/{filename}`
3. Run the ingestion pipeline for that file only (parse → chunk → embed → upsert)
4. Return a JSON confirmation with the number of chunks created

On the public Cloud Run deployment, the endpoint exists but requires the admin key, which is not in the repository. Buyers cannot call it. The Loom demonstrates the upload and ingestion flow locally, showing a document being added and then a question being answered from it.

### Document Parsing

The ingestion pipeline supports Markdown files only. `MarkdownParser` splits each file at `##` headings, parses YAML frontmatter into metadata, and treats each heading + body as one section. All 45 corpus documents are Markdown.

```
File on disk (.md)
    │
    ▼
MarkdownParser
    │
    ▼
ParsedDocument(title, sections: list[tuple[str, str]], metadata: dict)
    │
    ▼
Chunker (split by section, target 2000 characters, 200-character overlap)
    │
    ▼
Embedder (text-embedding-004)
    │
    ▼
Supabase chunks table (add_documents)
```

**ParsedDocument contract:**

```python
@dataclass
class ParsedDocument:
    title: str
    corpus_id: str
    doc_id: str
    source_filename: str
    sections: list[tuple[str, str]]  # [(section_title, section_body), ...]
    metadata: dict                   # version, effective_date, category, etc.
```

`sections` is a list of `(title, body)` tuples so the Chunker can carry the section title into every chunk derived from it without re-parsing.

Additional format parsers (PDF, DOCX, XLSX) can be added as `DocumentParser` implementations in `src/ingestion/parsers/` for clients with non-Markdown corpora. They are not part of this demo's scope and their dependencies (`pymupdf`, `python-docx`, `pandas`, `openpyxl`) are not installed.

### Session Persistence

LangGraph's built-in PostgreSQL checkpointer stores graph state between turns using the same Supabase connection. The `session_id` (a UUID generated when the browser opens the widget) is the checkpointer thread ID. A user who refreshes the browser but preserves the same session ID resumes their conversation from where they left off, including the full transcript in state.

### LLM Gateway and Tracing

The gateway wraps LangChain's `init_chat_model` with a `@traceable` decorator that adds the following metadata to every LangSmith span:

- `model_used` — the resolved provider/model string
- `fallback_triggered` — bool, true if the primary provider errored and a fallback was used
- `estimated_cost_usd` — approximate cost based on token counts and published pricing (zero for free-tier models)
- `latency_ms` — wall-clock time for the LLM call

The `retrieve` node adds `similarity_score` and `doc_id` to its LangSmith span for each returned chunk. Every span carries a shared `request_id` (UUID per chat turn) that is also injected into Cloud Run structured logs and returned in the WebSocket response payload, so a single request can be traced across Cloud Run logs and LangSmith simultaneously.

### Hosting and Infrastructure

| Component | Service | Notes |
|---|---|---|
| Agent + API | GCP Cloud Run | Single container. Scales to zero when idle. No min-instances (cost decision). Loading state shown in widget during cold start. |
| Database + vectors | Supabase free tier | pgvector for chunks, PostgreSQL for checkpointer. Free tier pauses after ~7 days of inactivity. |
| Keep-alive | GCP Cloud Scheduler | HTTP GET to `/health` every 72 hours prevents Supabase pause and reduces Cloud Run cold-start frequency during demo window. Free. |
| Tracing | LangSmith free tier | 5,000 traces/month. Tracing disabled by default in eval harness (`LANGSMITH_TRACING=false`). |
| Escalation | Slack Incoming Webhook | Real webhook to a dedicated demo workspace. Public join link in the README, case study, and widget footer. |
| Secrets | GCP Secret Manager | Used in Cloud Run deployment. Locally, `python-dotenv` loads from `.env`. |

### Evaluation Architecture

`scripts/eval.py` loads `data/eval/eval_dataset.json`, sends each question to the live agent API (or a local instance), and scores responses:

- **Answerable questions** (~15): ragas `faithfulness` and `answer_relevancy` scores via LLM-as-judge. Each record specifies `expected_citation_docs` for citation precision scoring.
- **Refusal cases** (~5): binary pass/fail. Pass if the response contains a refusal message and no invented answer.
- **Escalation triggers** (~3): binary pass/fail. Pass if `escalation_flag: true` in state and a Slack message was sent (or stubbed in test mode).
- **Adversarial queries** (~5–7): binary pass/fail per expected path (`generate | refuse | escalate`).

Each eval record in `data/eval/eval_dataset.json`:

```json
{
  "id": "cs-001",
  "corpus_id": "customer_support",
  "question": "How long do refunds take?",
  "gold_answer": "Refunds are processed within 5–7 business days.",
  "expected_path": "generate",
  "should_refuse": false,
  "should_escalate": false,
  "expected_citation_docs": ["cs-refund-policy"]
}
```

The script prints four sub-scores and a pass/fail for each question. The canonical published result comes from a single traced run against the deployed Cloud Run instance.

--------------------------------------------------------------------------------

## Alternatives Considered

Most component choices in this design are not permanent exclusions. The demo uses free-tier and low-cost defaults to minimise running costs. The same architecture supports higher-capability alternatives at higher price points. This section documents (a) decisions that are genuinely fixed for this demo regardless of budget, and (b) the tiered options a client can choose when scoping a production engagement.

---

### Tiered Component Options

The table below maps each component slot to the option chosen for this demo and the alternatives available at higher tiers. The SWAP GUIDE in `config/config.yaml` documents the exact config changes required for each swap.

| Component | This demo (free tier) | Starter client | Professional / enterprise client |
|---|---|---|---|
| **Orchestration** | LangGraph (Python) | LangGraph | LangGraph *or* n8n (see note) |
| **LLM** | Gemini Flash (AI Studio free tier) | GPT-4o Mini or Claude Haiku | Claude Sonnet, GPT-4o, or a fine-tuned model |
| **Embeddings** | Google `text-embedding-004` (free) | Google `text-embedding-004` (Vertex AI) | OpenAI `text-embedding-3-large` or a custom model |
| **Vector store** | Supabase pgvector (free tier) | Supabase pgvector (Pro) | Pinecone, Qdrant, or Weaviate |
| **Re-ranking** | None (top-5 retrieval) | Cohere Rerank (free tier) | Cross-encoder (BGE or Cohere) |
| **Session memory** | PostgreSQL checkpointer (Supabase) | PostgreSQL checkpointer | Redis (lower latency at high concurrency) |
| **Escalation** | Slack Incoming Webhook | Slack + Zendesk ticket creation | Zendesk + email + Slack + custom webhook |
| **Hosting** | Cloud Run (free tier, scales to zero) | Cloud Run (`--min-instances=1`, ~$5/month) | Cloud Run with CDN + WAF |
| **Tracing** | LangSmith (free tier) | LangSmith (Developer) | LangSmith (Plus) or self-hosted Langfuse |

**Note on n8n**: n8n is not a like-for-like swap for LangGraph. It is a separate orchestration paradigm suited to non-technical clients who need to maintain flows themselves after handoff. A full n8n variant of this demo is planned as a separate portfolio piece targeting operations managers, support leads, and HR teams who do not want to edit Python code. The Python/LangGraph version and the n8n version serve different buyer segments and are complementary, not competing.

---

### Fixed Decisions (Not Tiered)

The following choices are fixed for reasons unrelated to cost and would not change with a larger budget.

**Streamlit or Gradio instead of a custom HTML/JS widget — not suitable for any tier**

Streamlit and Gradio produce data-science notebook interfaces. The Loom must show a buyer a chatbot on their own website. No budget level makes a Streamlit interface the right choice for that goal.

**iGaming vertical as the demo scenario — not suitable for any tier**

The iGaming scenario requires domain-specific compliance knowledge to write credibly and limits the buyer audience. The vertical switcher (Customer Support / HR Portal / Internal IT) covers the same use-case breadth for a wider Upwork audience. This is a scope and audience decision, not a cost decision.

**Separate eval datasets per vertical — not suitable for this demo**

Three separate eval datasets (one per vertical) would produce three scores with no single headline number for a proposal. A combined 25–30 question dataset across all three corpora produces one publishable score. Per-vertical breakdown is reported as sub-columns in the eval output, not as separate runs.

**LlamaIndex as the main orchestration framework — not suitable for this corpus size**

LlamaIndex is valuable for retrieval-heavy systems with large corpora, hybrid search, and advanced query pipelines. For 15 documents per vertical, its abstractions add complexity without measurable quality improvement. If a client's knowledge base grows past a few hundred documents, LlamaIndex becomes the right retrieval layer, with LangGraph still handling the agent orchestration above it.

--------------------------------------------------------------------------------

## Non-Functional Requirements

**Security & Secrets**
All secrets (API keys, Supabase URL, Slack webhook URL) are injected via environment variables and never committed. `.gitignore` must exclude `.env`, `.env.*`, and `secrets/` before the first dependency is committed. On Cloud Run, secrets are stored in GCP Secret Manager and mounted as environment variables at container startup.

**Rate Limiting**
The FastAPI server includes a per-IP rate limiter as middleware (sliding window, configurable via `config.yaml`). Default: 20 requests per IP per minute. This prevents the public demo URL from being used to drain LLM API quotas. The `/admin/upload` endpoint is additionally protected by an admin API key header.

**Cold Start Behaviour**
The deployed container has no minimum instances. First-request latency after an idle period is 10–20 seconds for the container plus up to 20–30 seconds for Supabase to resume from pause. The widget displays a loading state with a plain-English message during this period. The README documents the behaviour explicitly under "About This Demo."

**Tracing Volume**
LangSmith's free tier allows 5,000 traces per month. The eval harness defaults to `LANGSMITH_TRACING=false` and requires an explicit `--trace` flag to enable tracing. The canonical published eval run is a single traced run; subsequent development runs do not consume trace quota.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

Files are grouped by build order. Each group must be complete and locally validated before the next group begins.

---

### Group 1: Project Scaffold and Secrets (build first, before any dependency or integration)

#### 1. `.gitignore` (Modify)

*   **Proposed Changes**: Extend with `.env`, `.env.*`, `secrets/`, `*_key*.json`, `__pycache__/`, `.pytest_cache/`, `*.pyc`, `.langsmith` cache directories. Must be committed before any other file in the repository.

#### 2. `.env.example` (Create)

*   **Proposed Changes**: One entry per required secret, with a placeholder value and a one-line comment explaining where to obtain it. Required variables: `GOOGLE_API_KEY`, `SUPABASE_URL` (REST API base URL from Supabase project settings), `SUPABASE_ANON_KEY`, `SUPABASE_DB_URL` (direct psycopg connection string from Supabase Settings → Database; different from `SUPABASE_URL` — used by the LangGraph checkpointer), `SLACK_WEBHOOK_URL`, `LANGSMITH_API_KEY`, `LANGSMITH_TRACING` (default `false`; set to `true` only for the canonical published eval run), `ADMIN_API_KEY`. No actual values committed.

#### 3. `config/config.yaml` (Create)

*   **Proposed Changes**: All non-secret runtime settings. Includes a `# SWAP GUIDE` comment block at the top listing every valid provider value for each factory key. Key sections: `llm` (provider, model, temperature), `embedder` (provider, model, dimension), `vector_store` (provider, table name, top-k), `escalation` (backend, demo workspace join URL), `retrieval` (confidence threshold, top-k), `rate_limit` (requests per minute), `corpus` (active corpus IDs and their document paths). Safe to commit.

#### 4. `pyproject.toml` (Modify)

*   **Proposed Changes**: Add all runtime dependencies. Core: `fastapi`, `uvicorn`, `langgraph`, `langchain`, `langchain-google-genai`, `langchain-community`, `google-generativeai`, `supabase`, `psycopg[binary]>=3.1.1`, `langgraph-checkpoint-postgres`, `langsmith`. Ingestion: `pyyaml`. Eval: `ragas`, `datasets`. Dev: `pytest`, `pytest-asyncio`, `httpx`, `python-dotenv`. Note: `psycopg2-binary` is incompatible with the LangGraph PostgreSQL checkpointer (which requires psycopg3); do not add it. Heavy format-parser libraries (`pymupdf`, `python-docx`, `pandas`, `openpyxl`) are not installed — the corpus is Markdown-only.

#### 5. `src/config.py` (Create)

*   **Proposed Changes**: Single config loader. Reads `.env` via `python-dotenv` and `config/config.yaml` via PyYAML. Produces a typed `AppConfig` dataclass with nested sub-configs for each component. All other modules receive an `AppConfig` instance by injection; none import `os.environ` directly. Validates that all required secrets are present at startup and raises a descriptive error if any are missing.

---

### Group 2: Schema Definitions (zero implementation, defines contracts all nodes depend on)

#### 6. `src/agent/state.py` (Create)

*   **Proposed Changes**: Defines `AgentState(TypedDict)` with all keys listed in the Technical Plan, including `request_id: str` (UUID per chat turn, generated by the web channel adapter before invoking the graph). No logic. This file must not change after ingestion begins, because LangSmith traces and the PostgreSQL checkpointer are keyed to this schema. Any key addition, rename, or removal requires a new checkpointer table migration and invalidates existing traces.

#### 7. `src/channels/base.py` (Create)

*   **Proposed Changes**: Defines `AgentInput` as a `dataclass` with fields `query`, `session_id`, `channel_id`, `corpus_id`, `raw_transcript`. Also defines the `ChannelAdapter` protocol with one method: `normalise(raw_input) -> AgentInput`. All channel adapters implement this protocol.

---

### Group 3: Ingestion Pipeline

#### 8. `src/ingestion/parsers/base.py` (Create)

*   **Proposed Changes**: Defines `ParsedDocument` dataclass (fields: `title`, `corpus_id`, `doc_id`, `source_filename`, `sections: list[tuple[str, str]]`, `metadata: dict`) and the `DocumentParser` protocol with one method: `parse(file_path: Path) -> ParsedDocument`. Future format parsers (PDF, DOCX, etc.) implement this protocol without changing the shared chunking pipeline.

#### 9. `src/ingestion/parsers/markdown_parser.py` (Create)

*   **Proposed Changes**: Splits input at `##` headings. Parses YAML frontmatter into `ParsedDocument.metadata`. Each heading plus its body text becomes one entry in `sections`. Falls back to the full file body as a single section if no headings are found.

*Items 10–14 (PDF, DOCX, Spreadsheet, Text parsers, and ParserFactory) are removed from this design. The corpus is Markdown-only. Additional format parsers can be added later as `DocumentParser` implementations in `src/ingestion/parsers/` without touching the chunking or embedding pipeline.*

#### 15. `src/ingestion/chunker.py` (Create)

*   **Proposed Changes**: Accepts a `ParsedDocument` and returns `list[Chunk]`. Each `Chunk` carries: `doc_id`, `corpus_id`, `source_filename`, `section_title`, `chunk_index`, `content`. Splits each `(section_title, section_body)` tuple using LangChain's `RecursiveCharacterTextSplitter` with `chunk_size=2000, chunk_overlap=200` (characters). Section title is prepended to every chunk derived from it so a chunk can be cited in isolation.

#### 16. `src/retrieval/embedder.py` (Create)

*   **Proposed Changes**: `build_embedder(config: AppConfig) -> Embeddings`. Returns a LangChain `Embeddings` instance. For `google/text-embedding-004`: uses `langchain-google-genai`. Embedding dimension is fixed at 768 and recorded in `config.yaml`; changing it requires dropping and recreating the `chunks` table.

#### 17. `src/retrieval/vector_store.py` (Create)

*   **Proposed Changes**: `build_vector_store(config: AppConfig) -> VectorStore`. Returns a LangChain `VectorStore` backed by Supabase pgvector. The `retrieve` node calls `similarity_search_with_score(query: str, k: int, filter={"corpus_id": corpus_id})` — the method signature accepts a raw query string (not a pre-computed embedding); LangChain calls the embedder internally. Requires the embedder instance at construction time. `SupabaseVectorStore` requires `SUPABASE_URL` (REST) and `SUPABASE_ANON_KEY` for the client.

#### 18. `scripts/ingest.py` (Create)

*   **Proposed Changes**: CLI script. Accepts `--corpus-id` and optional `--file` arguments. Without `--file`: ingests all documents in `data/corpus/{corpus_id}/`. With `--file`: ingests a single file. With `--drop-and-recreate`: drops the `chunks` table, recreates it with the current schema, and re-ingests everything (required when swapping the embedding model). Calls `MarkdownParser → Chunker → Embedder → VectorStore.add_documents` (`add_documents`, not `.upsert` — the LangChain `VectorStore` interface uses `add_documents`). Before re-ingesting a document, deletes existing chunks with that `doc_id` from the `chunks` table to prevent duplicates. Prints progress and a summary (documents processed, chunks created, any parse errors).

#### 19. `migrations/001_create_chunks_table.sql` (Create)

*   **Proposed Changes**: SQL to create the `chunks` table and HNSW index as specified in the Technical Plan. Run manually against Supabase once before first ingestion. Not run automatically by the application.

#### 20. `migrations/002_create_checkpointer_tables.sql` (Create)

*   **Proposed Changes**: SQL to create the three LangGraph PostgreSQL checkpointer tables: `checkpoints`, `checkpoint_blobs`, and `checkpoint_writes`. Do not hand-author this SQL — the schema changes between LangGraph minor versions. Generate it from the installed version: call `PostgresSaver.setup()` from `langgraph-checkpoint-postgres`, or extract the migration SQL from that package's source at the pinned version. Run once against Supabase before first agent invocation. `SUPABASE_DB_URL` (the direct psycopg connection string) is required to run this migration.

#### 21. `data/corpus/customer_support/*.md` (Create — 15 files)

*   **Proposed Changes**: 15 synthetic Markdown documents with YAML frontmatter. Documents: Billing FAQ, Pricing Tiers, Feature Reference, Onboarding Guide, Troubleshooting Guide, Account Management, API Reference Summary, Status Page Guide, Refund Policy, SLA Terms, Security Overview, Integration List, Release Notes (current, v2.x), Release Notes (previous, v1.x — deliberate retrieval trap), Contact and Support Hours.

#### 22. `data/corpus/hr_portal/*.md` (Create — 15 files)

*   **Proposed Changes**: 15 synthetic HR documents. Documents: Employee Handbook, Leave and Absence Policy, Benefits Overview, Onboarding Checklist, Performance Review Process, Remote Work Policy, Expense Reimbursement, Code of Conduct, Payroll and Pay Dates, Equipment and IT Setup, Offboarding Procedure, Training and Development, Health and Safety, Internal Communications Guide, Org Chart and Team Directory.

#### 23. `data/corpus/internal_it/*.md` (Create — 15 files)

*   **Proposed Changes**: 15 synthetic IT documents. Documents: Software Access Request Policy, VPN Setup Guide, Incident Escalation Runbook, Password and MFA Policy, Approved Software List, Hardware Request Process, Data Classification Guide, Backup and Recovery Policy, Cloud Resource Provisioning, Security Incident Response, Onboarding IT Checklist, Offboarding IT Checklist, Network Access Policy, Acceptable Use Policy, Help Desk SLA.

---

### Group 4: LangGraph Agent Pipeline

#### 24. `src/agent/nodes/retrieve.py` (Create)

*   **Proposed Changes**: Accepts `AgentState`. Calls `vector_store.similarity_search_with_score(state["query"], k=5, filter={"corpus_id": state["corpus_id"]})` — passes the raw query string, not a pre-computed embedding (`SupabaseVectorStore` handles embedding internally). Writes results to `state["retrieved_chunks"]` as a list of dicts, each with `text`, `doc_id`, `source_filename`, `section_title`, `similarity_score`. Logs each chunk's `similarity_score` and `doc_id` to the LangSmith span.

#### 25. `src/agent/routing/grade_relevance.py` (Create)

*   **Proposed Changes**: Conditional edge function (not a node). Checks whether any chunk in `retrieved_chunks` has a `similarity_score` above the threshold in `config.retrieval.confidence_threshold`. Returns `"sufficient"` or `"insufficient"` to route the graph. Lives under `src/agent/routing/` because it is a routing callback, not a node — LangGraph edge functions are pure `(state) -> str` and are registered via `add_conditional_edges`, not `add_node`.

#### 26. `src/agent/nodes/generate.py` (Create)

*   **Proposed Changes**: Accepts `AgentState`. Builds a prompt from `state["query"]`, `state["retrieved_chunks"]`, and the system persona for the active `corpus_id`. Calls the LLM gateway. Writes `state["answer"]` and `state["citations"]` (list of `"Document Title — Section Name"` strings). **Citation format** — the system prompt ends with: `"After your answer, list each passage you used on a new line in this exact format: Sources: [Document Title — Section Name]"`. The parser splits the response on the last occurrence of `"Sources:"`, treats everything before it as the answer text, and parses each bracketed item from the second half as one citation string. If no `"Sources:"` marker is present, `citations` is set to `[]`. The system prompt also instructs the LLM to answer only from the provided passages and to respond with `"Sources:"` and no citations if the passages do not support an answer.

#### 27. `src/agent/routing/check_confidence.py` (Create)

*   **Proposed Changes**: Split into two parts because LangGraph conditional edge functions are pure routing callbacks that cannot write to state. (1) **Node** `check_confidence_node(state: AgentState) -> dict` — computes and writes `state["confidence"]`: `max(chunk["similarity_score"] for chunk in state["retrieved_chunks"]) if state["retrieved_chunks"] else 0.0`. Registered in `graph.py` via `add_node`. (2) **Conditional edge function** `route_confidence(state: AgentState) -> str` — reads `state["confidence"]` and `state["citations"]`; returns `"uncertain"` when `len(state["citations"]) == 0`, else `"confident"`. Routes `"uncertain"` to `refuse` (not `escalate`): a low-confidence answer is a refusal with an escalation offer; the user accepts that offer to trigger escalation (CUJ 3).

#### 28. `src/agent/nodes/refuse.py` (Create)

*   **Proposed Changes**: Terminal node. Sets `state["refusal_triggered"] = True`. Sets `state["answer"]` to a fixed refusal message: "I don't have a confident answer for that based on the available documents. Would you like me to connect you with a support agent?" Writes the refusal message to `state["transcript"]`.

#### 29. `src/agent/nodes/escalate.py` (Create)

*   **Proposed Changes**: Terminal node. Sets `state["escalation_flag"] = True`. Calls `build_escalation_handler(config)` and fires it with the escalation payload: `{summary, transcript, query, session_id, corpus_id, timestamp}`. Sets `state["answer"]` to the escalation confirmation message shown in the widget.

#### 30. `src/agent/graph.py` (Create)

*   **Proposed Changes**: Assembles the LangGraph `StateGraph`. Node dependency injection: each node module in `src/agent/nodes/` exposes `make_{node_name}_node(app_config: AppConfig, **deps) -> Callable[[AgentState], dict]`. `graph.py` calls these factories at startup, passing the shared embedder, vector store, and LLM instances, and passes the resulting callables to `add_node`. Routing functions from `src/agent/routing/` are passed to `add_conditional_edges`. Node registration: `add_node("retrieve", make_retrieve_node(app_config, embedder=vector_store))`, `add_node("check_confidence_node", check_confidence_node)`, `add_node("generate", make_generate_node(app_config, llm=llm))`, `add_node("refuse", refuse_node)`, `add_node("escalate", make_escalate_node(app_config))`. Conditional edges: `add_conditional_edges("retrieve", grade_relevance, {"sufficient": "generate", "insufficient": "refuse"})`, `add_conditional_edges("check_confidence_node", route_confidence, {"confident": END, "uncertain": "refuse"})`. Sets entry point to `retrieve`. Compiles with `AsyncPostgresSaver` from `langgraph-checkpoint-postgres` (keyed on `session_id`, using `SUPABASE_DB_URL`). Exposes `invoke(agent_input: AgentInput, app_config: AppConfig) -> AgentState` — parameter named `app_config` to avoid collision with LangGraph's own `config: RunnableConfig` parameter.

---

### Group 5: Escalation Handlers

#### 31. `src/escalation/types.py` (Create)

*   **Proposed Changes**: Defines the shared types used across all escalation modules. `EscalationPayload(TypedDict)`: `summary: str`, `transcript: str`, `query: str`, `session_id: str`, `corpus_id: str`, `timestamp: str` (ISO 8601). `EscalationResult(TypedDict)`: `success: bool`, `destination: str`, `message_id: str`. `EscalationError(Exception)`: raised by handlers when the downstream call fails; carries `destination: str` and `reason: str`. All escalation modules import from this file; nothing else defines these types.

#### 32. `src/escalation/handler.py` (Create)

*   **Proposed Changes**: `build_escalation_handler(config: AppConfig) -> EscalationHandler`. Returns `StubEscalationHandler` when `config.escalation.backend == "stub"`, `SlackEscalationHandler` when `"slack"`. The `EscalationHandler` protocol defines one method: `send(payload: EscalationPayload) -> EscalationResult`. Imports `EscalationPayload`, `EscalationResult`, `EscalationError` from `src/escalation/types.py`.

#### 33. `src/escalation/stub_handler.py` (Create)

*   **Proposed Changes**: Logs the escalation payload to stdout as structured JSON. Returns `EscalationResult(success=True, destination="stub", message_id="stub-{uuid}")`. Used for local development and unit tests.

#### 34. `src/escalation/slack_handler.py` (Create)

*   **Proposed Changes**: Posts to the Slack Incoming Webhook URL from config. Formats the payload as a Slack Block Kit message: summary in bold, then the full transcript in a code block, then the corpus ID and timestamp as context. Returns `EscalationResult` with the Slack response status. Raises `EscalationError` if the webhook call fails.

---

### Group 6: LLM Gateway

#### 34. `src/gateway/router.py` (Create)

*   **Proposed Changes**: `build_llm(config: AppConfig) -> BaseChatModel`. Uses LangChain's `init_chat_model(model=config.llm.model, model_provider=config.llm.provider)`. The `model_provider` value must match LangChain's registered provider names: `"google_genai"` for Gemini (not `"google"`), `"ollama"` for Ollama (not `"ollama/..."`), `"anthropic"` for Claude. The `# SWAP GUIDE` in `config.yaml` lists the correct provider name string for each option. Wraps the returned model with the cost tracker decorator before returning.

#### 35. `src/gateway/cost_tracker.py` (Create)

*   **Proposed Changes**: A `@traceable` decorator (LangSmith) that wraps any LangChain `BaseChatModel.invoke` call. Adds to the LangSmith span: `model_used`, `input_tokens`, `output_tokens`, `estimated_cost_usd` (computed from a static pricing table keyed by model name; zero for free-tier models), `latency_ms`, `fallback_triggered`. The `request_id` from `AgentState` is injected as a tag on every span.

---

### Group 7: FastAPI Application and Channel Adapters

#### 36. `src/api/app.py` (Create)

*   **Proposed Changes**: FastAPI application. Routes: `GET /` → serves `static/index.html`; `GET /static/{path}` → static file mount; `WebSocket /ws/{session_id}` → web chat adapter; `POST /chat` → synchronous HTTP chat endpoint (required by `eval.py`; same adapter logic as the WebSocket handler but returns a single JSON response); `GET /health` → executes `SELECT 1` against the Supabase database and returns `{"status": "ok", "db": "ok"}` — a pure HTTP response without a database query does not reset Supabase's inactivity timer and will not prevent database pause; `POST /admin/upload` → admin upload endpoint (requires `X-Admin-Key` header matching `config.ADMIN_API_KEY`). Instantiates the agent graph, embedder, vector store, escalation handler, and LLM once at startup from `AppConfig`. Applies per-IP rate limiter middleware.

#### 37. `src/channels/web.py` (Create)

*   **Proposed Changes**: FastAPI `WebSocket` handler for `/ws/{session_id}`. Receives JSON messages with `{"query": str, "corpus_id": str}`. Normalises to `AgentInput`. Invokes the graph. Streams the response back as JSON: `{"answer": str, "citations": list[str], "refusal": bool, "escalated": bool, "request_id": str}`. Appends each turn to the transcript in `AgentState` via the checkpointer.

#### 38. `src/channels/email.py` (Create)

*   **Proposed Changes**: Thin stub for Loom simulation. Accepts a plain-text message body, normalises to `AgentInput` with `channel_id="email"`, invokes the graph, and returns the response dict. Not mounted in the FastAPI app; called directly by a test script during Loom recording. Documents the production path in its module docstring: "In production, this adapter would receive messages from an email provider webhook (e.g., SendGrid Inbound Parse)."

---

### Group 8: Chat Widget Frontend

#### 39. `static/index.html` (Create)

*   **Proposed Changes**: Single-page HTML file. Loads `widget.js` and `style.css`. Contains: a header with the demo name and the three-option vertical switcher toggle (Customer Support / HR Portal / Internal IT); a chat message area; a text input and send button; a widget footer with the Slack demo workspace join link ("Watch escalations live →"). No external CSS framework; styles are inline or in `style.css`.

#### 40. `widget.js` (Create; replaced by `static/widget/rag-widget.js` and removed in PER-16)

*   **Proposed Changes**: Vanilla JavaScript. On page load: generates a UUID as `session_id` and stores it in `sessionStorage`; opens a WebSocket to `/ws/{session_id}`; sets `corpus_id` from the active vertical switcher selection. On message send: sends `{"query": input_value, "corpus_id": active_corpus_id}` over the WebSocket; shows a loading state ("Thinking…"). On response: renders the answer text; renders each citation as a chip below the answer showing `"Document Title — Section Name"`; if `refusal: true`, shows the refusal message in a distinct style; if `escalated: true`, shows the escalation confirmation. On vertical switcher change: updates `active_corpus_id`; does not reset the session (the conversation continues with the new corpus).

#### 41. `static/style.css` (Create)

*   **Proposed Changes**: Minimal stylesheet. Chat bubble layout (user right, assistant left). Citation chips styled as small tags below each assistant message. Loading spinner. Escalation confirmation in a distinct highlight colour. Responsive at mobile width (min 320px).

---

### Group 9: Evaluation

#### 42. `data/eval/eval_dataset.json` (Create)

*   **Proposed Changes**: JSON array of 25–30 question records. Must be authored before the RAG system is built against the corpora (or using a separate LLM run with no access to the indexed chunks). Distribution: ~15 answerable (5 per vertical), ~5 refusal cases, ~3 escalation triggers, ~5 adversarial/ambiguous, ~2 cross-vertical boundary tests. Each record: `{id, corpus_id, question, gold_answer, expected_path, should_refuse, should_escalate, expected_citation_docs}`.

#### 43. `scripts/eval.py` (Create)

*   **Proposed Changes**: CLI script. Loads `data/eval/eval_dataset.json`. For each record: sends the question to `POST /chat` on the agent API (configurable base URL, defaults to `http://localhost:8000`); collects the response. Scoring: answerable questions scored with ragas `faithfulness` and `answer_relevancy` (via LLM-as-judge, using the same `GOOGLE_API_KEY`); refusal, escalation, and adversarial questions scored binary pass/fail against `expected_path`, `should_refuse`, `should_escalate`. Prints a results table with per-question pass/fail and four sub-score totals. Accepts `--trace` flag to enable LangSmith tracing for the run. Accepts `--stub-escalation` flag to substitute the stub escalation handler for the duration of the eval run, preventing live Slack messages from firing during development and CI runs. Accepts `--output eval_results.json` to save results.

---

### Group 10: Deployment

#### 44. `deploy/Dockerfile` (Create)

*   **Proposed Changes**: Multi-stage build. Base: `python:3.12-slim`. No native system dependencies required (heavy format-parser libraries are not installed). Copies `pyproject.toml`, installs Python dependencies. Copies `src/`, `static/`, `config/` — `scripts/` is excluded (ingestion and eval run locally, not in the serve container). Exposes port 8080. `CMD ["uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8080"]`.

#### 45. `deploy/cloud-scheduler-keepalive.yaml` (Create)

*   **Proposed Changes**: Cloud Scheduler job definition. Fires an HTTP GET to `https://{CLOUD_RUN_URL}/health` every 72 hours (`0 0 */3 * *`). Used both to prevent Cloud Run from fully scaling down during the demo window and to keep the Supabase connection warm. Deployed via `gcloud scheduler jobs create http`.

---

### Group 11: Documentation

#### 46. `README.md` (Create)

*   **Proposed Changes**: Two-zone layout as specified in the Technical Plan. Zone 1 (marketing): demo link, Loom embed, eval score badge, "What This Demo Proves" bullets, Mermaid architecture diagram, swappability matrix table. Zone 2 (developer): prerequisites, quick-start commands, environment variable reference, node-by-node walkthrough, eval results table, "How to adapt" section, hosting trade-offs.

#### 47. `docs/architecture.md` (Create)

*   **Proposed Changes**: Full Mermaid architecture diagram and LangGraph node topology diagram. Linked from the README and the case study.

#### 48. `docs/case-study.md` (Create)

*   **Proposed Changes**: Three sections: (1) Problem — one sentence describing the buyer pain; (2) Architecture decisions — what was built, what was left out and why; (3) Results — eval sub-scores, latency figure, cost figure, CTA to live URL. Includes a "cost to adapt" paragraph. Kept in the repo so it doubles as a browsable artifact for technical buyers who land on the GitHub page from a proposal.

---

### Group 12: Tests

#### 49. `tests/conftest.py` (Create)

*   **Proposed Changes**: Shared pytest fixtures. Provides: a stubbed `AppConfig` with `escalation.backend = "stub"` and `llm.provider = "ollama/llama3.2"`; a minimal `AgentState` instance; a mock `VectorStore` that returns two fixed chunks with known similarity scores.

#### 50. `tests/test_retrieve.py` (Create)

*   **Proposed Changes**: Unit tests for the `retrieve` node. Verifies: chunks are filtered by `corpus_id`; `similarity_score` is present on each returned chunk; the node writes to `retrieved_chunks` in state.

#### 51. `tests/test_grade_relevance.py` (Create)

*   **Proposed Changes**: Unit tests for the `grade_relevance` conditional edge. Verifies: returns `"insufficient"` when all chunk scores are below threshold; returns `"sufficient"` when at least one chunk is above threshold.

#### 52. `tests/test_generate.py` (Create)

*   **Proposed Changes**: Unit tests for the `generate` node. Uses a stubbed LLM that returns a fixed response. Verifies: `answer` and `citations` are written to state; citations reference the correct document titles from the retrieved chunks.

#### 53. `tests/test_parsers.py` (Create)

*   **Proposed Changes**: One test per parser class. Each test provides a minimal fixture file (a two-section Markdown doc, a one-page PDF, a one-table DOCX, a three-row CSV) and verifies that `ParsedDocument.sections` has the expected number of entries and that metadata fields are populated.

#### 54. `tests/test_escalation.py` (Create)

*   **Proposed Changes**: Unit tests for the `escalate` node. Verifies: `StubEscalationHandler` returns a successful `EscalationResult` without network calls; `escalation_flag` is set to `True` in state; the escalation payload contains `transcript`, `session_id`, and `timestamp`.

---

### Verification Plan

*   **Local startup**: `uvicorn src.api.app:app --reload` starts without errors. `GET /health` returns 200.
*   **Ingestion smoke test**: `python scripts/ingest.py --corpus-id customer_support` processes all 15 documents without errors. A direct SQL query against Supabase returns at least 30 chunks with non-null embeddings.
*   **Retrieval smoke test**: Ask ten questions from `eval_dataset.json` directly against the local API. Each response contains at least one citation.
*   **Unit tests**: `pytest tests/` passes with no failures.
*   **Eval baseline**: `python scripts/eval.py --base-url http://localhost:8000` completes and prints four sub-scores. Run before any tuning to establish the baseline. Lock the results as the published baseline.
*   **Escalation smoke test**: Send a message that triggers the escalation node with `escalation.backend = slack`. Verify the Slack message arrives in the demo workspace within 10 seconds.
*   **Cold start test**: Deploy to Cloud Run. Wait 10 minutes for the container to scale to zero. Send a request and measure first-response latency. Verify the loading state is visible in the widget during the wait.
*   **Static analysis**: `ruff check src/` and `mypy src/` pass with no errors before Loom recording.

--------------------------------------------------------------------------------

*Drafted with EGM*

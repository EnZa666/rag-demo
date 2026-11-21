# Concepts Brief: Python + LangGraph RAG Customer Support Demo

**Mode:** BRAINSTORM
**Concept:** Python + LangGraph RAG demo for a fictional SaaS company's customer support, built as a portfolio piece for Upwork.
**Date:** 2026-11-20

---

## Reviewer Status

| Reviewer | Lens | Status |
|---|---|---|
| `egm-design` | Skeptical Architect Brainstormer | completed |
| `egm-codebase-details` | Technical Accuracy Brainstormer | completed |
| `egm-zoom-out` | Simplicity & Scope Brainstormer | completed |
| `egm-comprehension` | Naive Reader Brainstormer | completed |
| `egm-implementation-readiness` | Implementation Readiness Brainstormer | completed |
| `egm-structural` | Structural Brainstormer | completed |
| `egm-inventive-catalyst` | Inventive Catalyst Brainstormer | completed |

---

## Concept Summary

A Python + LangGraph RAG agent grounded in ~15 synthetic product documents, served via a web chat widget with cited answers, a refusal path, and Slack escalation with full transcript. A second entry point (email, Loom-only simulation) demonstrates multi-channel capability. All components claim to be modular and swappable. Hosted live on GCP Cloud Run (free tier). Deliverables: public GitHub repo, 2-min Loom video, one-page case study, 50-question eval with a published score. Stack: LangGraph, Google text-embedding-004, Supabase + pgvector, thin Python LLM gateway (Claude or GPT-4o), LangSmith tracing.

---

## Synthesized Findings

### Theme 1: Escalation Split Is the Single Biggest Credibility Risk

**Lenses:** design, zoom-out, comprehension, implementation-readiness, structural, inventive-catalyst (6/7 lenses flagged this independently)

The concept's split — real Slack webhook in the Loom demo, stubbed confirmation on the live hosted URL — creates two observably different systems. A buyer who watches the Loom and then clicks the live URL encounters different behavior with no warning. A technical reviewer reading the code will find an `if ESCALATION_MODE` branch that marks one path as perpetually dead in production. The term "Zendesk HTTP stub" misuses "stub" (Zendesk has a real ticket-creation API), which will confuse anyone reading the code.

**Resolution (decided):** Use a single code path everywhere. The `escalate` node calls `build_escalation_handler(config)` unconditionally. A `StubEscalationHandler` logs to stdout for local development. A `SlackEscalationHandler` fires a real webhook. The deployed demo always uses `escalation.backend: slack` — no if/else branch between demo and production behavior.

The demo Slack workspace already exists. Create a public join link (Slack → Invite People → Share a link) and embed it in three places: the README badge row, the case study, and a small "Watch escalations live →" link in the chat widget footer. Buyers click it, join the workspace, and see the escalation channel in real time without any special access. The chat widget also displays an inline confirmation ("Your request has been escalated — a support agent will follow up") so the demo is self-contained even without the join link.

Remove the Zendesk HTTP stub and email stub entirely. These added no value and introduced ambiguity about what "stub" means.

---

### Theme 2: Cold Start Latency Will Undermine the Live Demo

**Lenses:** design, codebase-details, implementation-readiness, inventive-catalyst (4/7 lenses flagged this)

Two independent cold-start problems compound: (1) Cloud Run free tier scales to zero by default; a Python container importing LangGraph, LangChain, google-generativeai, anthropic/openai SDKs, and psycopg2 takes 3–8 seconds to initialize, producing a 10–20 second hang on the first request after any idle period. (2) Supabase free tier pauses after approximately one week of inactivity and takes 20–30 seconds to resume on first connection.

**Resolution (decided — no min-instances):** `--min-instances=1` adds ~$3–5/month and is not in budget for a free-tier demo. Instead:

- Add a loading state in the chat widget with a plain-English message: "Starting up — this may take up to 20 seconds if the demo has been idle."
- Add a one-sentence note in the README "About This Demo" section: "The first message after a period of inactivity may take 15–30 seconds while the server starts. Subsequent messages are fast."
- Schedule a free Cloud Scheduler job to ping the `/health` endpoint every 72 hours — this prevents Cloud Run from fully scaling down during the demo window and keeps Supabase from pausing (Supabase pauses after ~7 days of inactivity; a 72-hour ping is well within that window).
- Pre-warm the container manually (one HTTP request) immediately before the Loom recording session.

The case study should include the one-paragraph "Hosting Trade-offs" section anyway — it demonstrates infrastructure awareness and frames the cold-start behavior as a known, managed trade-off rather than an oversight.

---

### Theme 3: Multi-LLM Gateway Is a YAGNI Abstraction That Overstates Its Complexity

**Lenses:** zoom-out, design, structural (3/7 lenses flagged this)

A "thin Python gateway" routing between Claude and GPT-4o with fallback and cost tracking sounds impressive but is not thin: token counting is provider-specific, system prompt behavior differs, tool-calling schemas differ. If the gateway only wraps LangChain's `init_chat_model`, it is not a custom gateway — calling it one reads as naivety to a technical buyer. For the target buyers (small orgs in CS/HR/internal tooling), demonstrating two simultaneous LLM providers adds complexity they do not need.

**Resolution (decided):** Use LangChain's `init_chat_model` with a `@traceable` logging decorator. Do not call it a "custom gateway" — scope the claim accurately as "provider routing via LangChain's model abstraction with a cost and latency logger."

**LLM defaults:**
- **Local development:** Ollama (Llama 3.2 3B or similar) — free, offline, zero API calls during development
- **Deployed demo (Cloud Run):** Google Gemini Flash via `langchain-google-genai` — free tier on the same Google AI Studio account used for embeddings; no surprise bills if the public URL gets shared
- **Production swap (documented in SWAP GUIDE):** Claude Sonnet or GPT-4o — one config line change; this is what a paying client would use

The logging decorator records `model_used`, `estimated_cost_usd` (zero for free-tier calls, non-zero for production models), and `latency_ms` per call. This makes the cost story visible in LangSmith traces without overclaiming a custom gateway architecture.

---

### Theme 4: Swappability Must Be Structurally Enforced, Not Just Claimed

**Lenses:** design, structural, implementation-readiness (3/7 lenses flagged this)

"Modular and explicitly swappable" is a code-structural property visible only to technical readers. Non-technical Upwork buyers will not read code during a proposal evaluation. Without a factory pattern, the actual swap surface is `os.getenv` calls scattered across modules — which is not swappable, it is fragile.

**Resolution:** Centralize all provider selection in four explicit factory functions: `build_llm(config)`, `build_embedder(config)`, `build_vector_store(config)`, `build_escalation_handler(config)`. Each factory reads a `provider` key from a typed config dataclass populated at startup from `.env` + `config/config.yaml`. The `config/config.yaml` ships with a `# SWAP GUIDE` comment block listing every valid provider value for each key. Every node and channel adapter receives its dependencies injected, never instantiated inline. This is the structural evidence that makes the swappability claim credible to a technical reviewer in 60 seconds of browsing the repo.

The inventive-catalyst lens surfaces a stronger option: a live provider toggle in the chat widget UI (see Theme 3) that makes modularity buyer-visible without code reading. The two approaches are complementary, not alternatives.

---

### Theme 5: Embedding Dimension Is Not Swappable — It Is a Data Migration

**Lenses:** implementation-readiness (blocker-level finding)

`text-embedding-004` produces 768-dimensional vectors. The pgvector column must be `vector(768)`. Swapping to OpenAI `text-embedding-3-small` (1536 dims) requires dropping the table, recreating the column with the new dimension, re-embedding all documents, and rebuilding the HNSW index. There is no in-place migration path in pgvector. The "swappable components" framing is misleading for the embedding layer specifically.

**Resolution:** Document the embedding model and vector dimension as a fixed constraint in the README and the SWAP GUIDE. Add a note: "Swapping the embedding model requires a full re-ingestion — see `scripts/ingest.py --drop-and-recreate`." This is honest and demonstrates production awareness rather than hiding the limitation.

---

### Theme 6: LangGraph State Schema and Node Topology Must Be Defined Before Any Code Is Written

**Lenses:** codebase-details, implementation-readiness, structural (3/7 lenses flagged this)

LangGraph represents pipeline state as a `TypedDict`. If a field is added, renamed, or removed between iterations, any in-flight run or LangSmith trace replay that carries the old schema will fail or produce silent wrong results. Any node that branches on `channel` absorbs channel-specific logic and couples the graph to the entry-point infrastructure.

**Minimum required state keys:** `query: str`, `channel_id: str`, `session_id: str`, `retrieved_chunks: list[dict]` (each with `text`, `doc_id`, `source_filename`, `section_title`, `similarity_score`), `answer: str | None`, `citations: list[str]`, `confidence: float`, `refusal_triggered: bool`, `escalation_flag: bool`, `transcript: str`.

**Node decomposition (single-responsibility):**
- `retrieve` — pgvector top-k query, logs similarity scores to trace
- `grade_relevance` — returns `sufficient | insufficient`
- `generate` — pure LLM call + citation assembly
- `check_confidence` — returns `confident | uncertain`
- `route` — conditional edge resolver (not a node)
- `escalate` — terminal; calls `build_escalation_handler(config)`
- `refuse` — terminal; returns "I don't have a confident answer" message

The graph must never branch on `channel_id`. Channel adapters normalize to a canonical `AgentInput(query, session_id, channel_id, raw_transcript)` before graph invocation.

---

### Theme 7: Secrets Scaffolding Must Precede All Other Work

**Lenses:** implementation-readiness (blocker-level finding)

The current `.gitignore` does not exclude `.env`, `secrets/`, or any credentials file. The project requires at minimum six secret values: Supabase URL + anon key, Google AI API key, Anthropic or OpenAI API key, LangSmith API key, and Slack Incoming Webhook URL. A single accidental commit to the public GitHub repo triggers credential rotation and potentially billable API abuse.

**Resolution:** Before any dependency or integration is added: extend `.gitignore` to exclude `.env`, `.env.*`, `secrets/`, and `*_key*.json`. Add `.env.example` with all required variable names and placeholder values. Document GCP Secret Manager as the production secret injection path in the README, with local `python-dotenv` for development.

---

### Theme 8: Eval Quality and Methodology Determine Whether the Published Score Is Credible

**Lenses:** design, codebase-details, implementation-readiness, structural (4/7 lenses flagged this)

A 50-question eval generated against synthetic documents written by the same author will produce artificially high scores because question vocabulary closely matches document vocabulary. Without explicit metrics, a published score of "87%" cannot be interpreted by a buyer and cannot expose regressions when a node is modified. If eval questions are generated by the same LLM used for retrieval, the eval measures memorization, not grounded reasoning.

**Resolution:** Author the 50-question set before the RAG system is built (or use a separate LLM run with no access to the indexed chunks). Each record must carry: `question`, `gold_answer`, `expected_path` (terminal node: `generate | refuse | escalate`), `should_refuse: bool`, `should_escalate: bool`, `expected_citation_docs: list[str]`.

**Distribution (25–30 questions, combined across all three corpora):** ~15 answerable (5 per vertical: Customer Support, HR Portal, Internal IT — spread across each corpus's document categories), 5 refusal cases (out-of-scope questions that no corpus answers), 3 escalation triggers, 4–5 adversarial/ambiguous queries that test grade_relevance routing, 2–3 cross-vertical boundary tests (a question that could plausibly be answered by two verticals' corpora to verify the active corpus is used).

**Published sub-scores:** answer quality (faithfulness + answer relevancy via ragas or LLM-as-judge), refusal accuracy, escalation accuracy, citation precision. Naming the metric (ragas, G-Eval, or labeled custom eval) is required for the score to be credible. The 50-question dataset must be committed to `data/eval/eval_dataset.json` so reviewers can inspect it.

The inventive-catalyst lens surfaces an opportunity: expose the eval harness as a live public endpoint where visitors can submit their own questions and receive scored answers in real time, extending the 50-question seed. This converts the eval from a static credential into a continuously updated public asset that can generate inbound traffic.

---

### Theme 9: LangSmith Tracing Has Critical Gaps in the Current Concept

**Lenses:** codebase-details (2 blocker-level findings)

The "thin Python LLM gateway" for Claude/GPT-4o routing is a custom component outside standard LangChain wrappers. If it is not explicitly wrapped with a LangSmith `@traceable` decorator or `RunTree`, its routing decisions, model selection outcome, latency, and token counts will be invisible in traces. Additionally, similarity scores from pgvector are not currently logged to traces — without them, there is no way to distinguish "bad retrieval" from "bad generation" when debugging a wrong answer.

**Required trace metadata:**
- Gateway span: `model_used`, `fallback_triggered: bool`, `estimated_cost_usd`, `latency_ms`
- Retrieve node span: each chunk's `similarity_score` and `doc_id`
- Every span: `request_id` (UUID per chat turn, also injected into Cloud Run structured logs and the response payload)
- Every span: `channel` metadata tag (`web` or `email`)
- Every span: `refusal_triggered: bool`, `confidence_score: float`
- Escalation span: `escalation_mode`, `escalation_destination` (redacted URL), `escalation_outcome` (`sent | stubbed | failed`)

LangSmith free tier (5,000 traces/month) can be exhausted during iterative eval runs. The eval harness must default to tracing disabled (`LANGSMITH_TRACING=false`) and require an explicit flag to enable it. The canonical published eval must come from a single traced run preserved as the official result.

LangSmith trace URLs require a paid account to view publicly. Mitigate by screenshotting representative traces (retrieve step, gateway routing decision, token counts) and embedding them in the README with annotations.

---

### Theme 10: Scope Reduction Recommendations

**Lenses:** zoom-out (primary), design, comprehension (supporting)

The concept is trying to demonstrate breadth (multi-channel, multi-LLM, eval, case study, Loom, live URL) and depth (LangGraph, pgvector, tracing, re-ranking upgrade path) simultaneously. For the target buyers (non-technical or lightly technical Upwork clients), breadth without depth reads as overbuilt and hard to trust.

**Cut or reduce to README paragraphs:**
- Zendesk HTTP stub — remove entirely
- Email simulation entry point — replace with a one-paragraph README section titled "Extending to Additional Channels" describing the adapter interface. If a second channel is kept, make it a Slack slash-command hitting the same API endpoint (doubles as proof the escalation webhook works)
- 50-question eval — reduce to 25–30 questions; with 15 documents, 50 risks repetitive questions that inflate scores. 25 high-quality questions with adversarial cases is more credible than 50 with filler.
- Multi-LLM gateway with cost tracking — either scope accurately (LangChain abstraction + logging decorator) or pick one LLM and document the swap as a config change

**Minimum viable version that still converts Upwork buyers:**
- Single LLM (Claude or GPT-4o, pick one, or use LangChain abstraction)
- LangGraph pipeline: retrieve → grade → generate → cite/refuse → escalate
- Supabase + pgvector with 15 synthetic documents
- Web chat widget only (single entry point), with citation display and refusal demonstration
- One real Slack webhook as escalation (consistent live and Loom, routed to demo workspace)
- LangSmith tracing with correct span metadata
- 25–30 question eval with published sub-scores
- GCP Cloud Run deployment with keep-alive strategy documented
- 2-minute Loom, README (two-zone structure), one-page case study

---

### Theme 11: Buyer Comprehension Requires Plain-English Translation Throughout

**Lenses:** comprehension (primary)

Non-technical Upwork buyers cannot evaluate what they cannot understand. Several concepts need plain-English treatment on every buyer-facing surface (Loom, case study, landing copy in the widget itself):

- **"RAG"** — Never use the acronym without first saying "your customer asks a question, the AI finds the right answer from your documents and shows you exactly which document it came from." Introduce "RAG" in parentheses afterward.
- **"Citations"** — Specify the visual treatment: document title + a short excerpt shown inline below the answer. The Loom must show a user clicking or hovering a citation and seeing the source text. Case study plain English: "Every answer includes the name of the document it came from so your team can verify it."
- **"Refusal path"** — Show it explicitly in the Loom with the bot saying something like "I don't have a confident answer for that — here's how to reach a human." Case study must name this: "the system will not guess." The eval score must report refusal accuracy separately.
- **"Modular and swappable"** — Case study translation: "Each component — the AI model, the document database, and the notification system — can be replaced without rebuilding the whole system." The README must include a swappability matrix table (component / current / example swap / why you'd swap).
- **Stubbed escalation** — The live demo widget must display a visible label at the point of escalation trigger: "Escalation is simulated in this demo — no real Slack message is sent." The Loom must narrate the difference between demo-mode and production-mode behavior.
- **Fictional company framing** — The Loom must include an explicit narrated bridge: "This demo uses customer support documents, but the same approach applies directly to HR handbooks, internal wikis, or product knowledge bases." The case study should name the three target verticals so each buyer type can see themselves.
- **Loom pacing** — 2 minutes is tight for a feature tour. Structure the Loom as a single user journey (one customer scenario from question to answer to escalation) rather than a feature checklist. Citations, refusal, and escalation must be encountered naturally within that journey.

---

### Theme 12: Inventive Opportunities (High-Leverage Pivots)

**Lenses:** inventive-catalyst (primary)

The following pivots resolve contradictions rather than managing them:

**Highest-leverage: Vertical Switcher UI (resolves specificity vs. generality, makes modularity buyer-visible) — IN SCOPE**
Add a three-option toggle in the chat widget header (Customer Support / HR Portal / Internal IT). Each option swaps the active document corpus and system persona. The LangGraph graph is identical; only the ingested documents change. This makes modularity viscerally visible to a non-technical buyer in under three seconds during the Loom. It also eliminates the fictional-company-framing ambiguity problem: every vertical buyer can see themselves without translation. Implementation cost: three document corpora (45 total synthetic documents, still within free-tier limits), one UI control, one state variable. Requires testing each corpus independently to avoid cross-corpus hallucinations.

Synthetic documents for all three corpora will be generated as part of the build. The corpora map as follows: Customer Support → SaaS product billing/onboarding/features/troubleshooting (original scope); HR Portal → employee handbook, leave policy, benefits FAQ, onboarding checklist; Internal IT → helpdesk procedures, software access request policy, VPN setup guide, incident escalation runbook.

**Highest-risk unresolved item: Cold Start for Loom Recording**
The Loom must show a first-message response within two seconds. This requires deliberate pre-warming before the recording session. This is a blocker for recording quality, not just a production concern.

**Live eval harness as public service (converts eval from credential to trust-building mechanism)**
Expose the eval harness as a live endpoint where visitors submit questions and see scored answers in real time. The 50-question set becomes the seed dataset. Add a public leaderboard showing aggregate pass rates across model versions over time. Titles structured as comparisons ("LangGraph RAG: Claude vs GPT-4o benchmark") index well and get shared in AI/ML practitioner communities. This converts the portfolio piece from an outbound proposal artifact into an inbound lead generation asset.

**Demo Slack workspace for escalation (eliminates stubbed/real split entirely)**
Route all escalation events to a dedicated, public demo Slack workspace (free personal workspace). The live URL and the Loom demonstrate identical behavior. A buyer can open the Slack workspace link in the case study and see messages arriving in real time, which is stronger proof than a Loom recording of a scripted result.

**Rate-limit and prompt injection protection for a public demo URL**
If the demo receives real traffic, add a per-IP rate limiter as FastAPI middleware (under 20 lines). Without it, a public URL with two live LLM API credentials is an abuse target.

---

## Open Design Decisions to Resolve Before Implementation

These are unspecified choices the concept leaves open. Each one, if unresolved, requires the developer to make an independent design decision mid-implementation.

| Decision | Options | Recommendation |
|---|---|---|
| Python web framework for chat widget | ~~FastAPI, Flask, Gradio, Streamlit~~ | **Decided: FastAPI + minimal HTML/JS** |
| Chat widget frontend technology | ~~Vanilla JS, React, Gradio/Streamlit~~ | **Decided: Vanilla JS** with WebSocket; minimal dependencies |
| LLM gateway interface | ~~Custom class, LangChain BaseChatModel wrapper, `init_chat_model`~~ | **Decided: LangChain `init_chat_model` + `@traceable` logging decorator.** Local: Ollama. Demo: Gemini Flash (free tier). Prod swap: Claude/GPT-4o (one config line) |
| Session persistence (multi-turn memory) | ~~LangGraph PostgreSQL checkpointer (Supabase), Redis, in-memory~~ | **Decided: PostgreSQL checkpointer via same Supabase connection** |
| Eval metric | ~~ragas, G-Eval, LLM-as-judge, human review, exact match~~ | **Decided: ragas** (faithfulness + answer relevancy) for answerable questions; custom binary scoring for refusal accuracy, escalation accuracy, and citation precision |
| Supabase chunk schema | (unspecified) | `doc_id TEXT`, `source_filename TEXT`, `section_title TEXT`, `chunk_index INT`, `content TEXT`, `embedding vector(768)` with HNSW index |
| Eval question count | ~~50 (stated) vs 25–30~~ | **Decided: 25–30 questions total**, combined across all three corpora |
| Vertical switcher | ~~Single corpus vs three corpora~~ | **Decided: three corpora** — Customer Support / HR Portal / Internal IT; synthetic documents to be generated |

---

## Build Order

The following sequencing, synthesized from the implementation-readiness lens, minimizes rollback surface and ensures each milestone produces a testable artifact:

1. **Lock all schemas first** (zero-code): state `TypedDict`, `AgentInput` canonical schema, chunk metadata frontmatter, gateway interface, `UserMessage` input/output contract. These are design decisions every subsequent component depends on.
2. **Secrets scaffolding**: extend `.gitignore`, write `.env.example`, configure local `python-dotenv` loading.
3. **Ingestion pipeline**: 15 synthetic docs with YAML frontmatter, chunked and embedded into Supabase with HNSW index. Validate with a raw SQL similarity query before any LangGraph code.
4. **Core LangGraph pipeline**: retrieve → grade → generate → cite/refuse → escalate nodes, with LLM gateway wired in. No UI, no channel adapters. Validate with direct Python calls.
5. **25–30 question eval harness** against the pipeline from step 4. Lock the gold-answer file and produce the first baseline score. No further changes until this score is established.
6. **Escalation node** with `build_escalation_handler(config)` factory and `ESCALATION_MODE` environment variable.
7. **Web chat widget** (FastAPI + minimal HTML/JS, citation display, refusal display, escalation confirmation label).
8. **LangSmith tracing** with all required span metadata (request_id, channel tag, similarity scores, gateway routing, refusal flag, escalation outcome).
9. **GCP Cloud Run deployment**: Dockerfile, Secret Manager wiring, `--min-instances=1`, `/health` endpoint, keep-alive scheduler.
10. **Loom recording** with pre-warmed container, `ESCALATION_MODE=slack` pointing to demo workspace.
11. **Case study** written against the locked eval score, two-zone README finalized.
12. *(Optional, if time allows)* Vertical switcher UI with two additional document corpora.

---

## Repository Structure

Recommended directory layout (synthesized from structural lens):

```
rag-demo/
  data/
    corpus/               # 15 synthetic docs, organized by category subfolder
      billing/
      onboarding/
      features/
      troubleshooting/
    eval/
      eval_dataset.json   # 25-30 questions with gold_answer, expected_path, etc.
  docs/
    case-study.md
    architecture.md       # Mermaid graph diagram
  src/
    agent/
      graph.py            # LangGraph StateGraph definition
      state.py            # TypedDict with all required state keys
      nodes/              # retrieve.py, grade.py, generate.py, check_confidence.py, escalate.py, refuse.py
    channels/
      base.py             # AgentInput canonical schema + adapter interface
      web.py
      email.py            # (optional or stubbed to README)
    gateway/
      router.py           # build_llm() factory
      cost_tracker.py     # @traceable logging decorator
    retrieval/
      embedder.py         # build_embedder() factory
      vector_store.py     # build_vector_store() factory
    escalation/
      handler.py          # build_escalation_handler() factory
      slack_handler.py
      stub_handler.py
    config.py             # single config loader, typed dataclass
  config/
    config.yaml           # behavior config with # SWAP GUIDE comments
    config.example.yaml   # safe to commit, no secrets
  scripts/
    ingest.py
    eval.py
  deploy/
    Dockerfile
  .env.example
  pyproject.toml
  README.md
```

---

## README Structure

Two-zone layout (synthesized from structural and comprehension lenses):

**Zone 1 (lines 1–60, marketing):**
- One-sentence plain-English description (no acronyms; "RAG" in parentheses after)
- Badge row: live demo link, Loom embed, eval score badge
- "What This Demo Proves" (3 bullets, plain English)
- Lightweight Mermaid architecture diagram
- Swappability matrix table (component / current / example swap / why)
- Explicit statement of target verticals: customer service, HR, internal tooling

**Divider: `## For Developers`**

**Zone 2 (lines 61+, technical):**
- Prerequisites and quick-start commands
- Environment variable reference (all required keys with descriptions)
- Node-by-node graph walkthrough with interface contracts
- Eval results table with sub-scores (answer quality, refusal accuracy, escalation accuracy, citation precision)
- "How to adapt" section: exactly which two files a developer changes to point the system at their own documents and LLM provider
- Hosting trade-offs section: cold start behavior, Supabase pause, min-instances cost

---

## Case Study Structure

Three sections (synthesized from zoom-out and structural lenses):

1. **Problem** (1 sentence): what a real buyer's pain looks like
2. **Architecture decisions**: what was built, what was explicitly left out and why, one sentence per choice
3. **Results**: eval sub-scores, latency figure, one cost figure, a CTA to live URL and Upwork profile

Frame as "production-ready pattern with a demo implementation" — not "demo." Include a "cost to adapt" paragraph naming the two files a developer would change to point the system at their own documents.

Keep in `docs/case-study.md` in the repo so it doubles as a browsable artifact for technical buyers who land on the GitHub page from a proposal.

---

## Risk Summary

| Risk | Severity | Primary Mitigation |
|---|---|---|
| Supabase free tier pause (20–30s resume) | Resolved | 72-hour Cloud Scheduler keep-alive ping (free); document pause behavior in README |
| Cloud Run cold start (10–20s first request) | Resolved | No min-instances (cost decision); loading state in widget; plain-English disclaimer in README; pre-warm before Loom |
| Stubbed vs. real escalation split | Resolved | Single code path; real webhook to demo Slack workspace; public join link in README/case study/widget |
| `.gitignore` missing `.env` | Blocker | Extend before first dependency commit |
| LLM gateway invisible in LangSmith | Blocker | `@traceable` decorator on all gateway calls |
| Similarity scores not logged in traces | Blocker | `similarity_score` in `retrieved_chunks` state key |
| Embedding dimension lock-in | Blocker | Document as fixed constraint, not swappable |
| LangGraph state schema undefined | Blocker | Define TypedDict before writing any node |
| Eval questions self-referential | Major | Author questions before building the system |
| Multi-channel sync/async mismatch | Major | Reduce to adapter pattern in README, or implement email as Cloud Tasks queue |
| Multi-LLM gateway overclaim | Major | Scope accurately via LangChain abstraction + logging decorator |
| LangSmith trace quota exhaustion | Major | Default `LANGSMITH_TRACING=false` in eval harness |
| Citation UI undefined | Major | Specify: title + excerpt inline below answer |
| Refusal behavior invisible to buyers | Major | Show explicitly in Loom; report refusal accuracy in eval sub-scores |
| "RAG" jargon on buyer-facing surfaces | Major | Plain-English opener on every buyer-facing surface |
| Loom pacing (too many features, 2 min) | Nit | Single user journey, not a feature tour |
| 50-question eval with filler questions | Nit | Reduce to 25–30 with adversarial distribution |

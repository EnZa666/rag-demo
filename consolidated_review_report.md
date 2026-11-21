# Consolidated Review Report — RAG Customer Support Demo

**Target:** `docs/designs/rag-demo.md`
**Date:** 2026-11-21
**Stages:** 5 (Zoom Out + Inventive Catalyst), 6 (Comprehension), 7 (Critic), 8 (Intermediate Zoom Out), 9 (Implementation Readiness)
**GoldfishContext:** `concepts_brief.md`

---

## Executive Summary

The design is architecturally coherent at the system level. Technology choices are consistent, the build ordering is correctly sequenced, and the factory pattern for provider swappability is sound. Two architecture decisions require resolution before implementation begins. After those are resolved, 10 blockers in the Detailed Implementation Plan need corrections to `docs/designs/rag-demo.md` before the document can be handed to an implementer without ambiguity.

| Severity | Feature Spec (Stages 5–8) | Implementation Plan (Stage 9) | Total |
|---|---|---|---|
| 🔴 Blocker | 2 | 10 | **12** |
| 🟡 Major | 15 | 18 | **33** |
| 🟢 Nit | 10 | 12 | **22** |
| **Total** | **27** | **40** | **67** |

> Stage-level counts include overlapping findings that are consolidated in this report. The deduplication below reduces total unique action items to fewer.

---

## 🔴 Blockers

### Group A — Architecture Decisions (resolve before writing any Group 3–4 implementation items)

These two issues require an explicit authorial decision; no implementation fix can substitute.

---

#### A1. CUJ 3 / Escalation Scope Decision — 4 independent reviewers across 3 stages

**Convergence map:**

| Stage | Reviewer | Finding |
|---|---|---|
| 5 | egm-inventive-catalyst | M-1: Auto-escalation fires Slack without user consent |
| 5 | egm-zoom-out | check_confidence string-matching is fragile |
| 6 | Comprehension | Finding 1 (Blocker): No intent detection path for user-initiated escalation |
| 7 | egm-design | B1: check_confidence → uncertain → escalate contradicts CUJ 3 |
| 8 | egm-zoom-out | Blocker: CUJ 3 and topology are mutually exclusive |

**Root issue:** CUJ 3 (line 76) names two escalation triggers: (a) "clicked the escalation offer" and (b) "typed a request to speak with a person." The topology's only path to `escalate` is `check_confidence → uncertain`. Trigger (b) has no corresponding architecture component anywhere in the design. An implementer cannot satisfy both the CUJ and the topology as drawn.

**Decision required — choose one:**

- **Option A (simpler):** Remove trigger (b) from CUJ 3. Replace "typed a request to speak with a person" with "clicked the escalation offer shown in a refusal response." Keep the existing topology. Zero new scope.
- **Option B (more capable):** Add a pre-graph intent routing step as a named node in the topology. Add it as a new implementation item in Group 4. Specify the detection mechanism (keyword match or LLM intent classifier).

**Secondary fix (regardless of option chosen):** Route `check_confidence → uncertain` to `refuse` (not `escalate`). The refusal node already surfaces the escalation offer as a user choice. Automatic Slack escalation on low confidence fires unsolicited messages during buyer testing and during every eval run. Escalation fires only when the user accepts the offer (CUJ 3).

---

#### A2. Polymorphic Document Ingestion Is Undeclared Scope

**Convergence map:**

| Stage | Reviewer | Finding |
|---|---|---|
| 5 | egm-zoom-out | Blocker: Five parsers + four heavy libraries for a 45-file Markdown corpus |
| 5 | egm-inventive-catalyst | Major: Ingestion libs in serve container compound cold start |
| 7 | egm-design | B2: Polymorphic ingestion absent from concepts brief; line 57's claim is false |

**Root issue:** Lines 269–318 introduce five parser classes, `ParserFactory`, `ParsedDocument`, and four heavy dependencies (pymupdf, python-docx, pandas, openpyxl). Every corpus document specified in this design is a Markdown file. The `/admin/upload` endpoint that would use this stack saves files to Cloud Run's ephemeral filesystem and runs ingestion synchronously on the event loop. Neither feature appears in Goals, Non-Goals, or any CUJ.

**Decision required — choose one:**

- **Option A:** Remove polymorphic ingestion and `/admin/upload` from this design. Keep only `MarkdownParser`. Move the four libraries to a pyproject.toml `[ingestion]` extra. Note in the README that additional format parsers can be added for clients with non-Markdown corpora.
- **Option B:** Accept polymorphic ingestion as deliberate scope, update line 57 to remove the false "all decisions resolved in brainstorm" claim, add a decision log entry to the design, and move all ingestion libraries to a separate optional dependency group so they do not enter the serve container.

---

### Group B — LangGraph Checkpointer Infrastructure (Stage 9: B-1, B-2, B-4)

These four issues form a cluster that will prevent the LangGraph checkpointer from functioning at all.

---

#### B1. psycopg2-binary Is Incompatible with the LangGraph Checkpointer; langgraph-checkpoint-postgres Is Missing
**Source:** Stage 9 CD-5 | **Affected:** `pyproject.toml` (line 460)

The LangGraph PostgreSQL checkpointer ships in `langgraph-checkpoint-postgres`, which requires `psycopg[binary]>=3.1.1` (psycopg3). The plan lists `psycopg2-binary` (psycopg2) — a different package with a different import path. `langgraph-checkpoint-postgres` is not listed at all.

**Fix:** Remove `psycopg2-binary`. Add `psycopg[binary]>=3.1.1` and `langgraph-checkpoint-postgres` to Core dependencies.

---

#### B2. Checkpointer Migration Missing the checkpoint_blobs Table
**Source:** Stage 9 CD-6 | **Affected:** `migrations/002_create_checkpointer_tables.sql` (line 532)

LangGraph 0.2+ requires three tables: `checkpoints`, `checkpoint_blobs`, and `checkpoint_writes`. The plan describes two. The missing `checkpoint_blobs` table causes a database error on the first checkpointer write.

**Fix:** Replace the hand-authored migration description with: "Generate migration SQL from the installed LangGraph version using `PostgresSaver.setup()` or by extracting from `langgraph-checkpoint-postgres` source at the pinned version."

---

#### B3. Direct PostgreSQL Connection String Missing from Secrets List
**Source:** Stage 9 CD-4 | **Affected:** `.env.example` (line 452)

`SUPABASE_URL` is the REST API base URL. The LangGraph checkpointer is a psycopg client requiring a direct PostgreSQL connection string (`postgresql://postgres:<password>@db.<project>.supabase.co:5432/postgres`). No variable for the direct database URL exists in the plan.

**Fix:** Add `SUPABASE_DB_URL` to `.env.example` with a comment: "Direct psycopg connection string from Supabase Settings → Database. Different from SUPABASE_URL." Update `src/config.py`.

---

#### B4. check_confidence: Node vs. Conditional Edge Contradiction; Algorithm Unspecified

**Convergence map:**

| Stage | Reviewer | Finding |
|---|---|---|
| 5 | egm-zoom-out | Major: String-matching on LLM output is fragile |
| 5 | egm-inventive-catalyst | Major: Triple-redundant refusal detection |
| 6 | Comprehension | Finding 2 (Major): LangGraph conditional edges cannot write to state |
| 7 | egm-design | Major: Algorithm unspecified |
| 9 | ST-1 | Blocker: File path under nodes/ contradicts "not a node" |
| 9 | IR-8, ST-2 | Major: confidence float formula not specified |

The `check_confidence` specification contains four simultaneous contradictions:
1. Called "Conditional edge function (not a node)" but `src/agent/nodes/check_confidence.py` places it under `nodes/`
2. Described as writing `state["confidence"]` — impossible if it is a conditional edge function
3. Algorithm is "checks state['answer'] for refusal phrases" — fragile string matching when structured signals are already in state
4. Routes to `escalate` on uncertainty — contradicts CUJ 2 (see A1)

**Fix (all four points):**
- Move to `src/agent/routing/check_confidence.py` (or inline in `graph.py`)
- If `confidence` float tracing is required, it must be a node: convert to a node that writes `state["confidence"]` and then returns a routing signal via a downstream conditional edge
- Specify the algorithm: `state["confidence"] = max(chunk["similarity_score"] for chunk in state["retrieved_chunks"]) if state["retrieved_chunks"] else 0.0`; route `uncertain` when `len(state["citations"]) == 0`
- Route `uncertain` to `refuse` (not `escalate`) — see A1

---

### Group C — LangGraph Node Wiring (Stage 9)

---

#### C1. LangGraph Node Dependency Injection Mechanism Is Undefined
**Source:** Stage 9 IR-1 | **Affected:** Group 4 node files (lines 550–577)

LangGraph nodes are plain functions `(state: AgentState) -> dict`. They have no constructor. The plan specifies that nodes call injected dependencies (embedder, vector store, LLM) but never specifies the injection mechanism.

**Fix:** Specify the factory pattern. Each node module exposes `make_{node_name}_node(config: AppConfig, embedder, vector_store, llm) -> Callable[[AgentState], dict]`. `graph.py` calls these factories at startup and passes the resulting callables to `add_node`.

---

#### C2. grade_relevance and check_confidence File Placement Contradicts Their Own Descriptions
**Source:** Stage 9 ST-1; corroborates Stage 5 nit, Stage 7 nit | **Affected:** Items 25, 27 (lines 554–565)

Both files appear under `src/agent/nodes/` in the plan, but their descriptions say "(Conditional edge function, not a node)" and `graph.py` (item 30) does not register them via `add_node`. An implementer following the file path will call `add_node()` for them, which is incorrect LangGraph usage.

**Fix:** Move both to `src/agent/routing/` or document them inline in `graph.py`. Update item 30 to show the `add_conditional_edges` call pattern explicitly.

---

#### C3. request_id Absent from AgentState TypedDict
**Source:** Stage 9 CD-1 | **Affected:** `src/agent/state.py` (line 471), `cost_tracker.py` (line 604), `web.py` (line 616)

The cost tracker and WebSocket response both reference `state["request_id"]`. The `AgentState` TypedDict in the Technical Plan lists 10 keys; `request_id` is not among them. `state.py` is told to transcribe exactly those keys.

**Fix:** Add `request_id: str` to the `AgentState` TypedDict definition. Document that the web channel adapter generates it as a UUID before invoking the graph.

---

### Group D — Retrieval API Surface Mismatches (Stage 9)

---

#### D1. VectorStore.upsert Does Not Exist in the LangChain API
**Source:** Stage 9 IR-6, CD-2 | **Affected:** `scripts/ingest.py` (line 524)

LangChain's `VectorStore` base class and `SupabaseVectorStore` have `add_texts` and `add_documents`, not `.upsert()`. Calling `.upsert()` raises `AttributeError`.

**Fix:** Replace `VectorStore.upsert` with `add_documents`. Add a pre-ingestion delete step for existing `doc_id` chunks (for re-ingestion correctness). Specify the deduplication key.

---

#### D2. similarity_search_with_score Called with Pre-Computed Embedding Instead of Query String
**Source:** Stage 9 CD-3 | **Affected:** `src/retrieval/vector_store.py` (line 519), `retrieve.py` (line 552)

`VectorStore.similarity_search_with_score(query: str, k: int)` takes a raw query string. The plan specifies passing a pre-computed float vector, which produces silently wrong results or a type error.

**Fix (choose one):** (a) Delete the separate embedding step in `retrieve.py` and pass `state["query"]` directly to `similarity_search_with_score`. Or (b) define a custom wrapper method on the `VectorStore` instance that accepts a pre-computed vector and returns `(Document, float)` tuples. Specify the chosen path.

---

### Group E — Missing Type Definitions (Stage 9)

---

#### E1. LLM Response Citation Format Not Specified
**Source:** Stage 9 IR-2 | **Affected:** `src/agent/nodes/generate.py` (lines 558–561)

The generate node "parses the response to extract the answer text and citation references" but never defines the citation format the LLM must produce. Options (numbered references, inline title markers, XML tags, structured JSON, trailing "Sources:" section) require completely different parsers and system prompt templates.

**Fix:** Specify the prompt template and citation format. Example: "The system prompt includes: 'After your answer, list citations as: `Sources: [Document Title — Section Name]` for each passage used.' The parser splits on `'Sources:'` and parses each bracketed citation from the second half."

---

#### E2. EscalationPayload and EscalationResult Types Not Defined Anywhere
**Source:** Stage 9 IR-3 | **Affected:** Group 5, Items 31–33 (lines 584–593)

`EscalationPayload`, `EscalationResult`, and `EscalationError` are referenced across Items 31–33 but no file is assigned to define them. Their structure (dataclass, TypedDict, Pydantic) is unspecified.

**Fix:** Add `src/escalation/types.py` as a new implementation item. Define explicit field lists and types for all three. Include `EscalationError` as a custom exception class.

---

## 🟡 Majors

The following are consolidated, deduplicated, and ordered by impact. Source references are abbreviated.

---

### Feature Spec Majors (Stages 5–8)

| # | Issue | Source | Affected Lines |
|---|---|---|---|
| FS-M1 | Missing Risks & Mitigations section. Concepts brief risk table (embedding dimension lock-in, eval harness triggering live Slack escalations, schema migration, cross-corpus contamination) did not migrate into the design. | Stage 7 egm-design + egm-structural | Full document |
| FS-M2 | Auto-escalation triggers real Slack during eval runs. The eval dataset includes ~3 `should_escalate: true` questions. Running `eval.py` against the deployed URL fires real webhooks. | Stage 7 egm-design | 346–370 |
| FS-M3 | Health endpoint performs no database query; keep-alive will not prevent Supabase pause. `{"status": "ok"}` does not reset Supabase's inactivity timer. | Stage 5 inventive-catalyst | 337–344, 429–432 |
| FS-M4 | Cross-corpus transcript contamination when user switches vertical. Session keyed on `session_id` only; transcript from Customer Support vertical bleeds into HR Portal queries. | Stage 5 inventive-catalyst | 322–323, 171 |
| FS-M5 | `fallback_triggered` trace field implies multi-LLM fallback that was explicitly cut in concepts brief Theme 3. Will always be `false`. | Stage 5 zoom-out + Stage 7 egm-design | 329, 604 |
| FS-M6 | "No layer holds persistent in-memory state" — false. The FastAPI process holds loaded config, factory-constructed clients, graph object, and connection pools. | Stage 7 egm-style | 99 |
| FS-M7 | "stable public URL" misrepresents availability. Document itself documents 10–50 second cold-start latency. | Stage 7 egm-style | 38 |
| FS-M8 | "removes this problem" — overclaim. The antecedent is three distinct problems; the agent addresses two substantively, one partially. | Stage 7 egm-style | 25 |
| FS-M9 | "without measurable quality improvement" (LlamaIndex) — uncalibrated. No measurement is described. | Stage 7 egm-style | 418 |
| FS-M10 | Transcript ownership split between `refuse.py` and `web.py` with no coordination rule. May produce duplicate entries in state. | Stage 6 Comprehension | Items 28, 37 |
| FS-M11 | `eval.py` add `--stub-escalation` flag requirement. Needed to prevent live Slack fires during eval. | Stage 7 egm-design | 346–370 |
| FS-M12 | check_confidence algorithm underspecified (also captured as Blocker B4; listed here for the fix specification) | Stages 5, 6, 7, 9 | 145–153, 169 |
| FS-M13 | `init_chat_model` provider name format mismatch. Config values like `google/gemini-2.0-flash` will raise `UnknownProvider`. Should be `model_provider="google_genai"`, `model="gemini-2.0-flash"`. | Stage 9 CD-7 | 196–200, 600, 684 |
| FS-M14 | Eval script uses HTTP but only a WebSocket endpoint is defined. `requests`/`httpx` cannot connect to `WebSocket /ws/{session_id}`. Add `POST /chat` to `app.py`. | Stage 9 IR-7 | 648, 612 |
| FS-M15 | No dependency versions pinned. `ragas` + `langgraph` + `langchain-google-genai` + `datasets` have documented version matrix conflicts. | Stage 9 CD-12 | 460 |

---

### Implementation Plan Majors (Stage 9)

| # | Issue | Affected Lines |
|---|---|---|
| IP-M1 | `RecursiveCharacterTextSplitter` measures `chunk_size` in characters, not tokens. Specifying "400–600 tokens" is inconsistent. Use `chunk_size=2000, chunk_overlap=200` (characters). | 512 |
| IP-M2 | `ParsedDocument.sections: list[str]` has no structured way to carry section titles, forcing the Chunker to parse titles from first lines. Change to `list[tuple[str, str]]` or a `Section` dataclass. | 302–307, 512 |
| IP-M3 | `graph.py invoke(agent_input, config: AppConfig)` — the `config` parameter name collides with LangGraph's own `RunnableConfig` parameter. Rename to `app_config`. | 576 |
| IP-M4 | No test for `check_confidence` conditional edge — the most brittle routing component. Add `tests/test_check_confidence.py`. | 680–705 |
| IP-M5 | Per-group validation gates missing. "Locally validated" is undefined per group; only end-to-end verification exists. Add a 1–3 line validation gate per group. | 440, 708–718 |
| IP-M6 | Cloud Run secret injection mechanism not described. Add `gcloud run deploy --set-secrets` command. Confirm `src/config.py` reads from `os.environ` when no `.env` is present. | 654–656 |
| IP-M7 | Rate limiter library not specified. `fastapi-limiter` requires Redis; `slowapi` does not. Specify `slowapi` and add to `pyproject.toml`. | 612 |
| IP-M8 | Dockerfile `libmupdf-dev` incorrect for PyMuPDF ≥ 1.20 (self-contained wheel). Remove it. | 657 |
| IP-M9 | `build_escalation_handler` description — second condition clause is grammatically incomplete. | 584 |
| IP-M10 | "via the checkpointer" conflates state mutation with persistence. Checkpointer snapshots state after nodes run; it does not mediate in-memory writes. | 616–617 |
| IP-M11 | HNSW undefined on first use; second use is in an operator-facing step. Expand: "HNSW (Hierarchical Navigable Small World) index." | 528, 711 |
| IP-M12 | SendGrid named as the production email integration path with no evidence. Remove the vendor name; use "email provider's inbound-parse webhook." | 619–620 |
| IP-M13 | "CTA" acronym undefined in a technical document. Replace with "a link to the live URL." | 676 |
| IP-M14 | Vague alternative authoring path for eval dataset. Either specify the alternate procedure or remove the parenthetical. | 643–645 |

---

## 🟢 Nits

Listed for completeness; none blocks implementation.

**Feature Spec Nits (Stages 5–8):**

| # | Issue | Affected Lines |
|---|---|---|
| N1 | grade_relevance and check_confidence appear in node table but are conditional edge functions — remove from table, move to edges/routing. | 145–152 |
| N2 | channels/email.py stub contradicts concepts brief Theme 10 (README paragraph, not a code file). Remove item 38. | 189–190, item 38 |
| N3 | Cold start NFR overstates latency when keep-alive is active. The 20–30 second Supabase resume time only applies if keep-alive has failed or demo idle > 7 days. | 430–431 |
| N4 | Adversarial eval questions not structurally distinct in JSON schema. Add `"adversarial": bool` field. | 350–367 |
| N5 | Tiered alternatives table missing per-row rejection rationale. | 380–395 |
| N6 | Implicit H4 headings in "Fixed Decisions" section (bold text instead of `####`). | 404, 408, 412, 416 |
| N7 | Inconsistent horizontal rule syntax (`---` vs 80-char dash strings). Standardize on `---`. | 7, 372, 420 |
| N8 | `concepts_brief.md` cross-reference uses a bare filename. Use `../../concepts_brief.md`. | 57 |
| N9 | "complementary, not competing" — marketing filler in Alternatives. | 396 |
| N10 | "not permanent exclusions" — double negative. Replace with "can be upgraded or swapped." | 376 |
| N11 | "Behaviour" (British) — inconsistent with otherwise American English. Change to "Behavior." | 341, 430 |
| N12 | Unscored cross-vertical boundary tests consume 2 of 25–30 eval slots without contributing to any sub-score. Remove; corpus isolation is covered by `tests/test_retrieve.py`. | 644 |

**Implementation Plan Nits (Stage 9):**

| # | Issue | Affected Lines |
|---|---|---|
| N13 | `config.yaml` full key hierarchy not shown. Add a minimal YAML skeleton to item 3. | 455–457 |
| N14 | `ChannelAdapter.normalise raw_input` missing type annotation. Annotate as `Any`. | 476 |
| N15 | `fallback_triggered` span field always false; no fallback mechanism exists. Remove it. | 604 |
| N16 | Dockerfile excludes `scripts/` without explanation. Add a comment. | 656 |
| N17 | `LANGSMITH_TRACING` absent from `.env.example`. Add it with a quota warning. | 452 |
| N18 | `--drop-and-recreate` DDL source unspecified. State that it reads and executes `migrations/001_create_chunks_table.sql`. | 524 |
| N19 | Cron `0 0 */3 * *` fires every 48–72 hours, not every 72 hours as described. Use Cloud Scheduler rate-based `every 72 hours`. | 660 |
| N20 | Static analysis scope (`ruff check src/`) excludes `tests/` and `scripts/`. | 717 |
| N21 | "Official" (migration SQL reference) — uncalibrated. Use "published." | 532 |
| N22 | "fully scaling down" — redundant. Cloud Run either reaches zero or it doesn't. | 660 |

---

## Traceability Matrix

Maps each consolidated action item to its raw source findings across stages.

| Action Item | Stage 5 | Stage 6 | Stage 7 | Stage 8 | Stage 9 |
|---|---|---|---|---|---|
| A1: CUJ 3 scope decision | ZO-Major-3, IC-M1 | F1-Blocker | B1-Blocker | Blocker | — |
| A2: Remove polymorphic ingestion | ZO-Blocker, IC-M4 | — | B2-Blocker | — | — |
| B1: psycopg3 + checkpoint package | — | — | — | — | CD-5, B-1 |
| B2: checkpoint_blobs migration | — | — | — | — | CD-6, B-2 |
| B3: SUPABASE_DB_URL secret | — | — | — | — | CD-4, B-4 |
| B4: check_confidence respecify | ZO-Major-2, IC-M5 | F2-Major, F3-Major | M4-Major | cross-stage synthesis | IR-8, ST-1, ST-2 |
| C1: Node DI mechanism | — | — | — | — | IR-1, B-7 |
| C2: grade_relevance/check_confidence paths | ZO-Nit-1 | — | N1-Nit | — | B-10, ST-1 |
| C3: request_id in AgentState | — | — | — | — | CD-1, B-6 |
| D1: VectorStore.add_documents | — | — | — | — | IR-6, CD-2, B-5 |
| D2: similarity_search_with_score signature | — | — | — | — | CD-3, B-3 |
| E1: LLM citation format | — | — | — | — | IR-2, B-8 |
| E2: EscalationPayload types | — | — | — | — | IR-3, B-9 |
| FS-M1: Risks & Mitigations section | — | — | M1 (design+structural) | cross-stage | — |
| FS-M2: eval --stub-escalation flag | IC-M1 | — | M3 | — | — |
| FS-M3: /health database probe | IC-M3 | — | — | — | — |
| FS-M4: Cross-corpus transcript isolation | IC-M2 | — | — | — | — |
| FS-M5: Remove fallback_triggered | ZO-Nit-3 | — | M2 | — | IR-14, N-3 |
| FS-M13: init_chat_model provider format | — | — | — | — | CD-7, M-1 |
| FS-M14: POST /chat endpoint | — | — | — | — | IR-7, M-2 |
| FS-M15: Dependency version bounds | — | — | — | — | CD-12, M-9 |

---

## Recommended Fix Order

Resolve in this sequence before handing the document to an implementer:

1. **A1 — CUJ 3 scope decision** (10 minutes of authorial decision; unblocks A1-related majors)
2. **A2 — Polymorphic ingestion decision** (scope cut; simplifies Groups 3–4 and the Dockerfile)
3. **B1–B3 — Checkpointer cluster** (four document edits; prevents build-breaking infrastructure failure)
4. **B4 — check_confidence respecify** (one rewrite of items 25–27 and the topology table)
5. **C1–C3, D1–D2, E1–E2** — Remaining blockers (targeted edits to specific items)
6. **FS-M1 — Add Risks & Mitigations section** (migrate concepts brief risk table)
7. **FS-M2–FS-M15** — Remaining feature-spec majors
8. **IP-M1–IP-M14** — Implementation plan majors
9. **N1–N22** — Nits (style and formatting)

---

*Review conducted with EGM Uninterrupted Full Flow (5 stages, 10 specialized Goldfish reviewers)*

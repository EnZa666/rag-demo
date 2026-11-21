# Implementation Readiness Report

**Target:** `D:\GitHub\rag-demo\docs\designs\rag-demo.md` (Lines 438–722 — Detailed Implementation Plan)
**Stage:** 9 — Implementation Readiness Test
**Reviewers:** egm-implementation-readiness, egm-codebase-details, egm-style

---

## Reviewer Status

| Reviewer | Status |
|---|---|
| `egm-implementation-readiness` | completed |
| `egm-codebase-details` | completed |
| `egm-style` | completed |

---

## Implementation Readiness Findings

### IR-1 — LangGraph Node Dependency Injection Mechanism Is Undefined
- **Severity:** Blocker
- **Affected Scope:** Lines 550–577 (Group 4: Items 24–30, all node files)
- **Description:** LangGraph nodes are plain Python functions with signature `(state: AgentState) -> dict`. They have no constructor and cannot receive injected dependencies the way a class instance can. The plan specifies that `retrieve.py` calls the injected embedder and `generate.py` calls the LLM gateway, but never specifies the injection mechanism. Valid options (closures, `functools.partial`, module-level singletons, `RunnableConfig`, DI container) have meaningfully different consequences for testability and graph compilation.
- **Recommendation:** Specify the injection mechanism. The simplest consistent approach: each node module exposes a factory function `make_{node_name}_node(config: AppConfig, embedder, vector_store, llm) -> Callable[[AgentState], dict]`. `graph.py` calls these factories at startup and passes the resulting callables to `add_node`.

### IR-2 — LLM Response Citation Format Is Not Specified
- **Severity:** Blocker
- **Affected Scope:** Lines 558–561 (Item 26, `src/agent/nodes/generate.py`)
- **Description:** Item 26 says the node "Parses the response to extract the answer text and citation references" and that the system prompt "instructs the LLM to cite each passage used." The exact citation format the LLM is expected to produce is never defined. Options (numbered references, inline title markers, XML tags, structured JSON, trailing "Sources:" section) require completely different parsing implementations and system prompt templates.
- **Recommendation:** Specify the prompt template and citation format. Example: "The system prompt includes: 'Answer using only the provided passages. After your answer, list citations as: Sources: [Document Title — Section Name] for each passage used.' The parser splits on `'Sources:'`, strips the answer text, and parses each bracketed citation from the second half."

### IR-3 — EscalationPayload and EscalationResult Types Are Not Defined
- **Severity:** Blocker
- **Affected Scope:** Lines 584–593 (Group 5: Items 31–33)
- **Description:** `EscalationPayload` and `EscalationResult` are referenced throughout Items 31–33 but no file in the plan is assigned to define these types. Fields are only partially described across different items. Whether they are `dataclass`, `TypedDict`, `Pydantic BaseModel`, or `NamedTuple` is unspecified — a choice that affects serialization and LangSmith trace metadata. `EscalationError` is referenced in Item 33 but assigned no file.
- **Recommendation:** Add a file entry for `src/escalation/types.py` listing the exact fields and types for `EscalationPayload`, `EscalationResult`, and `EscalationError` as a dataclass or Pydantic model.

### IR-4 — Per-Group Acceptance Criteria Are Missing
- **Severity:** Major
- **Affected Scope:** Line 440 (opening statement), Lines 708–718 (Verification Plan)
- **Description:** The plan states "Each group must be complete and locally validated before the next group begins" but provides no definition of what that means per group. The Verification Plan is a single end-to-end checklist for the full system. No intermediate testable gates exist for Groups 1–3, which means a Supabase schema mismatch discovered mid-Group 4 has no defined rollback surface.
- **Recommendation:** Add a one- to three-line "Validation Gate" to each group. Examples: Group 1 — "`git status` shows no `.env` tracked"; Group 2 — "Python import of `state.py` succeeds"; Group 3 — "`python scripts/ingest.py --corpus-id customer_support` exits 0 and `SELECT COUNT(*) FROM chunks` returns > 50."

### IR-5 — Chunker Specifies Token Counts But Uses a Character-Based Splitter
- **Severity:** Major
- **Affected Scope:** Line 512 (Item 15, `src/ingestion/chunker.py`)
- **Description:** Item 15 specifies "400–600 tokens, 50-token overlap using LangChain's `RecursiveCharacterTextSplitter`." However, `RecursiveCharacterTextSplitter` measures `chunk_size` and `chunk_overlap` in characters by default. Passing `chunk_size=500` yields 500-character chunks, not 500-token chunks. Token-based splitting requires `RecursiveCharacterTextSplitter.from_tiktoken_encoder(...)` or a custom `length_function`, and the tokenizer to use is unspecified.
- **Recommendation:** Specify whether the split is character-based or token-based. For this stack, character-based is pragmatic: "Split at 1600–2400 characters (approximately 400–600 tokens at 4 chars/token) using `RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=200)`."

### IR-6 — VectorStore.upsert Is Not a Standard LangChain Method (see also CD-2)
- **Severity:** Major
- **Affected Scope:** Line 524 (Item 18, `scripts/ingest.py`)
- **Description:** LangChain's `VectorStore` base class does not define an `upsert` method. Standard methods are `add_documents` and `add_texts`. The deduplication key (presumably `doc_id + chunk_index`) and the conflict resolution strategy for re-ingestion are also unspecified.
- **Recommendation:** Replace `VectorStore.upsert` with the actual call. If using `langchain-community`'s Supabase vector store, call `SupabaseVectorStore.add_documents(chunks)` and add a pre-ingestion step that deletes existing rows for the given `doc_id`. Or use the Supabase client directly with `upsert=True` and state the deduplication key.

### IR-7 — Eval Harness Cannot Communicate with a WebSocket-Only API
- **Severity:** Major
- **Affected Scope:** Line 648 (Item 43, `scripts/eval.py`), Line 612 (Item 36, `src/api/app.py`)
- **Description:** Item 43 says `eval.py` "sends the question to the agent API (configurable base URL, defaults to `http://localhost:8000`)." However, the only conversational endpoint in `app.py` is `WebSocket /ws/{session_id}`. A CLI eval script using `requests` or `httpx` cannot connect to a WebSocket endpoint.
- **Recommendation:** Add a synchronous HTTP endpoint to `app.py`: `POST /chat` with body `{"query": str, "session_id": str, "corpus_id": str}` returning `{"answer": str, "citations": list, "refusal": bool, "escalated": bool, "request_id": str}`. The eval script uses this endpoint; the WebSocket endpoint serves the browser widget only.

### IR-8 — confidence Float Value Formula Is Not Specified (see also Style-2)
- **Severity:** Major
- **Affected Scope:** Lines 563–564 (Item 27, `src/agent/nodes/check_confidence.py`)
- **Description:** Item 27 states the node "writes `state['confidence']` as a float for tracing" but specifies no formula. The node returns `"confident"` or `"uncertain"` from a heuristic string match, so the value is binary at the routing level. No basis for a continuous float is provided. Options include 0.0/1.0 binary, normalized similarity score, citation-count ratio, or LLM self-scored confidence — each producing a different numeric range.
- **Recommendation:** Specify the formula. Simplest consistent approach: `state["confidence"] = max(chunk["similarity_score"] for chunk in state["retrieved_chunks"]) if state["retrieved_chunks"] else 0.0`.

### IR-9 — Rate Limiter Library Is Not Specified
- **Severity:** Major
- **Affected Scope:** Line 612 (Item 36, `src/api/app.py`)
- **Description:** Item 36 says "Applies per-IP rate limiter middleware" with the rate from `config.rate_limit.requests_per_minute` but specifies no library. `fastapi-limiter` requires Redis (not in `pyproject.toml`); `slowapi` requires no additional infrastructure. The choice is left to the implementer.
- **Recommendation:** Specify `slowapi` (idiomatic FastAPI, no additional infrastructure): add it to `pyproject.toml` and document "`@limiter.limit(f'{config.rate_limit.requests_per_minute}/minute')` on the WebSocket and `/chat` endpoints."

### IR-10 — Cloud Run Secret Injection Mechanism Is Not Specified
- **Severity:** Major
- **Affected Scope:** Lines 654–656 (Item 44, `deploy/Dockerfile`)
- **Description:** The production deployment path for injecting the six required secrets into the Cloud Run container is never described. Cloud Run supports env-var bindings from Secret Manager and mounted secret volumes. The plan does not state which mechanism to use, nor the GCP configuration commands. The `.env` file is gitignored and cannot be baked into the image.
- **Recommendation:** Add a deployment sub-step specifying the secret injection command, for example: "`gcloud run deploy rag-demo --set-secrets GOOGLE_API_KEY=google-api-key:latest,...`". Confirm that `src/config.py` reads from `os.environ` when no `.env` file is present.

### IR-11 — No Test File for check_confidence Conditional Edge (see also CD-5)
- **Severity:** Major
- **Affected Scope:** Lines 680–705 (Group 12: Items 49–54)
- **Description:** `check_confidence` is the most brittle node in the pipeline: its logic is a string-matching heuristic against `state["answer"]` and it makes the routing decision between a correct answer (END) and unnecessary escalation. The test plan omits it entirely.
- **Recommendation:** Add `tests/test_check_confidence.py` with minimum cases: (1) answer containing "I don't have" with no citations returns `"uncertain"`; (2) answer with two citations and no refusal phrases returns `"confident"`; (3) answer with citations but containing a refusal phrase (edge case) is handled deterministically; (4) `state["confidence"]` is a float in all cases.

### IR-12 — config.yaml Full Key Schema Is Not Provided
- **Severity:** Nit
- **Affected Scope:** Lines 455–457 (Item 3, `config/config.yaml`)
- **Description:** Item 3 names key sections but does not provide the YAML key hierarchy or leaf names. `src/config.py` must parse this file into a typed `AppConfig` dataclass, but the implementer must invent field names (e.g., `llm.model` vs `llm.model_name`) and keep them in sync across three files by assumption.
- **Recommendation:** Include a minimal YAML skeleton in Item 3 showing the full key hierarchy with example values. This is the single source of truth that `AppConfig` is derived from.

### IR-13 — ChannelAdapter.normalise raw_input Parameter Has No Type
- **Severity:** Nit
- **Affected Scope:** Line 476 (Item 7, `src/channels/base.py`)
- **Description:** `ChannelAdapter` protocol defines `normalise(raw_input) -> AgentInput` with no type annotation on `raw_input`. The WebSocket adapter receives a parsed JSON dict; a future email adapter would receive a string. Without annotation, mypy will warn or silently fail on the protocol.
- **Recommendation:** Annotate as `def normalise(self, raw_input: Any) -> AgentInput`. Note in the docstring that concrete implementations should narrow this type.

### IR-14 — fallback_triggered Metadata Has No Implementation Path
- **Severity:** Nit
- **Affected Scope:** Line 604 (Item 35, `src/gateway/cost_tracker.py`)
- **Description:** The cost tracker logs `fallback_triggered: bool` per span, but no fallback mechanism is described anywhere in the plan. No secondary model, no retry-on-failure, no circuit breaker. This field will always be `False` and is dead metadata.
- **Recommendation:** Either remove `fallback_triggered` from span metadata, or document the trigger condition and add `fallback_model` to `config.yaml`.

### IR-15 — Dockerfile Excludes scripts/ Without Explanation
- **Severity:** Nit
- **Affected Scope:** Line 656 (Item 44, `deploy/Dockerfile`)
- **Description:** The Dockerfile copies `src/`, `static/`, and `config/` but not `scripts/`. This is probably intentional, but it is not stated. An operator needing to run `scripts/ingest.py` against a new corpus after deployment without a local environment cannot do so with this image.
- **Recommendation:** Add a comment in Item 44: "The `scripts/` directory is intentionally excluded from the image. Run `ingest.py` locally against the same Supabase instance before or after deployment."

---

## Codebase Details Findings

### CD-1 — request_id Referenced in AgentState but Absent from the TypedDict Definition
- **Severity:** Blocker
- **Affected Scope:** Line 604 (`src/gateway/cost_tracker.py`), Line 616 (`src/channels/web.py`), Line 471 (`src/agent/state.py`)
- **Description:** The cost tracker states: "The `request_id` from `AgentState` is injected as a tag on every span." The WebSocket response returns `"request_id": str`. The Technical Plan's `AgentState` TypedDict lists ten keys; `request_id` is not among them. `state.py` is told to transcribe "all keys listed in the Technical Plan," so the generated file will not have `request_id`. An implementer wiring the cost tracker to `state["request_id"]` will get a `KeyError` at runtime.
- **Recommendation:** Add `request_id: str` to the `AgentState` TypedDict definition. Document who generates it (most naturally: the web channel adapter, before invoking the graph, as a UUID per chat turn).

### CD-2 — VectorStore.upsert Does Not Exist in the LangChain VectorStore API (see also IR-6)
- **Severity:** Blocker
- **Affected Scope:** Line 524 (`scripts/ingest.py`)
- **Description:** The `VectorStore` base class and `SupabaseVectorStore` from `langchain-community` expose `add_texts`, `add_documents`, and `from_texts`. Calling `.upsert()` will raise `AttributeError` at runtime with no hint about the correct replacement.
- **Recommendation:** Replace `.upsert` with `add_documents`. Clarify whether ingestion should check for existing `doc_id` chunks and delete them first to avoid duplicates on re-run.

### CD-3 — similarity_search_with_score Is Called with a Pre-Computed Embedding, but the Method Requires a Query String
- **Severity:** Blocker
- **Affected Scope:** Lines 519–521 (`src/retrieval/vector_store.py`), Line 552 (`src/agent/nodes/retrieve.py`)
- **Description:** `retrieve.py` says: "Embeds `state['query']` using the injected embedder. Calls `vector_store.similarity_search_with_score(embedding, k=5, filter=...)`". The LangChain `VectorStore.similarity_search_with_score` signature is `similarity_search_with_score(query: str, k: int = 4, **kwargs)` — the first argument is a raw query string, not a pre-computed vector. Passing a float vector will produce silently wrong results or a type error. The correct method for passing a pre-computed embedding is `similarity_search_by_vector`, which does not return scores by default.
- **Recommendation:** Either (a) delete the separate embedding step in `retrieve.py` and pass `state["query"]` directly to `similarity_search_with_score`, or (b) define a custom wrapper method on the `VectorStore` instance that accepts a pre-computed vector and returns `(Document, float)` tuples. Specify the chosen path.

### CD-4 — Direct PostgreSQL Connection String Missing from Secrets List
- **Severity:** Blocker
- **Affected Scope:** Line 452 (`.env.example`), Line 532 (`migrations/002_create_checkpointer_tables.sql`)
- **Description:** `.env.example` lists `SUPABASE_URL` (the REST API base URL, e.g., `https://<project>.supabase.co`) and `SUPABASE_ANON_KEY`. The LangGraph PostgreSQL checkpointer is a psycopg client requiring a direct PostgreSQL connection string of the form `postgresql://postgres:<password>@db.<project>.supabase.co:5432/postgres`. These are different values. No variable for the direct database URL is provided.
- **Recommendation:** Add `SUPABASE_DB_URL` (or `DATABASE_URL`) to `.env.example` with a comment explaining it is the direct psycopg connection string from Supabase Settings → Database, distinct from the REST API URL. Update `src/config.py` to expose this field.

### CD-5 — psycopg2-binary Is Incompatible with the LangGraph PostgreSQL Checkpointer
- **Severity:** Blocker
- **Affected Scope:** Line 460 (`pyproject.toml` Core dependencies)
- **Description:** The LangGraph PostgreSQL checkpointer is shipped in `langgraph-checkpoint-postgres`, which requires `psycopg[binary]>=3.1.1` (psycopg3). The plan lists `psycopg2-binary` (psycopg2) — a different package with a different import path and connection protocol. `langgraph-checkpoint-postgres` will fail to install cleanly alongside `psycopg2-binary`, and the `langgraph-checkpoint-postgres` package itself is absent from the dependency list entirely.
- **Recommendation:** Remove `psycopg2-binary` from Core dependencies. Add `psycopg[binary]>=3.1.1` and `langgraph-checkpoint-postgres`. Verify that the checkpointer setup imports from `langgraph.checkpoint.postgres`.

### CD-6 — LangGraph PostgreSQL Checkpointer Migration Missing checkpoint_blobs Table
- **Severity:** Blocker
- **Affected Scope:** Line 532 (`migrations/002_create_checkpointer_tables.sql`)
- **Description:** The description says the migration creates tables `checkpoints` and `checkpoint_writes`. In LangGraph 0.2+, `PostgresSaver` and `AsyncPostgresSaver` create three tables: `checkpoints`, `checkpoint_blobs`, and `checkpoint_writes`. The `checkpoint_blobs` table stores serialized state channel values and is not optional; if missing, the checkpointer raises a database error on the first write.
- **Recommendation:** Replace the hand-authored migration description with a note that the migration SQL must be generated from the installed LangGraph version using `PostgresSaver.setup()` or by extracting SQL from `langgraph-checkpoint-postgres` source at the pinned version. Remove the two-table enumeration.

### CD-7 — init_chat_model Provider Name Format Is Inconsistent with LangChain's Expected Values
- **Severity:** Major
- **Affected Scope:** Line 600 (`src/gateway/router.py`), Lines 196–200 (Technical Plan factory table), Line 684 (`tests/conftest.py`)
- **Description:** `build_llm` calls `init_chat_model(model=config.llm.model, model_provider=config.llm.provider)`. The Technical Plan's factory table shows `llm.provider` values as `ollama/llama3.2`, `google/gemini-2.0-flash`, and `anthropic/claude-sonnet-4-5`. LangChain's `init_chat_model` `model_provider` parameter expects normalized strings like `"google_genai"`, `"ollama"`, `"anthropic"`. Passing `"google"` will not resolve to `langchain-google-genai`; passing `"ollama/llama3.2"` will raise an `UnknownProvider` error. The conftest fixture at line 684 propagates the same mismatch into every test.
- **Recommendation:** Separate `llm.provider` (e.g., `"google_genai"`) from `llm.model` (e.g., `"gemini-2.0-flash"`) in both the config schema and the factory table. Update the conftest fixture.

### CD-8 — Dockerfile libmupdf-dev System Dependency Is Incorrect for PyMuPDF >= 1.20
- **Severity:** Major
- **Affected Scope:** Line 657 (`deploy/Dockerfile`)
- **Description:** The Dockerfile installs `libmupdf-dev` as a system dependency for PyMuPDF. PyMuPDF has shipped as a self-contained wheel since version 1.20.0, bundling its own MuPDF binaries. Installing `libmupdf-dev` on a Debian/slim base is unnecessary and may cause the wheel to link against the wrong MuPDF version, producing import errors.
- **Recommendation:** Remove `libmupdf-dev` from the Dockerfile system dependency step. If the slim base image is missing shared libraries PyMuPDF actually requires (e.g., `libglib2.0-0`, `libgl1`), list those by name after verification against `python:3.12-slim`.

### CD-9 — ParsedDocument.sections: list[str] Does Not Carry Section Titles
- **Severity:** Major
- **Affected Scope:** Lines 302–307 (Technical Plan `ParsedDocument` contract), Line 512 (`src/ingestion/chunker.py`)
- **Description:** The `ParsedDocument` contract defines `sections: list[str]` where each section is the full text of one logical block. The Chunker description says each `Chunk` carries `section_title` and that "Section title is prepended to every chunk." If `sections` is a flat list of strings, the Chunker has no structured way to extract the title — it must parse the heading from the first line (format-dependent and fragile). This is an implementation decision the plan does not make.
- **Recommendation:** Change `ParsedDocument.sections` to `list[tuple[str, str]]` (title, body) or introduce a `Section` dataclass with `title: str` and `body: str` fields. Update the `ParsedDocument` contract in both the Technical Plan and each parser description.

### CD-10 — graph.py invoke Signature Names Second Parameter config, Colliding with LangGraph's Own config Parameter
- **Severity:** Major
- **Affected Scope:** Line 576 (`src/agent/graph.py`)
- **Description:** The plan specifies `invoke(agent_input: AgentInput, config: AppConfig) -> AgentState`. LangGraph's compiled `StateGraph.invoke` method signature is `invoke(input, config: Optional[RunnableConfig] = None, **kwargs)`. Naming the application config parameter `config` collides with LangGraph's own parameter name, forcing the implementer to manage two differently-typed `config` objects with the same name.
- **Recommendation:** Rename the exposed function parameter to `app_config: AppConfig`. Explicitly document that the LangGraph `RunnableConfig` with `{"configurable": {"thread_id": session_id}}` is constructed inside this wrapper from `agent_input.session_id`.

### CD-11 — No Unit Test for check_confidence Conditional Edge (see also IR-11)
- **Severity:** Major
- **Affected Scope:** Group 12 (Tests, Lines 682–704)
- **Description:** The test suite covers `retrieve`, `grade_relevance`, `generate`, parsers, and escalation. `check_confidence` is omitted despite being a conditional edge with two distinct logical branches. (Merged with IR-11; see that entry for the full recommendation.)

### CD-12 — No Dependency Versions Pinned; Known-Conflicting Packages Present
- **Severity:** Major
- **Affected Scope:** Line 460 (`pyproject.toml` dependencies)
- **Description:** The plan lists package names with no version constraints. The combination of `langchain`, `langgraph`, `langchain-google-genai`, `ragas`, and `datasets` has well-documented version matrix conflicts: `ragas` pins `langchain-core` to a specific range that is often incompatible with the latest `langgraph` release, and `datasets` has broken installs in the past against certain `pandas` minor versions.
- **Recommendation:** Run the full dependency resolution once and lock the result. At minimum, specify major.minor lower bounds for the five highest-conflict packages: `langgraph`, `langchain-core`, `langchain-google-genai`, `ragas`, and `datasets`.

### CD-13 — LANGSMITH_TRACING Absent from .env.example Required Variable List
- **Severity:** Nit
- **Affected Scope:** Line 452 (`.env.example`)
- **Description:** `LANGSMITH_TRACING=false` is described as the default for the eval harness but is absent from the `.env.example` list. A developer setting up the project from the example file will not know to set it and may inadvertently exhaust the 5,000-trace free-tier quota during development.
- **Recommendation:** Add `LANGSMITH_TRACING=false` to `.env.example` with a comment explaining the free-tier quota risk.

### CD-14 — --drop-and-recreate DDL Source in scripts/ingest.py Is Unspecified
- **Severity:** Nit
- **Affected Scope:** Line 524 (`scripts/ingest.py`)
- **Description:** The description says the flag "drops the `chunks` table, recreates it with the current schema" but does not specify whether the script hardcodes the DDL or reads `migrations/001_create_chunks_table.sql`. The two options have different maintenance implications.
- **Recommendation:** Add one sentence: "`ingest.py` reads and executes `migrations/001_create_chunks_table.sql` via psycopg when `--drop-and-recreate` is passed."

### CD-15 — Cron Expression 0 0 */3 * * Does Not Fire Every 72 Hours as Described
- **Severity:** Nit
- **Affected Scope:** Line 660 (`deploy/cloud-scheduler-keepalive.yaml`)
- **Description:** `0 0 */3 * *` fires at midnight on days 3, 6, 9, 12, ... of each month. The first fire after month start (day 1) is on day 3, a 48-hour gap, not 72. The description says "every 72 hours" but the cron fires more frequently.
- **Recommendation:** Update the description to "at least every 72 hours," or change the cron to `0 0 1,4,7,10,13,16,19,22,25,28 * *`, or use Cloud Scheduler's rate-based schedule `every 72 hours`.

### CD-16 — Static Analysis in the Verification Plan Covers Only src/
- **Severity:** Nit
- **Affected Scope:** Line 717 (Verification Plan)
- **Description:** `ruff check src/` and `mypy src/` will not catch type errors or style violations in `tests/`, `scripts/ingest.py`, or `scripts/eval.py`.
- **Recommendation:** Extend to `ruff check src/ tests/ scripts/` and `mypy src/ scripts/`.

---

## Style Findings

### ST-1 — Module Path Contradicts "Not a Node" Description
- **Severity:** Blocker
- **Affected Scope:** Lines 554–556 (Item 25), Lines 562–564 (Item 27)
- **Description:** Both `src/agent/nodes/grade_relevance.py` and `src/agent/nodes/check_confidence.py` carry the section heading prefix `src/agent/nodes/` but their descriptions open with "Conditional edge function (not a node)." A developer working top-down reads the file path, infers these are nodes, then hits a parenthetical contradiction. The graph assembly at item 30 (line 576) also lists only `retrieve`, `generate`, `refuse`, `escalate` as registered nodes, consistent with "not a node" — making the file placement actively misleading.
- **Recommendation:** Move both files to `src/agent/routing/` (or `src/agent/edges/`) and update item 30's path references. If keeping them in `nodes/`, remove "(not a node)" and explain their role as conditional edge resolvers.

### ST-2 — check_confidence.py Description Conflates Routing Return Value with Float Derivation (see also IR-8)
- **Severity:** Major
- **Affected Scope:** Lines 562–564 (Item 27)
- **Description:** The description states the function returns `"confident"` or `"uncertain"` (string routing tokens) and also "Writes `state['confidence']` as a float for tracing." No rule is given for how the float value is derived from string pattern matching. An implementer cannot know whether this is a 0.0/1.0 binary, a heuristic score, or whether it comes from somewhere else. (Merged with IR-8; see that entry for the full recommendation.)

### ST-3 — Incomplete Condition in build_escalation_handler Description
- **Severity:** Major
- **Affected Scope:** Line 584 (Item 31)
- **Description:** "Returns `StubEscalationHandler` when `config.escalation.backend == 'stub'`, `SlackEscalationHandler` when `'slack'`." The second clause drops the subject and predicate of the condition; it reads as a bare string literal, not a comparison. An implementer reading quickly could misread the branching logic.
- **Recommendation:** Write the second clause in full: "returns `SlackEscalationHandler` when `config.escalation.backend == 'slack'`."

### ST-4 — "via the checkpointer" Conflates State Mutation with State Persistence
- **Severity:** Major
- **Affected Scope:** Lines 616–617 (Item 37)
- **Description:** "Appends each turn to the transcript in `AgentState` via the checkpointer." The checkpointer persists state after a node completes; it does not mediate in-memory dict writes. The transcript is appended by writing to `state["transcript"]` inside the node; the checkpointer then snapshots the resulting state. This is technically incorrect and will mislead a developer new to LangGraph's execution model.
- **Recommendation:** "Appends each turn to `state['transcript']`; the PostgreSQL checkpointer persists the updated state after each turn."

### ST-5 — Undefined Acronym "HNSW"
- **Severity:** Major
- **Affected Scope:** Line 528 (Item 19), Line 711 (Verification Plan)
- **Description:** "HNSW index" is used twice without expansion. Hierarchical Navigable Small World is a non-obvious term. The Verification Plan reference is in a step the developer must execute, making the gap operational, not merely cosmetic.
- **Recommendation:** Expand on first use: "HNSW (Hierarchical Navigable Small World) index."

### ST-6 — Uncalibrated Production-Path Claim in Module Docstring Description
- **Severity:** Major
- **Affected Scope:** Lines 619–620 (Item 38)
- **Description:** "Documents the production path in its module docstring: 'In production, this adapter would receive messages from an email provider webhook (e.g., SendGrid Inbound Parse).'" This frames a specific vendor (SendGrid) as the production integration path with no evidence the choice has been evaluated. The word "would" acknowledges the claim is speculative, which makes it weaker, not more credible.
- **Recommendation:** Change to: "In one production deployment pattern, this adapter would receive messages from an email provider's inbound-parse webhook." Remove the SendGrid name from the docstring unless a specific integration has been designed and evidenced.

### ST-7 — Undefined Acronym "CTA"
- **Severity:** Major
- **Affected Scope:** Line 676 (Item 48)
- **Description:** "Results — eval sub-scores, latency figure, cost figure, CTA to live URL." "CTA" (call to action) is a marketing term unlikely to appear in a developer's vocabulary without context, and it is never expanded.
- **Recommendation:** Replace with "a link to the live URL" or expand inline as "a call-to-action link to the live URL."

### ST-8 — Vague Alternative Authoring Path for Eval Dataset
- **Severity:** Major
- **Affected Scope:** Lines 643–645 (Item 42)
- **Description:** "Must be authored before the RAG system is built against the corpora (or using a separate LLM run with no access to the indexed chunks)." The parenthetical introduces an alternative authoring method with no procedure: which model, what prompt, how to verify isolation. A developer building the eval harness cannot determine when to apply the alternative or how.
- **Recommendation:** Either specify the alternate procedure, or drop the parenthetical if the primary constraint (author before building) is sufficient.

### ST-9 — "Official" Is an Uncalibrated Adjective in Migration SQL Reference
- **Severity:** Nit
- **Affected Scope:** Line 532 (Item 20)
- **Description:** "Schema is taken from LangGraph's official migration SQL." "Official" asserts an authoritative status the document cannot verify. The construction is also passive.
- **Recommendation:** "Use the schema from LangGraph's published migration SQL."

### ST-10 — "Fully Scaling Down" Is Redundant
- **Severity:** Nit
- **Affected Scope:** Line 660 (Item 45)
- **Description:** "prevent Cloud Run from fully scaling down during the demo window." Scaling down on Cloud Run either reaches zero or it does not; "fully" adds no precision.
- **Recommendation:** "prevent Cloud Run from scaling to zero during the demo window."

### ST-11 — "Pass with No Errors" Is Redundant
- **Severity:** Nit
- **Affected Scope:** Line 717 (Verification Plan)
- **Description:** "`ruff check src/` and `mypy src/` pass with no errors before Loom recording." A passing run by definition has no errors.
- **Recommendation:** "`ruff check src/` and `mypy src/` pass before Loom recording."

### ST-12 — "Zone 1 (marketing)" Label Is Inconsistent with Upstream Terminology
- **Severity:** Nit
- **Affected Scope:** Line 668 (Item 46)
- **Description:** The README section is labelled "Zone 1 (marketing)" here, while `concepts_brief.md` consistently calls it the "buyer-facing" zone. This introduces a terminology fork that will surface in contributor conversations.
- **Recommendation:** Align with the upstream brief's label: "Zone 1 (buyer-facing)."

---

## Combined Priority Issues

Deduplicated and ranked by severity. Items appearing in multiple reviewer reports are merged; reviewer sources are noted.

### Blockers

#### B-1 — psycopg2-binary Incompatible with LangGraph Checkpointer; langgraph-checkpoint-postgres Missing
- **Sources:** CD-5
- **Affected Lines:** 460 (`pyproject.toml`)
- **Description:** `psycopg2-binary` (psycopg2) is an incompatible dependency for LangGraph's PostgreSQL checkpointer, which requires `psycopg[binary]>=3.1.1` (psycopg3). The `langgraph-checkpoint-postgres` package itself is also absent from the dependency list. This is a build-breaking error before any code runs.
- **Recommendation:** Remove `psycopg2-binary`. Add `psycopg[binary]>=3.1.1` and `langgraph-checkpoint-postgres` to Core dependencies.

#### B-2 — LangGraph Checkpointer Migration Missing checkpoint_blobs Table
- **Sources:** CD-6
- **Affected Lines:** 532 (`migrations/002_create_checkpointer_tables.sql`)
- **Description:** LangGraph 0.2+ requires three tables: `checkpoints`, `checkpoint_blobs`, and `checkpoint_writes`. The plan describes only two. The missing `checkpoint_blobs` table causes a database error on the first checkpointer write.
- **Recommendation:** Generate the migration SQL from the installed LangGraph version using `PostgresSaver.setup()` rather than hand-authoring.

#### B-3 — similarity_search_with_score Called with Pre-Computed Embedding Instead of Query String
- **Sources:** CD-3
- **Affected Lines:** 519–521 (`src/retrieval/vector_store.py`), 552 (`retrieve.py`)
- **Description:** `VectorStore.similarity_search_with_score` takes a raw query string as its first argument; the plan specifies passing a pre-computed float vector. This produces silently wrong results or a type error at runtime.
- **Recommendation:** Either pass `state["query"]` directly to `similarity_search_with_score`, or define a custom wrapper method that accepts a pre-computed vector. Specify the choice.

#### B-4 — Direct PostgreSQL Connection String Missing from Secrets List
- **Sources:** CD-4
- **Affected Lines:** 452 (`.env.example`), 532
- **Description:** `SUPABASE_URL` is the REST API base URL; the LangGraph checkpointer requires a direct psycopg connection string of a different form. No variable for the direct database URL is provided anywhere in the plan.
- **Recommendation:** Add `SUPABASE_DB_URL` (or `DATABASE_URL`) to `.env.example` with a disambiguating comment. Update `src/config.py`.

#### B-5 — VectorStore.upsert Does Not Exist in the LangChain API
- **Sources:** IR-6, CD-2
- **Affected Lines:** 524 (`scripts/ingest.py`)
- **Description:** LangChain's `VectorStore` base class has no `.upsert()` method. Calling it raises `AttributeError`. The deduplication strategy for re-ingestion is also unspecified.
- **Recommendation:** Replace with `add_documents`. Add a pre-ingestion delete step for the given `doc_id`, or specify the conflict-resolution strategy.

#### B-6 — request_id Missing from AgentState TypedDict
- **Sources:** CD-1
- **Affected Lines:** 471 (`src/agent/state.py`), 604, 616
- **Description:** The cost tracker and WebSocket response both reference `state["request_id"]`, but the Technical Plan's `AgentState` TypedDict does not include this key. `state.py` is told to transcribe exactly the keys from the Technical Plan, so the field will be absent, causing `KeyError` at runtime.
- **Recommendation:** Add `request_id: str` to `AgentState`. Document that the web channel adapter generates it as a UUID before invoking the graph.

#### B-7 — LangGraph Node Dependency Injection Mechanism Is Undefined
- **Sources:** IR-1
- **Affected Lines:** 550–577 (Group 4: Items 24–30)
- **Description:** Nodes are plain Python functions with signature `(state: AgentState) -> dict` and cannot receive injected dependencies through a constructor. The plan specifies that nodes call injected dependencies but never specifies the injection mechanism, forcing an independent architectural decision.
- **Recommendation:** Specify a factory function pattern: `make_{node_name}_node(config, embedder, vector_store, llm) -> Callable[[AgentState], dict]`. `graph.py` calls these factories at startup.

#### B-8 — LLM Response Citation Format Not Specified; Parser Cannot Be Written
- **Sources:** IR-2
- **Affected Lines:** 558–561 (Item 26)
- **Description:** The plan says the node parses "the response to extract the answer text and citation references" but never defines the citation format the LLM is expected to produce. Each possible format requires a completely different parser and system prompt template.
- **Recommendation:** Specify the system prompt template and the citation format the LLM must produce, plus the parsing algorithm.

#### B-9 — EscalationPayload and EscalationResult Types Not Defined Anywhere
- **Sources:** IR-3
- **Affected Lines:** 584–593 (Group 5: Items 31–33)
- **Description:** `EscalationPayload`, `EscalationResult`, and `EscalationError` are referenced in Items 31–33 but no file is assigned to define them, and their structure (dataclass, TypedDict, Pydantic) is unspecified.
- **Recommendation:** Add `src/escalation/types.py` with explicit field definitions and type annotations for all three types.

#### B-10 — Module Path Contradicts "Not a Node" Description for grade_relevance and check_confidence
- **Sources:** ST-1
- **Affected Lines:** 554–556 (Item 25), 562–564 (Item 27)
- **Description:** Both files are placed under `src/agent/nodes/` but their descriptions call them "Conditional edge function (not a node)." The graph assembly at item 30 also does not register them as nodes, confirming the file placement is misleading.
- **Recommendation:** Move to `src/agent/routing/` or `src/agent/edges/`. Update all path references in item 30.

---

### Majors

#### M-1 — init_chat_model Provider Name Format Mismatch
- **Sources:** CD-7
- **Affected Lines:** 600, 196–200, 684
- **Description:** The config table shows provider values like `ollama/llama3.2` and `google/gemini-2.0-flash`. LangChain's `init_chat_model` requires normalized strings like `"ollama"` and `"google_genai"`. The slash-delimited values conflate provider name with model name. The conftest fixture propagates the same mismatch.
- **Recommendation:** Separate `llm.provider` and `llm.model` in the config schema. Update the factory table and conftest.

#### M-2 — Eval Script Uses HTTP but Only a WebSocket Endpoint Is Defined
- **Sources:** IR-7
- **Affected Lines:** 648 (`scripts/eval.py`), 612 (`src/api/app.py`)
- **Description:** `eval.py` sends requests to an HTTP base URL, but `app.py` only defines `WebSocket /ws/{session_id}`. A CLI script using `requests`/`httpx` cannot connect to a WebSocket endpoint.
- **Recommendation:** Add `POST /chat` to `app.py` for synchronous single-turn queries. `eval.py` uses this endpoint; the WebSocket endpoint serves the browser widget.

#### M-3 — RecursiveCharacterTextSplitter Is Character-Based; Token Counts in Spec Are Inconsistent
- **Sources:** IR-5
- **Affected Lines:** 512 (Item 15)
- **Description:** `RecursiveCharacterTextSplitter` measures `chunk_size` in characters by default. Specifying "400–600 tokens" is inconsistent with the splitter being used. The tokenizer to use for token-based splitting is also unspecified.
- **Recommendation:** Use character-based splitting with explicit character counts: `RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=200)`.

#### M-4 — ParsedDocument.sections: list[str] Incompatible with Chunker's section_title Requirement
- **Sources:** CD-9
- **Affected Lines:** 302–307, 512
- **Description:** `sections: list[str]` provides no structured way for the Chunker to extract section titles, forcing format-dependent, fragile parsing.
- **Recommendation:** Change to `list[tuple[str, str]]` (title, body) or a `Section` dataclass.

#### M-5 — confidence Float Formula Not Specified
- **Sources:** IR-8, ST-2
- **Affected Lines:** 563–564 (Item 27)
- **Description:** The node writes `state["confidence"]` as a float for tracing but no derivation rule is stated. Combined finding from two reviewers.
- **Recommendation:** Specify the formula explicitly, e.g., `max(chunk["similarity_score"] for chunk in state["retrieved_chunks"]) if state["retrieved_chunks"] else 0.0`.

#### M-6 — graph.py invoke Parameter name config Collides with LangGraph's Own config Parameter
- **Sources:** CD-10
- **Affected Lines:** 576 (`src/agent/graph.py`)
- **Description:** Naming the application config parameter `config` collides with LangGraph's `RunnableConfig` parameter of the same name, forcing the implementer to manage two differently-typed objects with the same name.
- **Recommendation:** Rename to `app_config: AppConfig`. Document that `RunnableConfig` is constructed internally.

#### M-7 — No Test for check_confidence Conditional Edge
- **Sources:** IR-11, CD-11
- **Affected Lines:** 680–705 (Group 12)
- **Description:** The most brittle routing node in the pipeline has no test coverage. Combined finding from two reviewers.
- **Recommendation:** Add `tests/test_check_confidence.py` with both confident and uncertain path cases, the edge case of an answer with citations but containing a refusal phrase, and verification that `state["confidence"]` is a float.

#### M-8 — Per-Group Validation Gates Missing
- **Sources:** IR-4
- **Affected Lines:** 440, 708–718
- **Description:** "Locally validated" is undefined per group. The only checklist is a full end-to-end Verification Plan at the end.
- **Recommendation:** Add a "Validation Gate" to each group specifying the minimum test or manual check before the next group begins.

#### M-9 — No Dependency Versions Pinned; Known-Conflicting Packages Present
- **Sources:** CD-12
- **Affected Lines:** 460 (`pyproject.toml`)
- **Description:** `ragas`, `langgraph`, `langchain-google-genai`, and `datasets` have documented version matrix conflicts. No constraints are specified.
- **Recommendation:** Specify major.minor lower bounds for the five highest-conflict packages or lock the full dependency resolution.

#### M-10 — Cloud Run Secret Injection Mechanism Not Described
- **Sources:** IR-10
- **Affected Lines:** 654–656 (Item 44)
- **Description:** The plan never describes how the six required secrets are injected into the Cloud Run container for production. The `.env` file cannot be baked into the image.
- **Recommendation:** Add a deployment sub-step with the `gcloud run deploy --set-secrets` command.

#### M-11 — Rate Limiter Library Not Specified
- **Sources:** IR-9
- **Affected Lines:** 612 (Item 36)
- **Description:** `fastapi-limiter` requires Redis (not in `pyproject.toml`); `slowapi` requires no additional infrastructure. The choice is left to the implementer.
- **Recommendation:** Specify `slowapi`. Add it to `pyproject.toml`.

#### M-12 — Dockerfile libmupdf-dev System Dependency Incorrect for PyMuPDF >= 1.20
- **Sources:** CD-8
- **Affected Lines:** 657 (`deploy/Dockerfile`)
- **Description:** PyMuPDF has shipped as a self-contained wheel since 1.20.0. `libmupdf-dev` is unnecessary and may cause version conflicts.
- **Recommendation:** Remove `libmupdf-dev`. List only the shared libraries the slim base image is actually missing.

#### M-13 — build_escalation_handler Description Has Incomplete Second Condition Clause
- **Sources:** ST-3
- **Affected Lines:** 584 (Item 31)
- **Description:** The second return-value clause reads as a bare string literal rather than a full condition, introducing readability risk.
- **Recommendation:** Write the second clause in full: "returns `SlackEscalationHandler` when `config.escalation.backend == 'slack'`."

#### M-14 — "via the checkpointer" Technically Incorrect
- **Sources:** ST-4
- **Affected Lines:** 616–617 (Item 37)
- **Description:** The checkpointer persists state; it does not mediate in-memory dict writes. The description misrepresents LangGraph's execution model.
- **Recommendation:** "Appends each turn to `state['transcript']`; the PostgreSQL checkpointer persists the updated state after each turn."

#### M-15 — HNSW Not Expanded on First Use
- **Sources:** ST-5
- **Affected Lines:** 528 (Item 19), 711 (Verification Plan)
- **Description:** "HNSW index" appears twice without expansion. The second use is in an operator-facing step.
- **Recommendation:** Expand on first use: "HNSW (Hierarchical Navigable Small World) index."

#### M-16 — Uncalibrated SendGrid Production Claim in Docstring Description
- **Sources:** ST-6
- **Affected Lines:** 619–620 (Item 38)
- **Description:** The docstring specifies SendGrid as the production integration path with no evidence the choice has been evaluated. The speculative "would" weakens rather than qualifies the claim.
- **Recommendation:** Remove the vendor name. Use a generic "email provider's inbound-parse webhook."

#### M-17 — CTA Acronym Undefined
- **Sources:** ST-7
- **Affected Lines:** 676 (Item 48)
- **Description:** "CTA" (call to action) is a marketing term that is never expanded.
- **Recommendation:** Replace with "a link to the live URL."

#### M-18 — Vague Alternative Authoring Path for Eval Dataset
- **Sources:** ST-8
- **Affected Lines:** 643–645 (Item 42)
- **Description:** The parenthetical alternative ("a separate LLM run with no access to the indexed chunks") has no procedure specified.
- **Recommendation:** Specify the procedure or drop the parenthetical.

---

### Nits

#### N-1 — config.yaml Full Key Hierarchy Not Shown
- **Sources:** IR-12 — Lines 455–457

#### N-2 — ChannelAdapter.normalise raw_input Missing Type Annotation
- **Sources:** IR-13 — Line 476

#### N-3 — fallback_triggered Span Field Is Always False; No Fallback Mechanism Exists
- **Sources:** IR-14 — Line 604

#### N-4 — Dockerfile Excludes scripts/ Without Explanation
- **Sources:** IR-15 — Line 656

#### N-5 — LANGSMITH_TRACING Absent from .env.example
- **Sources:** CD-13 — Line 452

#### N-6 — --drop-and-recreate DDL Source in scripts/ingest.py Unspecified
- **Sources:** CD-14 — Line 524

#### N-7 — Cron Expression Fires More Frequently Than "Every 72 Hours"
- **Sources:** CD-15 — Line 660

#### N-8 — Static Analysis Scope Excludes tests/ and scripts/
- **Sources:** CD-16 — Line 717

#### N-9 — "Official" Is an Uncalibrated Adjective in Migration SQL Reference
- **Sources:** ST-9 — Line 532

#### N-10 — "Fully Scaling Down" Is Redundant
- **Sources:** ST-10 — Line 660

#### N-11 — "Pass with No Errors" Is Redundant
- **Sources:** ST-11 — Line 717

#### N-12 — "Zone 1 (marketing)" Inconsistent with Upstream "Buyer-Facing" Terminology
- **Sources:** ST-12 — Line 668

---

## Severity Summary

| Severity | Count |
|---|---|
| Blocker | 10 |
| Major | 18 |
| Nit | 12 |
| **Total** | **40** |

The most concentrated risk area is the infrastructure wiring layer (psycopg3 vs psycopg2, missing `langgraph-checkpoint-postgres`, wrong checkpointer migration schema, missing database connection string): four of the ten blockers form a cluster that will prevent the LangGraph checkpointer from functioning at all. A second cluster (B-3, B-5, B-7, B-8) covers API surface mismatches that will cause runtime failures regardless of infrastructure correctness. These ten blockers should be resolved before implementation begins on Groups 3–4.

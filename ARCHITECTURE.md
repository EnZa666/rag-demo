# Architecture

This document explains how the RAG Support Agent is built: what each part does, how a request moves through the system, how it is configured, and where to change it. Everything here matches the code in this repository. Where the code and other docs disagree, this document follows the code and notes the gap.

- [1. Overview and design goals](#1-overview-and-design-goals)
- [2. System architecture](#2-system-architecture)
- [3. Execution and data flows](#3-execution-and-data-flows)
- [4. Component breakdown](#4-component-breakdown)
- [5. Configuration and runtime environment](#5-configuration-and-runtime-environment)
- [6. Trade-offs and extension points](#6-trade-offs-and-extension-points)

---

## 1. Overview and design goals

The project is a support assistant built on retrieval-augmented generation (RAG). It answers questions from three separate Markdown knowledge bases (`customer_support`, `hr_portal`, `internal_it`). Each answer cites the sources it used. The assistant refuses questions it cannot ground in the documents, and it hands the conversation to a human through Slack when the user asks for one.

There are two main processes:

1. **Offline ingestion.** `scripts/ingest.py` parses the Markdown files, splits them into chunks, embeds each chunk and writes it to a Supabase `pgvector` table.
2. **Online serving.** A FastAPI app (`src/api/app.py`) runs a LangGraph `StateGraph` for each chat turn. The graph routes the query, retrieves chunks, checks that they are relevant enough, generates an answer, checks for citations, and then returns an answer, a refusal or an escalation.

**Core principles**

| Principle | How it is implemented |
|---|---|
| **Corpus isolation** | Every retrieval passes `filter={"corpus_id": ...}`. The `match_chunks` SQL function filters with `metadata @> filter`, so an answer can only come from the corpus the user selected. |
| **Grounded or nothing** | There are two refusal gates. `grade_relevance` checks similarity scores *before* the LLM call, and `route_confidence` requires at least one citation *after* it. The model writes its Sources block first, so on a streamed turn an empty Sources block ends the turn as a refusal before any answer text is sent. |
| **Safe hand-off** | An explicit request for a human is detected before retrieval (`route_intent`). The escalation sends a structured payload to the configured handler (Slack or a stub). |
| **Dependency injection** | Nodes are built by factories (`make_*_node`) that close over `AppConfig`, the LLM, the vector store and the escalation handler. Nodes and routers never read environment variables themselves. |
| **Pure routing** | Conditional edges (`route_intent`, `grade_relevance`, `route_confidence`) are functions of the state only, so they can be unit tested without the network. |
| **Swap by config** | The LLM, embedder, vector store and escalation backend are each chosen by a factory that reads `config/config.yaml`. |
| **Evals report pass rates** | `scripts/eval.py` sends a fixed dataset to the HTTP `/chat` endpoint and scores the responses. The LLM runs at `temperature: 0.0`, but the hosted model still varies between runs: the same question can get different wording, and a case can pass in one run and fail in the next. So the score is a pass rate over N runs (`--repeat N`), and the script lists the cases that pass in some runs and fail in others. An answerable reply passes only when it passes the refusal, answer, citation and expected-term checks **and** a Claude judge grades it `correct` against the case's `gold_answer` (`partial` and `incorrect` fail). The report gives the verdict counts per category, lists judge errors apart from wrong answers, and states the judge's tokens, so a score change can be traced to verdicts and a run's cost is visible. `--no-judge` gives an unjudged run, scored by the checks alone. |

---

## 2. System architecture

```mermaid
flowchart TD
    subgraph Ingestion["Offline ingestion (scripts/ingest.py)"]
        MD["Markdown corpus<br/>data/corpus/{corpus_id}/*.md"]
        PARSE["MarkdownParser<br/>frontmatter + ## sections"]
        CHUNK["chunk_document<br/>RecursiveCharacterTextSplitter<br/>2000 chars, 200 overlap"]
        MD --> PARSE --> CHUNK
    end

    subgraph Admin["Online ingestion"]
        UPLOAD["POST /admin/upload<br/>X-Admin-Key, corpus_id in corpus.ids, .md only, 10 MB max"]
    end

    subgraph Providers["Model providers (via factories)"]
        EMB["Embedder<br/>build_embedder()<br/>OpenAI-compatible (Ark) or Google GenAI"]
        LLM["Chat LLM<br/>build_llm()<br/>ChatOpenAI or init_chat_model"]
    end

    subgraph Supabase["Supabase PostgreSQL"]
        CHUNKS[("chunks table<br/>content, metadata JSONB, embedding vector")]
        RPC["match_chunks() RPC<br/>cosine similarity + metadata filter"]
        CKPT[("LangGraph checkpointer tables<br/>AsyncPostgresSaver")]
        CHUNKS --- RPC
    end

    subgraph Clients["Clients"]
        HOSTPAGE["Host page<br/>client site, or the sample page at GET /"]
        WIDGET["Embedded widget<br/>one script tag: /widget/rag-widget.js, data-rag-widget<br/>Shadow DOM, calls data-api-url"]
        EVAL["Eval harness<br/>scripts/eval.py"]
        HOSTPAGE --> WIDGET
    end

    subgraph API["FastAPI app (src/api/app.py)"]
        STATIC["GET / sample host page<br/>/widget/* widget bundle"]
        STREAM["POST /chat/stream<br/>same Authorization and rate limit as POST /chat (own bucket)<br/>→ Server-Sent Events, one final, then the response ends"]
        TOKEN["POST /auth/session<br/>CORS for CORS_ALLOWED_ORIGINS only<br/>rate limit auth.token_requests_per_minute (10/min)<br/>→ session token for one session_id, 30 min"]
        HTTP["POST /chat<br/>Authorization: Bearer CHAT_API_KEY or session token, then<br/>rate limit rate_limit.requests_per_minute (20/min)"]
        GRAPH["LangGraph StateGraph<br/>route_intent → retrieve → generate → check"]
    end

    SLACK["Slack incoming webhook"]
    STUB["Stub handler (logs)"]

    CHUNK -->|Documents + metadata| EMB
    UPLOAD --> PARSE
    EMB -->|add_documents| CHUNKS

    STATIC -.->|serves bundle| WIDGET
    WIDGET -->|POST data-api-url/auth/session, when the panel opens or the token is about to expire| TOKEN
    WIDGET -->|POST data-api-url/chat/stream, one request per question| STREAM
    EVAL -->|HTTP JSON| HTTP
    TOKEN -.->|token signed with SESSION_TOKEN_SECRET| HTTP
    TOKEN -.->|token signed with SESSION_TOKEN_SECRET| STREAM
    HTTP --> GRAPH
    STREAM --> GRAPH

    GRAPH -->|similarity_search_with_relevance_scores| EMB
    EMB -->|query embedding| RPC
    GRAPH -->|system prompt + query| LLM
    GRAPH <-->|thread_id = session_id| CKPT
    GRAPH -->|EscalationPayload| SLACK
    GRAPH -.->|backend: stub| STUB
```

### Agent graph

This is the exact wiring in `src/agent/graph.py`:

```mermaid
flowchart LR
    START((START)) -->|route_intent| RI{intent?}
    RI -->|escalate| ESC[escalate]
    RI -->|retrieve| RET[retrieve]
    RET -->|grade_relevance| GR{relevance?}
    GR -->|insufficient| REF[refuse]
    GR -->|sufficient| GEN[generate]
    GEN --> CC[check_confidence_node]
    CC -->|route_confidence| RC{citations?}
    RC -->|uncertain| REF
    RC -->|confident| END1((END))
    REF --> END2((END))
    ESC --> END3((END))
```

---

## 3. Execution and data flows

### 3.1 Chat turn over streamed HTTP

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant W as Embedded widget (rag-widget.js on the host page)
    participant API as FastAPI at data-api-url
    participant G as LangGraph graph
    participant VS as SupabaseVectorStore
    participant E as Embedder
    participant DB as Supabase (pgvector + checkpointer)
    participant L as Chat LLM
    participant S as Escalation handler

    User->>W: Open the panel (or a page loads with the panel saved open)
    W->>API: POST /auth/session {session_id}
    alt API on another origin
        API->>API: CORSMiddleware: headers only for origins in CORS_ALLOWED_ORIGINS
        Note over W: Not allowed: the browser blocks the response. On the first<br/>attempt the widget shows "Chat is unavailable on this site."<br/>and stops, without sending a question
    end
    API->>API: Per-IP rate limit, sign token {sid: session_id, exp: now + 1800}
    API-->>W: {token, expires_at}
    alt token request failed
        W->>W: "Can't reach support — retrying…", back off (3 s, 6 s … 60 s), ask again
    end
    User->>W: Type question, choose corpus
    opt token expires within 60 s
        W->>API: POST /auth/session (a new token first)
    end
    W->>API: POST /chat/stream {query, corpus_id, session_id, transcript}, Authorization: Bearer token
    API->>API: require_chat_credential: API key, or verify signature, expiry, sid == session_id
    alt invalid or expired credential
        API-->>W: 401 JSON, graph not called
        W->>API: New token, send the same question once more (a second 401 hands it back)
    end
    API->>API: Per-IP rate limit rate_limit.requests_per_minute
    alt over the limit
        API-->>W: 429 JSON, graph not called
        W->>W: Question back in the input: "Too many messages. Wait a minute and try again."
    end
    API->>API: AgentInput from the body (channel_id="web")
    API-->>W: 200 text/event-stream; each event below is one "data: <JSON>" line
    API->>G: astream(initial state, thread_id=session_id, stream_mode=["custom", "values"])
    G->>G: route_intent(query, transcript)
    alt escalation intent
        G->>S: send(EscalationPayload)
        S-->>G: EscalationResult (or an error, which is logged)
        G-->>API: answer = confirmation, escalation_flag = true (or a failure message and false)
    else retrieve
        G-->>API: custom {stage: retrieving} (retrieve node starts)
        API-->>W: {type: status, stage: retrieving}
        W->>W: Thinking bubble: "Searching documents…"
        G->>VS: similarity_search_with_relevance_scores(query, k=retrieval.top_k (12), filter={corpus_id})
        VS->>E: embed_query(query)
        E-->>VS: query vector
        VS->>DB: rpc match_chunks(query_embedding, match_count, filter)
        DB-->>VS: rows (content, metadata, similarity)
        VS-->>G: retrieved_chunks
        G->>G: grade_relevance(scores)
        alt insufficient
            G-->>API: refusal message, refusal_triggered = true
        else sufficient
            G-->>API: custom {stage: generating} (generate node starts)
            API-->>W: {type: status, stage: generating}
            W->>W: Thinking bubble: "Writing answer…"
            G->>L: astream(SystemMessage(corpus prompt + context) + HumanMessage(query))
            L-->>G: "Sources: [A — s] [B — t]" + blank line (streamed chunks)
            alt Sources block has no citations
                G->>L: stop reading (close the model stream)
                G->>G: answer = "", citations = []
            else citations present
                G-->>API: custom {type: sources, citations}
                API-->>W: {type: sources, citations}
                W->>W: Show the source chips
                loop each answer text delta (a trailing Sources line is held back)
                    L-->>G: text
                    G-->>API: custom {type: token, text}
                    API-->>W: {type: token, text}
                    W->>W: Append to the bubble; re-render sanitized Markdown (at most once per frame)
                end
            else reply does not start with "Sources:" (fallback)
                L-->>G: whole reply, nothing streamed
            end
            G->>G: _parse_response(full text read) → answer, citations
            G->>G: check_confidence_node → confidence = max score
            G->>G: route_confidence(citations)
            alt no citations
                G-->>API: refusal message, refusal_triggered = true
            else citations present
                G-->>API: answer + citations
            end
        end
    end
    G->>DB: checkpoint state (AsyncPostgresSaver)
    API-->>W: {type: final, answer, citations, refusal, escalated, request_id} (built from the last values state), then the response ends
    W->>W: Replace the streamed bubble with the final answer; save only it to sessionStorage, show the unread dot if the panel is closed
    W-->>User: Render answer (DOMPurify.sanitize(marked.parse(...))) and sources
```

If the graph raises, `/chat/stream` logs the full exception on the server (`logger.exception`) and ends the stream with a `final` that carries a generic answer ("Sorry, something went wrong. Please try again.") and no exception text; the status stays `200`. Errors before the stream starts (`401`, `422`, `429`) are normal JSON responses and run no graph. When the client disconnects, Starlette cancels the response and with it the graph run.

**`POST /chat/stream` event protocol.** The body is the same as `POST /chat`: `{query, corpus_id, session_id, transcript}`. The reply is `text/event-stream` with `Cache-Control: no-store` and `X-Accel-Buffering: no`; each event is one `data: <JSON>` line followed by a blank line.

- `POST /chat` never streams: it runs `ainvoke` and returns one JSON reply, `{answer, citations, refusal, escalated, request_id}`.
- The server runs `astream(..., stream_mode=["custom", "values"])` and sends, in order, zero or more progress messages `{"type": "status", "stage": "retrieving" | "generating"}`, at most one `{"type": "sources", "citations": [str, ...]}` before any token, zero or more answer text deltas `{"type": "token", "text": str}`, then always exactly one `{"type": "final", answer, citations, refusal, escalated, request_id}`. The retrieve node emits `retrieving` when it starts and the generate node emits `generating` when it starts (through LangGraph's stream writer, `src/agent/stream_events.py`; under `ainvoke` these events are dropped). So a sourced answer or an unsourced-answer refusal gets both steps, a relevance refusal gets only `retrieving`, and an escalation gets only `final`. `final` is built from the last `values` state, exactly as `POST /chat`'s reply is built from the `ainvoke` result. On a graph error, `final` carries the generic answer above with `request_id: ""`.
- `final` is the truth; everything before it is a preview. The widget treats an event with no `type` field as `final`. A `status` message only changes the thinking bubble's text (`retrieving` → "Searching documents…", `generating` → "Writing answer…"); the question stays pending until `final`, and only the final answer goes to `sessionStorage` and the transcript. On `sources` the widget shows the chips under the thinking bubble; each `token` appends to the answer text, and the bubble re-renders it as `DOMPurify.sanitize(marked.parse(text))`, the same path as a final answer, at most once per animation frame. While the answer streams, the message list follows the text only if it was already at the bottom (within 40 px). Scrolled further up, a "jump to latest" arrow shows over the bottom of the list; clicking it scrolls to the newest message (instantly under `prefers-reduced-motion`), hides it, and the list follows the text again. `final` replaces the streamed text, chips and refusal/escalated styling. If the response fails or ends before `final`, the partial bubble is removed and the question goes back in the input. Other `type` values are ignored.
- **Sources first, then answer text.** The prompts ask the model to start with its Sources block, then a blank line, then the answer. The async generate node reads the model with `llm.astream` and runs a small state machine over the text (`_StreamReader` in `src/agent/nodes/generate.py`): (1) buffer while the reply, after leading whitespace, could still start with `Sources:`; (2) buffer the Sources block until it ends (the first blank line or other non-citation line, the same rule `_parse_response` uses, or the end of the stream); if it has no citations, close the model stream and return `answer=""`, `citations=[]`, so the turn becomes a refusal with no `sources` or `token` sent; (3) emit `sources` just before the first answer text (a cited block with no answer text also ends as a refusal, so it sends no `sources`), then the answer as `token` events without its leading and trailing whitespace, holding back the last line while it could still start a `Sources:` line, so a repeated Sources block after the answer is never streamed; (4) **fallback:** if the reply does not start with `Sources:` (sources written last), emit nothing and parse at the end, so that turn streams no text. The node always returns `_parse_response` of the full text it read, so the joined tokens equal the final answer, and a `POST /chat/stream` turn and a `POST /chat` turn end in the same state. Under `ainvoke` the events are dropped.

The widget keeps the question it sent until its `final` arrives and sends nothing else meanwhile. Before sending, it replaces a token that expires within 60 s. A `401` means the server ran no graph, so the widget drops the token, gets a new one and sends the question once more; a second `401` in a row hands the question back. A `429` hands it back with "Too many messages. Wait a minute and try again."; so does a `429` on the replacement token request, while any other failure to get a token shows "Connection error" and hands it back. Any other failure (another status, a network error, or a body that ends without `final`) hands it back without resending, because the server may already have answered it. Failed token requests back off (3 s, doubling, up to 60 s; reset after a token or an answer), which keeps a retry loop to about five `POST /auth/session` calls in its first minute, under the 10/min limit.

Every API URL is built from the script tag's `data-api-url` (default: the host page's origin). When the API is on another origin, `POST /auth/session`, `POST /chat` and `POST /chat/stream` need that origin in `CORS_ALLOWED_ORIGINS`. A token request blocked by CORS looks like any network error, so the widget treats a network error on the *first* token request to another origin as "not allowed" and stops; later failures, and any failure on the same origin, are outages and are retried.

Nothing stays open between answers. The widget asks for a token only while someone is looking at the chat: the panel is open and the tab is visible (at page load too, when the tab's saved state is `compact` or `large`). Each question is one request that ends after `final`. A request in flight is not cancelled when the panel is minimised or the tab is hidden: the answer still arrives, is saved, and sets the unread dot. On Cloud Run an open request is a billed request, so an idle panel holds none. A token retry that comes due while nobody is looking does nothing. A closed widget makes no requests.

`POST /chat` has the same credential check and graph, run with `ainvoke` and answered as one JSON reply (API key, or a session token whose `sid` equals `body.session_id`; otherwise `401` and the graph is not called). It builds `AgentInput` directly from the request body (`channel_id="web"`). With the API key it creates a `session_id` when none is supplied; with a session token an empty `session_id` is a `401`.

### 3.2 Graph state machine

```mermaid
stateDiagram-v2
    [*] --> RouteIntent
    RouteIntent --> Escalate: request for a human,<br/>or "yes"/"ok" right after a refusal offer
    RouteIntent --> Retrieve: otherwise
    Retrieve --> GradeRelevance
    GradeRelevance --> Generate: best score ≥ threshold,<br/>or ≥ 3 chunks ≥ 0.6 × threshold
    GradeRelevance --> Refuse: no chunks or scores too low
    Generate --> CheckConfidence
    CheckConfidence --> Answered: citations non-empty
    CheckConfidence --> Refuse: citations empty
    Escalate --> [*]
    Refuse --> [*]
    Answered --> [*]
```

### 3.3 Ingestion

```mermaid
sequenceDiagram
    autonumber
    participant CLI as scripts/ingest.py --corpus-id X
    participant CFG as load_config()
    participant P as MarkdownParser
    participant C as chunk_document
    participant E as Embedder
    participant VS as SupabaseVectorStore (service role key)
    participant DB as chunks table

    CLI->>CFG: read config.yaml + .env
    CLI->>VS: build_vector_store(config, embedder, write=True)
    loop each *.md in data/corpus/X (sorted)
        CLI->>P: parse(file)
        P-->>CLI: ParsedDocument(title, corpus_id, doc_id, sections)
        CLI->>C: chunk_document(doc, style=vector_store.chunking)
        C-->>CLI: Chunk[] (header prepended to content)
        CLI->>VS: add_documents(Document[] with metadata)
        VS->>E: embed_documents(texts)
        E-->>VS: vectors
        VS->>DB: insert content, metadata, embedding
        CLI->>CLI: sleep 30 s between files (rate limit)
    end
```

Chunk metadata written to `chunks.metadata`: `doc_id`, `corpus_id`, `source_filename`, `section_title`, `chunk_index`. The `corpus_id` comes from the document's YAML frontmatter key `corpus:`, not from the `--corpus-id` flag. The flag only picks the folder.

`vector_store.chunking` in `config/config.yaml` sets how documents are chunked, for `scripts/ingest.py` and `/admin/upload` alike. `section` (the live setting until PER-41) puts the section title before each chunk and makes an `Overview` chunk from the text before the first `##` heading, even when that text is only the `# Title` line. `titled` (PER-41, the live setting) starts every chunk with `Document Title — Section` and makes no chunk from a heading-only preamble. A table holds one style, so trying another means ingesting into a separate table with its own copy of the search function, and pointing `vector_store.table_name` and `vector_store.query_name` at them. `RAG_CONFIG_PATH` names an alternative config file for such experiments.

### 3.4 Agent state

`AgentState` (`src/agent/state.py`) is the only object passed between nodes:

| Key | Type | Written by |
|---|---|---|
| `query`, `channel_id`, `corpus_id`, `session_id`, `transcript` | input | `_build_initial_state` (from `AgentInput`) |
| `request_id` | `str` (UUID per turn) | `_build_initial_state` |
| `retrieved_chunks` | `list[dict]` (`text`, `doc_id`, `source_filename`, `section_title`, `similarity_score`) | `retrieve` |
| `answer`, `citations` | `str \| None`, `list[str]` | `generate`, `refuse`, `escalate` |
| `confidence` | `float` (max similarity) | `check_confidence_node` |
| `refusal_triggered` | `bool` | `refuse` |
| `escalation_flag` | `bool` | `escalate` |

---

## 4. Component breakdown

### Entry points

| File | Responsibility | Inputs → outputs | Key dependencies |
|---|---|---|---|
| `main.py` | Local dev server. Runs uvicorn on `0.0.0.0:8000` with `reload=True`. | — → HTTP server | `uvicorn` |
| `src/api/app.py` | FastAPI app. The `lifespan` hook loads config, builds the embedder, vector store, LLM and escalation handler, opens an `AsyncConnectionPool` (max 5, autocommit, `prepare_threshold=0`), stores the pool on `app.state.pool`, runs `AsyncPostgresSaver.setup()` and compiles the graph. When `CORS_ALLOWED_ORIGINS` is not empty, `CORSMiddleware` is added as the app is built (the list is parsed by `parse_cors_allowed_origins`, the same parser `load_config` uses): only listed origins get CORS headers, for `POST` with `Authorization` and `Content-Type`, and no credentials. An empty list adds no CORS headers (same-origin only). Routes: `GET /` (the sample "Meridian Labs" host page, `static/sample.html`, which embeds the widget with one script tag), `/widget/*` (the widget bundle from `static/widget/`), `/static/*` (the sample page's own assets), `GET /health` (`SELECT 1` on the shared pool; also returns `commit`, from the `BUILD_COMMIT` env var baked in at build time or `unknown`, and `retrieval.top_k`, nothing else), `GET /corpora` (no credential; each id in `corpus.ids`, in config order, with `document_count`, the `*.md` files directly in `data/corpus/<id>` on disk, not the documents in the database; the image ships no `data/`, so on Cloud Run only files uploaded to that instance are counted), `POST /auth/session` (no credential; body `{"session_id"}` of 1–128 chars from `[A-Za-z0-9-]`, else `422`; returns `{"token", "expires_at"}`, a session token valid for that `session_id` only for `auth.session_token_ttl_seconds`; limited to `auth.token_requests_per_minute` per client IP, read on each request). Per-IP limits use the key from `rate_limit_key`: the peer address, or, with `TRUSTED_PROXY_HOPS` = N, the Nth `X-Forwarded-For` entry from the right (the address the outermost trusted proxy saw; entries further left are client-controlled and never used; a missing or non-IP entry falls back to the peer). Behind Cloud Run the peer is Google's front end, so without this setting every visitor shares one bucket. The first keyed request logs the peer, the raw header and the key once, at `WARNING` so the line reaches stderr (and Cloud Run's logs) without a logging configuration, to confirm the setting after a deploy, `POST /chat` (requires `Authorization: Bearer <credential>`, checked by the `require_chat_credential` dependency in `src/api/auth.py`. The credential is either `CHAT_API_KEY`, compared with `hmac.compare_digest`, which keeps the old behaviour of creating a `session_id` when the body has none; or a session token from `POST /auth/session`, which is accepted only when `body.session_id` is set and equals the token's `sid`. Anything else gets `401 {"detail": "Not authenticated"}` with `WWW-Authenticate: Bearer`; the reason is logged at `INFO` without the credential. Auth runs before the limit of `rate_limit.requests_per_minute` per client IP is counted, so rejected requests do not use it up), `POST /chat/stream` (the same body, `require_chat_credential` dependency and per-IP limit as `POST /chat`, counted in its own bucket; answered as Server-Sent Events by `_stream_turn`, which runs `astream_graph` and forwards node events as `{"type": "status", "stage"}`, `{"type": "sources", "citations"}` and `{"type": "token", "text"}` (`_stream_event` drops anything else), then always ends with one `{"type": "final", ...}`; a graph error is logged with its traceback and the `final` carries a generic answer with no exception text; see the `POST /chat/stream` event protocol in §3.1), `POST /admin/upload` (`X-Admin-Key` compared with `hmac.compare_digest`, `403` on mismatch; returns `400 Invalid corpus_id` unless `corpus_id` is in `corpus.ids`, checked before any path is built or the file is read). | JSON / Server-Sent Events / multipart → `{answer, citations, refusal, escalated, request_id}` | `fastapi`, `slowapi`, `psycopg_pool`, `langgraph-checkpoint-postgres` |
| `scripts/ingest.py` | CLI that ingests one corpus folder, or one file with `--file`. `--drop-and-recreate` only prints a warning; you must run the migration yourself. | Markdown files → rows in `chunks` | parser, chunker, embedder, vector store |
| `scripts/eval.py` | Eval harness. Sends each dataset record to `POST /chat` and scores refusal, escalation and citation behaviour. It also detects refusals worded by the LLM itself. Answerable replies that pass the checks are graded by a Claude judge (`anthropic` SDK, structured output `{reasoning, verdict}`, settings in `eval.judge`) against the case's `gold_answer`; only `correct` passes, and a failed judge call fails that attempt alone as `judge_error`. Sends `Authorization: Bearer <key>` and exits before any request if no key is set, or, for a judged run, if an answerable case has no `gold_answer` (the message names it) or `ANTHROPIC_API_KEY` or the `eval` extra is missing. Paces requests under the `/chat` rate limit and retries on `429`. `--repeat N` (default 1, an integer of at least 1) runs every case N times, one full pass after another, and reports a pass rate per case, per dataset category and overall, plus the cases that pass in some runs and fail in others. Every run also reports the verdict counts per category, the judge errors (apart from wrong answers), and the judge's calls and tokens (summed from the API `usage`). `--rescore` re-scores a saved results file offline: it never calls the judge, reuses each saved verdict, and reports the run as unjudged when an attempt has none. Before the first request it reads the target's `GET /health` and records its commit and `top_k`. With `--output` it saves the file after every attempt (temporary file, then `os.replace`), so a crash leaves `"complete": false`; `--resume <file>` runs only the missing attempts and refuses (exit 2) a file whose dataset, `--repeat`, judge setting, or target commit or `top_k` differ. Flags: `--api-key` (default env `CHAT_API_KEY`), `--dataset`, `--repeat`, `--rate`, `--max-retries`, `--base-url`, `--trace`, `--output`, `--rescore`, `--no-judge`, `--resume`. | `data/eval/eval_dataset_v3.json` (or `--dataset`) → console report + optional JSON `{"dataset", "target", "repeat", "judge", "complete", "attempts_done", "attempts_total", "summary", "results"}`, with every attempt in `results`, verdict counts in `summary.verdicts_by_category`, and `judge` = `{model, effort, calls, errors, input_tokens, output_tokens}` (`null` when unjudged) | `httpx`, `anthropic` (optional `eval` extra) |
| `scripts/retrieval_eval.py` | Retrieval-only eval (PER-30, sections in PER-41). Embeds each answerable query, searches its corpus the way the retrieve node does, and reports where the expected documents and sections rank at each K (`--ks`, default 5,8,10,20), with `--runs` searches per query to flag unstable cases. No chat model calls. | dataset → console report + optional JSON | embedder, vector store (anon key) |
| `scripts/serve_local.py` | Runs the same app on `127.0.0.1:8000` without reload, on an event loop that psycopg's async pool can use on Windows (`--port` to change). | — → HTTP server | `uvicorn` |
| `scripts/deploy.ps1` | Routine Cloud Run deploy (PER-44). Run from a clean clone or worktree at the latest `origin/master`; stops at the first failed step. Builds that commit with Cloud Build (`_BUILD_COMMIT=<HEAD>`) and deletes that build's source upload from Cloud Storage whatever the build's outcome. Takes the digest from that build only, runs `gcloud run deploy --image <image>@<digest>` (env vars untouched), then checks that a new revision is Ready, serves 100% of traffic, runs that digest, and that `GET /health` reports the built commit. Only after those checks pass (PER-58) it deletes every other image in the Artifact Registry repository with `gcloud artifacts versions delete --async`, without waiting for the deletes, so the free 0.5 GB of storage holds the live image alone; it deletes nothing if the live digest is not in the listing, and a failed cleanup is a warning, not a failed deploy. Because the old image is gone, rollback after a finished deploy is "revert on `master` and deploy again"; if a post-deploy check fails, nothing was deleted and the script prints the `update-traffic` command for the previous revision. `-DryRun` runs the checks and prints the commands, building, deploying and deleting nothing. See [runbook section 12](docs/runbooks/cloud-run-auth-rollout.md#12-routine-deploys-scriptsdeployps1-per-44). | `HEAD` of `origin/master` → new Cloud Run revision | `gcloud`, `git` |

### Agent (`src/agent/`)

| File | Responsibility | Inputs → outputs |
|---|---|---|
| `graph.py` | `build_graph()` wires the nodes and edges and compiles them with the checkpointer. `ainvoke_graph` / `astream_graph` build the initial state (there is no sync entry point: the generate node is async, so the graph cannot run under `graph.invoke`) and use `session_id` as the LangGraph `thread_id`; `astream_graph` yields `(mode, chunk)` pairs from `astream(stream_mode=["custom", "values"])` for `POST /chat/stream`. | deps → compiled graph; `AgentInput` → `AgentState` |
| `stream_events.py` | `emit(payload)`: sends a custom stream event through LangGraph's `get_stream_writer()`; does nothing outside a graph run. Defines the progress stages `retrieving` and `generating`. | payload → custom stream event |
| `state.py` | `AgentState` TypedDict. The comment marks it as a locked schema. | — |
| `routing/intent_router.py` | `route_intent`: regexes for requests for a human (for example "speak to a person", "connect me with an agent", "I need to talk to HR directly"), not for questions that only mention one, plus a short "yes"/"ok" reply when the last assistant message is the refusal offer. | state → `"escalate"` \| `"retrieve"` |
| `nodes/retrieve.py` | `make_retrieve_node`: emits the `retrieving` progress event, then runs a top-k similarity search filtered by `corpus_id` (`k = retrieval.top_k`). | `query`, `corpus_id` → `retrieved_chunks` |
| `routing/grade_relevance.py` | `make_grade_relevance`: returns `sufficient` if `max(score) ≥ confidence_threshold`, or if 3 or more chunks score `≥ 0.6 × threshold` (the distributed-fact fallback). | `retrieved_chunks` → `"sufficient"` \| `"insufficient"` |
| `nodes/generate.py` | `make_generate_node`: emits the `generating` progress event, builds `[doc_id — section]` context blocks and picks a system prompt for the corpus (Meridian Labs persona). The node is async: it reads the model with `llm.astream`, joins list-style content parts, and runs `_StreamReader` over the text, which emits the `sources` and `token` events of a streamed turn and closes the model stream early on an empty Sources block (see the `POST /chat/stream` event protocol in §3.1). It returns `_parse_response` of the full text read, which parses the `Sources:` block into citations. | chunks + query → `answer`, `citations` |
| `routing/check_confidence.py` | `check_confidence_node` writes `confidence = max(similarity_score)`. `make_route_confidence` routes only on whether citations exist; the confidence value is recorded but not used for routing. | state → `confidence`; state → `"confident"` \| `"uncertain"` |
| `nodes/refuse.py` | Terminal node. Returns a fixed refusal that offers a support agent and adds the turn to the transcript. | state → `answer`, `refusal_triggered=True` |
| `nodes/escalate.py` | Terminal node. Builds an `EscalationPayload` (transcript capped at the last 3000 characters) and calls `handler.send()`. If sending fails, the error is logged, the user is told it was not sent, and `escalation_flag` is false. | state → `answer`, `escalation_flag` |

### Supporting packages

| Module | Responsibility | Key dependencies |
|---|---|---|
| `src/api/session_token.py` | Signs and verifies session tokens with the stdlib only: `base64url(payload) + "." + base64url(HMAC-SHA256(SESSION_TOKEN_SECRET, payload))`, payload `{"sid", "exp"}`. `verify_token` checks the signature (`hmac.compare_digest`), then `exp > now()`, then `sid == session_id`, returns `exp`, and raises `InvalidToken` with a log-only reason. `is_expired(exp)` is that expiry check, on the same clock. `now()` is the module's only clock, so tests can patch it. | stdlib |
| `src/api/models.py` | Pydantic request and response bodies (`ChatRequest`, `ChatResponse`, `SessionTokenRequest`, `SessionTokenResponse`). | `pydantic` |
| `src/config.py` | Loads `config/config.yaml` and `.env` into typed `AppConfig` dataclasses. Raises `ValueError` if a required secret is missing. `parse_cors_allowed_origins` turns `CORS_ALLOWED_ORIGINS` into a list of browser-style origins (lowercase, no default port) and raises `ValueError` for `*`, a path, a query or credentials; `app.py` calls it too, because CORS middleware is fixed before `lifespan` loads the config. `parse_trusted_proxy_hops` reads `TRUSTED_PROXY_HOPS` (0–5) the same way, for the rate limiter's key function. | `pyyaml`, `python-dotenv` |
| `src/gateway/router.py` | `build_llm()`: uses `ChatOpenAI(base_url=…, api_key=ARK_API_KEY)` when `provider == "openai"` and `api_base_url` is set; otherwise `init_chat_model(model, model_provider, temperature)`. | `langchain-openai`, `langchain` |
| `src/gateway/cost_tracker.py` | `track_cost` decorator that records token usage, estimated cost and latency on a response. **Defined but not used anywhere in the current code path.** | — |
| `src/retrieval/embedder.py` | `build_embedder()`: `OpenAIEmbeddings` (custom `base_url`, `dimensions`, `check_embedding_ctx_length=False` for Ark) or `GoogleGenerativeAIEmbeddings`. | `langchain-openai`, `langchain-google-genai` |
| `src/retrieval/vector_store.py` | `build_vector_store()`: `SupabaseVectorStore` on table `vector_store.table_name` with `query_name="match_chunks"`. Uses the anon key for reads and the service role key when `write=True`. | `supabase`, `langchain-community` |
| `src/ingestion/parsers/base.py` | `ParsedDocument` dataclass and the `DocumentParser` protocol. | — |
| `src/ingestion/parsers/markdown_parser.py` | Parses YAML frontmatter (`title`, `corpus`, `doc_id`, …) and splits the body on `## ` headings. Text before the first heading, or a file with no headings, becomes an `Overview` section. | `pyyaml` |
| `src/ingestion/chunker.py` | Splits each section into chunks with `RecursiveCharacterTextSplitter(2000, 200)`, in the style set by `vector_store.chunking`: `section` puts the section title at the start of each chunk; `titled` (live) starts every chunk with `Document Title — Section` and makes no chunk from a heading-only preamble (see §3.3). | `langchain-text-splitters` |
| `src/channels/base.py` | `AgentInput` dataclass and the `ChannelAdapter` protocol. | — |
| `src/channels/email.py` | `EmailChannelAdapter` stub. **Not mounted in the app.** | — |
| `src/escalation/handler.py` | `EscalationHandler` protocol and the `build_escalation_handler()` factory (`stub` or `slack`). | — |
| `src/escalation/slack_handler.py` | Posts Block Kit sections (summary, query, session, time, transcript capped at 2000 characters) to the webhook. Raises `EscalationError` on any status other than 200. | `httpx` |
| `src/escalation/stub_handler.py` | Logs the payload. Makes no network calls. | — |
| `src/escalation/types.py` | `EscalationPayload`, `EscalationResult`, `EscalationError`. | — |

### Data, storage and deployment

| Path | Purpose |
|---|---|
| `data/corpus/{customer_support,hr_portal,internal_it}/` | 45 synthetic Markdown documents (15 per corpus) with YAML frontmatter. |
| `data/eval/` | Eval datasets (`eval_dataset.json`, `_v2`, `_v3`, 28 records each) and saved result runs. |
| `migrations/001_create_chunks_table.sql` | `chunks(id BIGSERIAL, content TEXT, metadata JSONB, embedding vector(1024))`, an HNSW cosine index, a GIN index on `metadata`, and the `match_chunks(query_embedding vector(1024), match_count, filter)` function that returns `1 - (embedding <=> query)` as `similarity`. |
| `migrations/002_create_checkpointer_tables.sql` | Placeholder only. The app creates the checkpointer tables at startup with `checkpointer.setup()`. |
| `widget/`, `static/widget/` | The embeddable chat widget, served at `/widget/` and copyable to any static host. Its source is a React app in TypeScript (strict) in `widget/src/`; Vite builds it into `static/widget/` (git-ignored): `rag-widget.js`, one ES module with React, `marked` and `DOMPurify` bundled in (versions pinned in `widget/package-lock.json`), and `rag-widget.css`. No hashes, no extra chunks, no CDN, no `window` globals. CI fails if `rag-widget.js` is over 105 KB gzipped (the owner raised the PER-46 budget from 90 KB because React plus react-dom is about 69 KB gzipped, not the estimated 45 KB). `main.tsx` finds its tag with `script[data-rag-widget]` (module scripts have no `document.currentScript`; one widget per page, extra tags are ignored with a warning) and renders with `createRoot` into `#rag-widget-root`, an open Shadow DOM with `position: fixed` and `z-index: 2147483000`. All widget CSS (`rag-widget.css`, linked from the shadow root) lives there, so host and widget styles cannot reach each other; CSS custom properties are set with `style.setProperty`, never a `style` attribute or inline `<style>`. **Modules:** `settings.ts` (the `data-*` settings), `store.ts` (`sessionStorage`, `CORPORA`), `connection.ts` (token, streamed requests, backoff; no DOM), `useChat.ts` (the chat state hook over the connection), `starters.ts` (`STARTERS`), `icons.tsx`, and the components `App.tsx` (panel state, launcher, `Esc`), `Header.tsx`, `MessageList.tsx` (messages, source chips under each answer, and the "jump to latest" arrow, PER-56) and `InputArea.tsx` (the question input has `name="question"`, PER-64, so browsers do not warn about an unnamed field). Answers are the only HTML that carries data, always `DOMPurify.sanitize(marked.parse(...))` (`answer.ts`), and the only `dangerouslySetInnerHTML`; React escapes everything else. **Settings** come from `data-*` attributes on the tag (`data-api-url`, `data-position`, `data-offset`, `data-title`, `data-primary-color`, `data-greeting`, `data-slack-join-url`); a bad value falls back to its default with one console warning. **Panel states** `closed` → `compact` (380 px) → `large` (up to 720 px), with enlarge, shrink and minimise buttons and `Esc`; below 640 px an open panel fills the screen. **Per-tab state** lives in `sessionStorage` under `rag_widget.session_id`, `.state`, `.corpus`, `.messages` (data only, last 50), `.transcript` and `.unread`; every value is validated on read and a corrupt one is discarded. **Connection:** nothing stays open between answers. While the panel is open and the tab is visible it holds a token from `POST /auth/session`, replaced before a send when it expires within 60 s. Each question is one `POST /chat/stream` with `Authorization: Bearer <token>`, read as Server-Sent Events until `final`. After a `401` it gets a new token and sends the question once more; a `429` or any other failure hands the question back to the user. Failed token requests back off (3 s doubling to 60 s) to stay under the token rate limit, showing "Can't reach support — retrying…". |
| `static/sample.html`, `static/sample.css` | The sample "Meridian Labs" host page served at `GET /`: a fictional client site that loads the widget with one script tag. |
| `deploy/Dockerfile`, `cloudbuild.yaml` | A `node:26-slim` stage runs `npm ci && npm run build` in `widget/`; only its two output files are copied into the final `python:3.12-slim` image, which has no Node. That image runs uvicorn on `$PORT` (8080) with `--proxy-headers`, as a non-root user. Cloud Build pushes it to Artifact Registry for Cloud Run, and passes `_BUILD_COMMIT` into the image as `BUILD_COMMIT`, which `GET /health` reports. Routine deploys go through `scripts/deploy.ps1` (see Entry points), which deploys the image by the digest of the build it started and then keeps only that image in the registry (see Entry points). The sample page, the widget and the API are served by the same service, so the demo is same-origin and needs no `CORS_ALLOWED_ORIGINS`. Set `TRUSTED_PROXY_HOPS=1` on Cloud Run so rate limits count each visitor (`--proxy-headers` alone does nothing there: uvicorn trusts forwarded headers only from `127.0.0.1`). |
| `deploy/cloud-scheduler-keepalive.yaml` | Cloud Scheduler job that calls `GET /health` every 72 h so the Supabase project does not pause. |
| `tests/` | Pytest unit tests for escalation, generation parsing, relevance grading, parsers, retrieval, config loading and the API hardening (`/admin/upload` corpus check, `/health` pool reuse, `/chat` rate limit, API-key and session-token auth, `POST /auth/session`, and that the `/ws` route removed in PER-63 stays gone), `POST /chat/stream` through the real app, auth dependency, rate limiter and compiled graph with only the chat model and vector store faked (`test_chat_stream.py`: progress events then `final`; with a fake model whose chunks split `Sources:` and the blank line, `sources` then tokens that join to the final answer, an empty Sources line that refuses and closes the model stream early, and sources written last that stream no tokens; escalation, relevance refusal, graph errors before and after tokens, `final` equal to the `POST /chat` reply, and `401`, `422` and `429` before any graph run), CORS (preflights with the allow-list empty and set, accepted and refused origins, `CORS_ALLOWED_ORIGINS` parsing in `test_config.py`; the real middleware, not mocks), the sample page and `/widget` routes, and the `eval.py` harness (`--api-key` handling, pacing and `429` retries, dataset selection, refusal scoring, and `--repeat` pass rates against a fake `/chat`). `test_auth.py` unit-tests token sign and verify. `widget_browser/` holds Playwright browser tests for the embeddable widget against a local static server that serves the real bundle, with only the API stubbed (`POST /auth/session` and `POST /chat/stream` via `page.route`, or the test server's scripted `/chat/stream` where the test needs a real request): launcher, style isolation and XSS (`test_widget_launcher.py`), token requests, backoff, refresh before send, one resend after a `401`, and `429` and other failures handing the question back, under a fake page clock (`test_widget_reconnect.py`), panel states, `Esc` and phone layout (`test_widget_panel.py`), `data-*` settings and the retrying and unavailable messages (`test_widget_settings.py`), `sessionStorage` persistence across two real pages (`test_widget_persistence.py`), the Content Security Policy in [docs/embedding.md](docs/embedding.md#content-security-policy), served as a real header with a real streamed request (`test_widget_csp.py`), and streamed turns with scripted event sequences: progress text, `final` or a `type`-less answer, error `final`, a stream cut or ended without `final`, events split across chunks, minimising mid-stream, and only final answers in `sessionStorage`, plus (PER-55) source chips that stay under the answer bubble while tokens stream and keep their place on `final`, chips under the bubble on a fallback turn, and no chips on an empty-sources refusal (`test_widget_stream.py`), and the "jump to latest" arrow: hidden at the bottom and within 40 px, shown when scrolled up, click and keyboard use, following a stream after a jump, and its position at every panel size (`test_widget_jump_latest.py`). Also: `test_deploy_script.py` runs the real `scripts/deploy.ps1` against a throwaway git origin and a fake `gcloud` (stops on failure, deploys only this build's digest, deletes the build upload and every other image only after the checks pass, and warns instead of failing when cleanup fails); `test_chunker.py` (the `section` and `titled` styles), `test_vector_store.py` (`match_chunks` asked for `k` rows), `test_retrieve.py`, `test_retrieval_eval.py` (recall@K scoring with canned searches) and `test_serve_local.py`. CI installs Chromium; locally run `uv run --extra dev playwright install chromium` once. |

---

## 5. Configuration and runtime environment

Settings that are not secret live in `config/config.yaml`. Secrets come from the environment (`.env` is loaded by `src/config.py` through `python-dotenv`). Only `src/config.py` reads `os.environ`; everything else receives an `AppConfig`.

### Environment variables

| Variable | Required | Default | Used by |
|---|---|---|---|
| `SUPABASE_URL` | **Yes** | — | Supabase REST client (`vector_store.py`) |
| `SUPABASE_ANON_KEY` | **Yes** | — | Read-path vector store in the API |
| `SUPABASE_SERVICE_ROLE_KEY` | **Yes** | — | Write-path vector store in `ingest.py` (bypasses RLS) |
| `SUPABASE_DB_URL` | **Yes** | — | psycopg pool for the checkpointer and `/health` (`postgresql://…` URI) |
| `ADMIN_API_KEY` | **Yes** | — | `X-Admin-Key` check on `POST /admin/upload` |
| `CHAT_API_KEY` | **Yes** | — | Bearer credential for `POST /chat` and `POST /chat/stream` (machine clients such as `eval.py`) |
| `SESSION_TOKEN_SECRET` | **Yes** | — | HMAC key that signs and verifies session tokens (`POST /auth/session`, `POST /chat`, `POST /chat/stream`); at least 32 bytes or `load_config()` fails |
| `ARK_API_KEY` | When provider is `openai` | `""` (a `"placeholder"` value is sent if empty) | `ChatOpenAI` and `OpenAIEmbeddings` |
| `GOOGLE_API_KEY` | When provider is `google_genai` | `""` | Gemini chat model and embeddings |
| `SLACK_WEBHOOK_URL` | When `escalation.backend: slack` | `""` (startup fails if empty) | `SlackEscalationHandler` |
| `LANGSMITH_API_KEY` | No | `""` | LangSmith tracing |
| `LANGSMITH_TRACING` | No | `false` | LangSmith tracing; `eval.py --trace` sets it to `true` |
| `CORS_ALLOWED_ORIGINS` | No | `""` (same-origin only) | Comma-separated origins (`scheme://host[:port]`, e.g. `https://www.client.com,https://client.com`) allowed to call the API from another origin: `CORSMiddleware` on `POST /auth/session`, `POST /chat` and `POST /chat/stream`. `*`, paths, queries and credentials make `load_config()` and app start-up raise `ValueError`. Leave empty when the widget page and the API share an origin (including behind a reverse proxy). |
| `TRUSTED_PROXY_HOPS` | No | `0` (key on the peer address) | How many proxies in front of the app append to `X-Forwarded-For`. The per-IP limits on `POST /auth/session`, `POST /chat` and `POST /chat/stream` count against the entry that many places from the right. `1` on Cloud Run (add one per extra proxy, such as a client's reverse proxy). Anything but a whole number 0–5 makes `load_config()` and app start-up raise `ValueError`. |
| `PORT` | No (container only) | `8080` | Dockerfile `CMD` |

The seven required variables are checked by `load_config()`, which raises an error if one is missing (or if `SESSION_TOKEN_SECRET` is shorter than 32 bytes). Both the API and the ingestion CLI call it, so both need all seven.

### `config/config.yaml`

| Key | Current value | Effect |
|---|---|---|
| `llm.provider` / `llm.model` | `openai` / `deepseek-v4.1-flash` | Selects the chat model in `build_llm()` |
| `llm.temperature` | `0.0` | Least random sampling. The hosted model is still not deterministic at `0.0`, so answers can vary between runs. |
| `llm.api_base_url` | BytePlus Ark endpoint | Switches to `ChatOpenAI(base_url=…)` |
| `embedder.provider` / `embedder.model` | `openai` / `skylark-embedding-vision` | Selects the embeddings class |
| `embedder.dimension` / `embedder.output_dimensionality` | `1024` / `1024` | `output_dimensionality` is passed to the API as `dimensions` |
| `embedder.api_base_url` | BytePlus Ark endpoint | Custom embeddings endpoint |
| `vector_store.provider` / `vector_store.table_name` | `supabase` / `chunks` | Vector store factory and table |
| `vector_store.query_name` / `vector_store.chunking` | `match_chunks` / `titled` | Search RPC, and how ingestion chunks documents (PER-41) |
| `retrieval.top_k` | `12` | Chunks per query (the only `top_k` setting). PER-41: with `titled` chunks, K=12 finds every gold section for 14 of 15 answerable cases in the retrieval eval (was 8, from PER-31). |
| `retrieval.confidence_threshold` | `0.25` | Relevance gate; the fallback floor is `0.6 ×` this value (0.15) |
| `escalation.backend` | `slack` | `stub` or `slack` |
| `escalation.demo_workspace_join_url` | placeholder URL | Loaded; not used in the server code |
| `rate_limit.requests_per_minute` | `20` | Per-IP limit on `POST /chat` and, in its own bucket, on `POST /chat/stream`; read on each request |
| `corpus.ids` / `corpus.paths` | three corpora | `ids` is the allow-list for `POST /admin/upload` and the list `GET /corpora` returns; `paths` is loaded but not read (the ingest CLI and the API build `data/corpus/<id>` themselves) |
| `admin.max_upload_bytes` / `admin.allowed_extensions` | `10485760` / `[".md"]` | Upload limits |
| `auth.session_token_ttl_seconds` | `1800` | Lifetime of session tokens issued by `POST /auth/session` (`expires_at = now + ttl`) |
| `auth.token_requests_per_minute` | `10` | Per-IP limit on `POST /auth/session`, read on each request |

### External services

| Service | Role | Protocol |
|---|---|---|
| BytePlus Ark (OpenAI-compatible) | Chat LLM and embeddings in the default config | HTTPS (OpenAI API) |
| Google GenAI (optional) | Alternative LLM and embeddings | HTTPS |
| Supabase | pgvector store (REST/RPC) and LangGraph checkpointer (direct Postgres) | HTTPS plus PostgreSQL wire |
| Slack | Escalation destination | Incoming webhook (HTTPS POST) |
| LangSmith (optional) | Tracing | HTTPS |
| Google Cloud Run, Cloud Build, Cloud Scheduler | Hosting, image build, keep-alive | — |

---

## 6. Trade-offs and extension points

### Current limitations

- **Embedding dimension is fixed in the migration.** `001_create_chunks_table.sql` declares `vector(1024)` to match `embedder.dimension`. Switching to an embedder with a different dimension means editing the column and the `match_chunks` signature, dropping and recreating the table, and ingesting again.
- **Relevance thresholds are tuned to one model.** `0.25` and the `0.6 ×` floor were tuned for the current embedder and corpus. A different embedding model gives a different score distribution.
- **Citation gate depends on output format.** `route_confidence` relies on the LLM following the `Sources: [...]` format. If a model ignores it, grounded answers are refused. The citation text is not checked against the retrieved chunks.
- **Keyword-based intent routing.** Escalation is detected with a regex, not a classifier. Paraphrases outside the pattern go to retrieval.
- **The client owns the transcript.** The checkpointer stores state per `session_id`, but each turn starts from the `transcript` the client sends. Server-side history is not used to build prompts, and the LLM sees only the current query.
- **Token issuing is anonymous.** Anyone can get a token for any well-formed `session_id`. Tokens stop reuse on another session and expire, but abuse is bounded only by the per-IP limits.
- **The widget runs inside someone else's page.** A host page with a strict Content Security Policy must allow the widget's origin in `script-src` and the API's `https:` origin in `connect-src`, or the widget cannot load or reach the API. An element with a `z-index` above `2147483000` can cover the launcher. The shadow root is open, so scripts on the host page can still reach into the widget.
- **A conversation lasts for one browser tab.** Widget state is in `sessionStorage`: a new tab or window starts a new session and an empty conversation, and closing the tab loses it. The last 50 messages are kept.
- **Ingestion is slow and not idempotent.** `ingest.py` sleeps 30 s between files, and running it again inserts duplicate rows. Nothing upserts by `doc_id`.
- **No old image to roll back to.** `scripts/deploy.ps1` keeps only the live image, to stay in the registry's free tier. A bad deploy that passed its checks is fixed by reverting on `master` and deploying again, not by sending traffic to the previous revision.
- **Uploads are not persistent.** `POST /admin/upload` writes the file to the container's ephemeral filesystem.
- **Unused code and config.** `cost_tracker.track_cost`, `EmailChannelAdapter`, `corpus.paths` and `escalation.demo_workspace_join_url` exist but are not read on the request path. `ragas` and `datasets` are dependencies, but `scripts/eval.py` does its own scoring without them.

### Extension points

| To change… | Seam | What to do |
|---|---|---|
| **The chat LLM** | `src/gateway/router.py` → `build_llm()` | Set `llm.provider` / `llm.model` (and `api_base_url` for OpenAI-compatible endpoints). Install the matching `langchain-<provider>` package. Any `BaseChatModel` works. |
| **The embedding model** | `src/retrieval/embedder.py` → `build_embedder()` | Set `embedder.*`. Add a branch for new providers. Recreate `chunks` with the new dimension and ingest again. |
| **The vector store** | `src/retrieval/vector_store.py` → `build_vector_store()` | Return any LangChain `VectorStore` that supports `similarity_search_with_relevance_scores(query, k, filter=…)` with scores in [0, 1] and `add_documents`. |
| **The checkpointer** | `src/api/app.py` `lifespan` → `build_graph(checkpointer=…)` | Pass any `BaseCheckpointSaver`, such as an in-memory saver for local runs. |
| **Escalation destination** | `src/escalation/handler.py` → `build_escalation_handler()` | Write a class with `send(payload) -> EscalationResult` and add a `backend` value. |
| **Graph nodes and routing** | `src/agent/graph.py` | Add a node factory under `nodes/` and a pure router under `routing/`, then register them with `add_node` / `add_conditional_edges`. Examples: a re-ranker after `retrieve`, or an LLM grader in place of `grade_relevance`. Changing `AgentState` keys invalidates existing checkpoints. |
| **Prompts and persona** | `src/agent/nodes/generate.py` → `_SYSTEM_TEMPLATES` | Add or edit one template per `corpus_id`. Keep the `Sources:` contract. |
| **New document formats** | `src/ingestion/parsers/` (`DocumentParser` protocol) | Add a parser that returns `ParsedDocument`, and select it by file extension in `ingest.py` and `/admin/upload`. |
| **Chunking strategy** | `src/ingestion/chunker.py` | Change the splitter or its size and overlap, then ingest again. |
| **New channels** | `src/channels/` (`ChannelAdapter` protocol) | Turn the raw input into `AgentInput` and mount a route in `app.py`. `EmailChannelAdapter` is the template. |
| **New corpus** | `data/corpus/<id>/`, `config.yaml`, `generate.py`, `ingest.py` | Add the documents with `corpus: <id>` in their frontmatter, add `<id>` to `corpus.ids` in `config.yaml` (`/admin/upload` rejects any other id), add a prompt template, add `<id>` to the `--corpus-id` choices in `ingest.py`, and add `[<id>, '<label>']` to `CORPORA` in `widget/src/store.ts` (the corpus buttons) and starter questions to `STARTERS` in `widget/src/starters.ts` (`tsc` fails until every corpus has them), then rebuild the widget. |

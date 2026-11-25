# Comprehension Report — Stage 6

**Target:** `D:\GitHub\rag-demo\docs\designs\rag-demo.md`
**FeatureRange:** Lines 1–437 | **DetailedRange:** Lines 438–722

---

### Feature Spec Paraphrase

**What this proposes**

The document proposes a portfolio chatbot demo for Upwork that answers support questions by retrieving answers from a fixed set of synthetic Markdown documents and citing its sources. When no document covers the question, it refuses to guess and offers a human handoff. When the customer accepts or asks for a person, the agent posts the full conversation to a Slack channel. A vertical-switcher toggle in the chat widget lets a buyer demo the same agent against three separate document corpora (Customer Support, HR Portal, Internal IT) without reloading or reconfiguring anything. A published eval score with five sub-metrics and a public GitHub repository are part of the deliverable so technical buyers can inspect and reproduce the results.

**How the existing system works, per this document**

There is no prior system. The document is a greenfield design. The design describes a new stack: a vanilla JavaScript chat widget communicates over WebSocket to a FastAPI server on Google Cloud Run, which invokes a LangGraph pipeline. The pipeline runs five steps — retrieve chunks from a Supabase pgvector table, grade their relevance, generate an answer, check the generated answer's confidence, and either return the answer or route to a refuse or escalate terminal node. Session state persists in a PostgreSQL checkpointer in the same Supabase database. All external dependencies (LLM, embedder, vector store, escalation channel) are instantiated through factory functions keyed off a YAML config file so a buyer can swap providers in two file changes.

---

### Implementation Plan Paraphrase

The implementation is divided into 12 build groups ordered by dependency. The first group sets up secrets isolation (.gitignore, .env.example) and the config loader before any other work begins, since every other module depends on it. Groups 2 through 4 build schema definitions, the ingestion pipeline, and the LangGraph agent nodes in that order. Groups 5 and 6 add the escalation handlers and LLM gateway. Group 7 wires up the FastAPI application and channel adapters. Group 8 creates the frontend (HTML/JS widget and stylesheet). Groups 9 and 10 build the evaluation dataset and eval script, then the deployment artefacts (Dockerfile and Cloud Scheduler job). Group 11 covers documentation (README, architecture doc, case study). Group 12 adds unit tests for each major component. The verification plan specifies local startup, ingestion smoke tests, retrieval smoke tests, unit tests, eval baseline, escalation smoke test, cold-start test, and static analysis as the gates before Loom recording.

---

### Findings

---

**Finding 1 — Blocker**
Affected scope: CUJ 3 ("Customer escalates"), LangGraph Node Topology section

CUJ 3 states that escalation can be triggered when the customer "typed a request to speak with a person." The LangGraph topology has no node or conditional edge that detects user intent to escalate. The only path to the `escalate` terminal node is through `check_confidence` returning `"uncertain"` after the generate step. A user who explicitly asks to speak with a human but whose message is phrased as a question (e.g., "Can I talk to someone?") will be run through retrieve → grade_relevance → generate → check_confidence, and the graph will almost certainly route to `generate → return` rather than `escalate`. There is no intent classifier, keyword trigger, or pre-graph routing step described anywhere in the document that would catch this case before retrieval begins. CUJ 3 cannot be fulfilled by the described architecture as written.

---

**Finding 2 — Major**
Affected scope: Node Topology table (Technical Plan), item 27 `check_confidence.py` (Detailed Plan)

`check_confidence` is described in both sections as a "Conditional edge function (not a node)." In LangGraph, conditional edge functions are pure routing callbacks that return a string key; they cannot read from or write to graph state. The document also says `check_confidence` "Writes `state['confidence']` as a float for tracing." These two properties are mutually exclusive in LangGraph's execution model. If it is a conditional edge function, it cannot write to state. If it must write `confidence`, it must be a full node that then has its own outgoing conditional edge. The design must resolve which model it uses.

---

**Finding 3 — Major**
Affected scope: `check_confidence` routing description (Technical Plan node table, item 27), CUJ 2

The routing rule for `check_confidence → escalate` is left unexplained. When `check_confidence` detects refusal indicators in the answer (phrases like "I don't have"), it routes to `escalate` — sending the customer's conversation to Slack and showing an escalation confirmation. CUJ 2 describes the low-confidence case as a simple refusal with an offer to reach a human, not as an automatic escalation. The existing `refuse` terminal node exists precisely for this case. The design never explains why an LLM-generated refusal phrase should trigger escalation rather than the `refuse` path, nor does it explain the distinction between the two failure modes from the user's perspective. As written, any question the LLM cannot answer will escalate automatically, which contradicts CUJ 2.

---

**Finding 4 — Major**
Affected scope: `refuse` node description (item 28), `web.py` description (item 37)

Transcript management is split across two parts of the system without a clear ownership rule. The `refuse` node description says it "Writes the refusal message to `state['transcript']`." The `web.py` description says it "Appends each turn to the transcript in `AgentState` via the checkpointer." It is not stated whether `web.py` appends every turn (including refused ones, before the graph runs), and whether `refuse` additionally appends its message on top of whatever `web.py` already appended. If both write without coordination, the transcript may contain duplicate entries or partial turns. No other node mentions writing to `transcript`, so the responsibility is inconsistent.

---

**Finding 5 — Nit**
Affected scope: Non-Functional Requirements, "Cold Start Behaviour"; Hosting table

The cold-start section warns of "up to 20–30 seconds for Supabase to resume from pause." The hosting table states that Supabase free tier pauses after approximately seven days of inactivity, and the keep-alive job fires every 72 hours. If the keep-alive job is running, Supabase should never reach its pause condition, so the 20–30 second resume latency should not occur in practice. The cold-start warning appears to assume the keep-alive is not running. The document should either (a) clarify that the warning applies only if the keep-alive is not configured, or (b) replace "resume from pause" with "connection initialisation" if the latency is from connection setup rather than database resume.

---

**Finding 6 — Nit**
Affected scope: Evaluation Architecture section (Technical Plan), item 42 `eval_dataset.json` (Detailed Plan)

The eval dataset distribution described in item 42 sums to 30 items: 15 answerable + 5 refusal + 3 escalation + 5 adversarial + 2 cross-vertical boundary = 30. The "cross-vertical boundary tests" category appears in the distribution but is not listed as a scored sub-metric in either the Goals section or the Evaluation Architecture section. The five published sub-scores are ragas faithfulness, answer relevancy, refusal accuracy, escalation accuracy, and citation precision. It is not clear how cross-vertical boundary tests are scored or whether they contribute to any of the five sub-scores.

---

**Finding 7 — Nit**
Affected scope: Item 46 `README.md` (Detailed Plan)

The description says the README uses a "two-zone layout as specified in the Technical Plan." No such layout specification exists in the Technical Plan section of this document. The Technical Plan covers architecture, nodes, state schema, ingestion, and hosting, but does not describe the README structure. The referenced specification appears to live in `concepts_brief.md`, which is cited in the Open Questions section as the full decision log. A reader implementing item 46 from this document alone will not find the specification it refers to.

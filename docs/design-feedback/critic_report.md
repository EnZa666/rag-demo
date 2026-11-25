# Goldfish Review Report

**Target:** `D:\GitHub\rag-demo\docs\designs\rag-demo.md` (lines 1–437)

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-design` | completed |
| `egm-structural` | completed |
| `egm-style` | completed |

---

## Design Findings

### Auto-Escalation on Low Confidence Contradicts User-Initiated Escalation CUJs — Severity: Blocker
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 134–143 (Mermaid diagram), Lines 75–79 (CUJ 3), Line 150 (`check_confidence` node table row)
* **Discrepancy Description:** The Mermaid graph routes `check_confidence → uncertain` directly to the `escalate` terminal node. This means every time the generated answer has low confidence, the system fires a Slack message automatically without user consent. CUJ 3 describes escalation as an explicitly user-initiated action: the customer "has either clicked the escalation offer or typed a request to speak with a human." These two behaviors are irreconcilable. The auto-escalation path produces unsolicited Slack messages in the demo workspace whenever the LLM produces a low-confidence answer, which will fire during buyer testing and confuse any buyer watching the workspace channel in real time.
* **Rationale & Recommendation:** The `check_confidence → uncertain` branch should route to a new `offer_escalation` state that presents the user with a confirmation ("I am not confident in this answer — would you like to speak with a person?"). Escalation fires only if the user accepts. Alternatively, `uncertain` can route to the same `refuse` terminal with a message that includes an escalation offer, keeping the existing topology but separating "low confidence" from "auto-escalate."

### Polymorphic Document Ingestion Is Undeclared Scope — Severity: Blocker
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 269–318 (Polymorphic Document Ingestion section), Line 57
* **Discrepancy Description:** The design introduces a full multi-format ingestion pipeline (Markdown, PDF via PyMuPDF with font-size heading detection, DOCX via python-docx, XLSX/CSV via pandas), four new dependencies, a `ParserFactory` class, and a `ParsedDocument` dataclass. None of this appears in the concepts brief. The concepts brief consistently describes 15 synthetic Markdown documents per corpus and uses Markdown in every code sample, schema definition, and directory layout. Line 57 states "All design decisions were resolved during the brainstorm phase" — that claim is false for this feature.
* **Rationale & Recommendation:** Remove the polymorphic parser and the `/admin/upload` endpoint from this design. The demo uses only synthetic Markdown documents; multi-format ingestion is a valid future addition to document in the README. If this is a deliberate requirement addition, it must be re-evaluated against the concepts brief before proceeding.

### No Dedicated Risks and Mitigations Section — Severity: Major
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 422–435 (Non-Functional Requirements section), entire document
* **Discrepancy Description:** The feature-spec standard requires an explicit "Risks and Mitigations" section. The design has no such section. Some risks appear embedded in the NFR section, but that section addresses only security, rate limiting, cold start, and tracing volume. Missing from any risks-scoped section: LangGraph state schema migration risk; ragas LLM-as-judge quota risk during eval runs; eval harness triggering real Slack escalations; and embedding dimension lock-in risk — all flagged as blockers or majors in the concepts brief.
* **Rationale & Recommendation:** Add a `## Risks & Mitigations` section. Migrate the risk table from the concepts brief and annotate each row with the mitigation as implemented in this design. At minimum, treat: (1) LangGraph state schema migration invalidating LangSmith traces; (2) eval harness triggering real Slack escalations when run against the deployed agent; (3) embedding dimension lock-in requiring full re-ingest on model swap; (4) `.gitignore` missing `.env` before first commit.

### `fallback_triggered` Trace Field Implies Rejected Fallback Logic — Severity: Major
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 326–333 (LLM Gateway and Tracing section), specifically line 329
* **Discrepancy Description:** The gateway trace metadata includes `fallback_triggered: bool, true if the primary provider errored and a fallback was used`. The concepts brief (Theme 3) explicitly rejected a multi-LLM gateway with fallback, scoping to a single provider per environment. If fallback logic is not implemented, the field is always `false` and misleads reviewers. If it is implemented, it contradicts the resolved decision.
* **Rationale & Recommendation:** Remove `fallback_triggered` from the gateway trace metadata. The resolved strategy is a single provider per environment. There is no fallback to trigger, and a provider error should surface as an unhandled exception.

### Eval Harness Can Trigger Real Slack Escalations — Severity: Major
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 346–370 (Evaluation Architecture section), Lines 352–353
* **Discrepancy Description:** The eval harness sends questions to the live agent API. The eval dataset includes ~3 escalation trigger questions with `should_escalate: true`. When run against the deployed Cloud Run instance with `escalation.backend: slack`, each escalation trigger fires a real Slack webhook. The document says nothing about escalation behavior during eval runs.
* **Rationale & Recommendation:** Add a `--dry-run` or `--stub-escalation` flag to `eval.py` that overrides `escalation.backend` to `stub` for the duration of the eval run. Document this flag explicitly in the eval section. The canonical published eval run should use the stub escalation handler.

### `check_confidence` Has No Specified Algorithm — Severity: Major
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 145–153 (node table), Line 169 (`confidence: float` in AgentState)
* **Discrepancy Description:** The `check_confidence` node writes `confidence: float` (0.0–1.0) and routes to either `escalate` or `return`. The design does not specify how the confidence score is computed. The possible approaches (average chunk similarity, LLM self-rating via a secondary prompt, heuristic based on answer length) have meaningfully different costs, latency profiles, and reliability characteristics.
* **Rationale & Recommendation:** Specify the confidence algorithm. The lowest-cost and most interpretable option is to derive confidence from similarity scores already in `retrieved_chunks`: `confidence = max(chunk.similarity_score for chunk in retrieved_chunks)`. The threshold is then a single value in `config.yaml`. This avoids a secondary LLM call and is visible in LangSmith traces.

### NFR Cold Start Description Overstates Latency When Keep-Alive Is Active — Severity: Nit
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 430–431 (Cold Start Behaviour NFR)
* **Discrepancy Description:** The NFR implies both latency components (10–20s container + 20–30s Supabase resume) can compound to 30–50 seconds simultaneously. However, the Cloud Scheduler keep-alive (pinging `/health` every 72 hours) prevents Supabase from ever pausing during normal demo operation, since Supabase pauses only after ~7 days of inactivity.
* **Rationale & Recommendation:** Revise to: "First-request latency after a short idle period (less than 7 days) is 10–20 seconds for the container cold start. If the demo has been idle for more than 7 days (keep-alive job failure or extended pause), Supabase may require an additional 20–30 seconds to resume. The Cloud Scheduler keep-alive prevents this under normal operation."

### Adversarial Eval Questions Not Structurally Distinct in JSON Schema — Severity: Nit
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 350–367 (Evaluation Architecture, eval dataset schema)
* **Discrepancy Description:** The eval distribution identifies ~5–7 "adversarial queries" as a separate category, but the JSON schema has no field marking a question as adversarial. An adversarial query is structurally identical to a standard answerable question. Without a marker, the eval script cannot produce a distinct adversarial sub-score.
* **Rationale & Recommendation:** Add an `"adversarial": bool` field (default `false`) to the eval dataset schema. This enables the eval script to report adversarial accuracy as a separate sub-score — a credibility signal for a technical buyer.

---

## Structural Findings

### Missing Dedicated Risks & Mitigations Section — Severity: Major
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Lines 422–436 (`## Non-Functional Requirements`)
* **Discrepancy Description:** The feature-spec standard requires the specification to identify potential failure modes, security implications, scalability limits, and mitigations. The document has no "Risks & Mitigations" section. The closest candidate is the NFR section, but it is named and scoped as NFRs, not as a risk register. Several risk categories from `concepts_brief.md` (lines 362–380) — embedding dimension lock-in, eval methodology risk, multi-corpus cross-contamination, Loom recording quality risk — are absent from any risks-scoped section.
* **Rationale & Recommendation:** Add a `## Risks & Mitigations` section after `## Alternatives Considered`. Migrate the four NFR items into it and add the missing risk categories. The NFR section can be retained for prescriptive implementation constraints.

### Tiered Alternatives Table Does Not Carry Per-Row Rejection Rationale — Severity: Nit
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Lines 380–395 (`### Tiered Component Options` table)
* **Discrepancy Description:** The standard requires that "other viable designs were considered and rejected for specific, documented reasons." The global rationale (minimize running costs) is stated in the section opener, but individual rows (Pinecone, Qdrant, Redis, Cohere Rerank) carry no per-entry rejection rationale. The `### Fixed Decisions` subsection satisfies the Alternatives Rule well; the tiered table does not reach that standard.
* **Rationale & Recommendation:** Add a "Why not for this demo" column, or a brief inline note per row for any alternative whose exclusion has a technical (not just cost) rationale. For rows where cost is genuinely the only reason, one sentence in the section opener explicitly covering the cost-only cases is sufficient.

### Implicit H4 Subheadings in "Fixed Decisions (Not Tiered)" — Severity: Nit
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Lines 404, 408, 412, 416 (bold-text subheadings within `### Fixed Decisions (Not Tiered)`)
* **Discrepancy Description:** Four logical subsections use bold inline text (`**...**`) as de-facto headings rather than `####` heading markers. This breaks the strict H1 → H2 → H3 heading hierarchy established throughout the document and prevents these entries from rendering as navigable anchors in GitHub or document viewers.
* **Rationale & Recommendation:** Replace the bold-text pseudo-headings with `####` Markdown headings.

### Inconsistent Horizontal Rule Syntax — Severity: Nit
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Lines 7, 372, 420 (80-character dash strings) vs. lines 19, 29, 41, 53, 59, 379, 399 (`---` three-dash rules)
* **Discrepancy Description:** The document uses two visually distinct horizontal rule syntaxes. Standard Markdown renders both as `<hr>` elements; in practice they are indistinguishable in a rendered view, but the source is inconsistent.
* **Rationale & Recommendation:** Standardize on `---` throughout.

### Cross-Reference to concepts_brief.md Uses a Bare Filename — Severity: Nit
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Line 57
* **Discrepancy Description:** Line 57 reads "See `concepts_brief.md` for the full decision log." The design document is located at `docs/designs/rag-demo.md`. The concepts brief is at the repository root. A bare filename with no path context is ambiguous for tools that resolve relative links from the file's own location.
* **Rationale & Recommendation:** Use a repo-root-relative path: `../../concepts_brief.md`, or document the location explicitly (e.g., "See `concepts_brief.md` at the repository root").

---

## Style Findings

### "No layer holds persistent in-memory state" — False Absolute — Severity: Major
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 99 (System Overview)
* **Discrepancy Description:** "No layer holds persistent in-memory state — session memory lives in the PostgreSQL checkpointer in Supabase." The FastAPI process on Cloud Run holds in-memory state between requests within a container instance: the loaded `AppConfig` dataclass, factory-constructed objects (the LLM client, embedder, vector store connection), the compiled LangGraph graph object, and connection pool handles. The sentence is true only for conversation session state, but as written it is a false absolute.
* **Rationale & Recommendation:** Replace with: "No conversation session state is held in the application process — session memory persists in the PostgreSQL checkpointer in Supabase."

### "removes this problem" — Overclaim Covering Three Distinct Problems — Severity: Major
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 25 (The Problem section)
* **Discrepancy Description:** "A support agent that retrieves answers directly from the company's own documents removes this problem." The antecedent "this problem" refers to three distinct problems: staff time on repetitive questions, no after-hours response, and hallucination. An RAG agent addresses (1) and (3) substantively. It does not eliminate (2) in the absolute sense. "Removes" is an uncalibrated absolute.
* **Rationale & Recommendation:** Replace "removes this problem" with "addresses each of these problems," or restructure to map agent behavior to each named problem explicitly.

### "stable public URL" — Misrepresents Cold-Start Availability — Severity: Major
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 38 (Goals section)
* **Discrepancy Description:** "Deploy to GCP Cloud Run (free tier) with a stable public URL..." The URL is persistent, but "stable" conventionally implies reliability or uptime. The document itself (line 431) documents first-request latency of 10–20 seconds plus up to 20–30 seconds for Supabase resume — behaviors most readers associate with instability. Using "stable" here directly contradicts the documented cold-start characteristics.
* **Rationale & Recommendation:** Replace "stable public URL" with "persistent public URL."

### "without measurable quality improvement" — Uncalibrated Performance Claim — Severity: Major
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 418 (Fixed Decisions — LlamaIndex section)
* **Discrepancy Description:** "For 15 documents per vertical, its abstractions add complexity without measurable quality improvement." "Measurable" implies a measurement was performed and found no difference. No such measurement is described anywhere in the document or the concepts brief. This is a design judgment stated as an empirical result.
* **Rationale & Recommendation:** Replace "without measurable quality improvement" with "without expected quality improvement at this corpus size."

### "complementary, not competing" — Marketing Filler — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 396 (Alternatives Considered — n8n note)
* **Discrepancy Description:** "The Python/LangGraph version and the n8n version serve different buyer segments and are complementary, not competing." The phrase "complementary, not competing" is marketing language that adds no technical content.
* **Rationale & Recommendation:** Delete "and are complementary, not competing." If the distinction needs emphasis, state it structurally.

### "not permanent exclusions" — Double Negative — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 376 (Alternatives Considered section opener)
* **Discrepancy Description:** "Most component choices in this design are not permanent exclusions." A double negative that obscures a simple positive claim.
* **Rationale & Recommendation:** Replace with "Most component choices can be upgraded or swapped as project requirements change."

### "Behaviour" — British Spelling Inconsistency — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Lines 341, 430
* **Discrepancy Description:** Two instances of "Behaviour" use British spelling. All other vocabulary in the document is American English. This creates an inconsistency.
* **Rationale & Recommendation:** Change both instances of "Behaviour" to "Behavior."

### "concrete" — Vague Qualifier — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 27 (The Problem section)
* **Discrepancy Description:** "This demo makes that pattern concrete and measurable." "Concrete" is a vague intensifier that adds no information.
* **Rationale & Recommendation:** Remove "concrete and" or replace the sentence with what "concrete" actually means in context.

### Sentence Fragment — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 318 (Polymorphic Document Ingestion section)
* **Discrepancy Description:** "New dependencies added by polymorphic ingestion: `pymupdf`, `python-docx`, `pandas`, `openpyxl`." This is a noun phrase, not a sentence.
* **Rationale & Recommendation:** Rewrite as: "Polymorphic ingestion adds four dependencies: `pymupdf`, `python-docx`, `pandas`, and `openpyxl`."

### Passive Voice: "is handled by" — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 132 (LangGraph Node Topology)
* **Discrepancy Description:** "Routing between nodes is handled by conditional edge functions, not by branching inside a node."
* **Rationale & Recommendation:** Use active voice: "Conditional edge functions handle routing between nodes; nodes do not branch internally."

### Informal Register: "Buyers cannot call it" — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 266 (Document Upload section)
* **Discrepancy Description:** "Buyers cannot call it." "Call" is informal for an API context; the surrounding prose is technical.
* **Rationale & Recommendation:** Replace with "The endpoint is not accessible to demo visitors" or "Buyers cannot reach it without the admin key."

### "thin stub" — Filler Qualifier — Severity: Nit
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 189 (Channel Adapter Interface section)
* **Discrepancy Description:** "`channels/email.py` (a thin stub used in the Loom simulation, not deployed)." "Thin" is a qualitative filler; all stubs are by nature minimal.
* **Rationale & Recommendation:** Remove "thin": "`channels/email.py` (a stub used in the Loom simulation, not deployed)."

---

## Combined Priority Issues

Deduplicated and ranked by severity. The "Missing Risks & Mitigations Section" finding was raised by both `egm-design` and `egm-structural`; it is merged into a single entry below.

---

### 🔴 Blockers

#### B1: Auto-Escalation on Low Confidence Contradicts User-Initiated Escalation CUJs
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 75–79, 134–143, 150
* **Discrepancy Description:** The graph routes `check_confidence → uncertain → escalate` automatically without user consent. CUJ 3 defines escalation as a user-initiated action. This will fire unsolicited Slack notifications in the demo workspace during buyer testing.
* **Rationale & Recommendation:** Route `uncertain` to an `offer_escalation` state requiring user confirmation before firing the Slack webhook.

#### B2: Polymorphic Document Ingestion Is Undeclared Scope
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 269–318, 57
* **Discrepancy Description:** A full multi-format ingestion pipeline (PDF, DOCX, XLSX/CSV), four new dependencies, and a `/admin/upload` endpoint appear with no basis in the concepts brief, which specifies 15 synthetic Markdown documents per corpus. Line 57's claim that "all design decisions were resolved during the brainstorm phase" is false for this feature.
* **Rationale & Recommendation:** Remove polymorphic ingestion and the admin upload endpoint from this design. Document as a future extension in the README.

---

### 🟡 Majors

#### M1: No Dedicated Risks & Mitigations Section
* **Reviewer Lens:** `egm-design`, `egm-structural`
* **Affected Scope:** Lines 422–436, entire document
* **Discrepancy Description:** The feature-spec standard requires an explicit risk register. The NFR section covers four operational topics but is not structured as a risk register. Missing risk categories: LangGraph state schema migration, eval harness triggering live Slack escalations, embedding dimension lock-in, multi-corpus cross-contamination, eval methodology inflation from self-referential questions.
* **Rationale & Recommendation:** Add `## Risks & Mitigations` after `## Alternatives Considered`. Migrate the concepts brief risk table into it with per-row mitigations as implemented in this design.

#### M2: `fallback_triggered` Trace Field Implies Rejected Fallback Logic
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Line 329
* **Discrepancy Description:** The gateway trace spec includes `fallback_triggered: bool` despite the concepts brief (Theme 3) explicitly rejecting multi-LLM fallback in favor of a single provider per environment. The field is either always `false` (misleading) or signals an undocumented implementation contradiction.
* **Rationale & Recommendation:** Remove `fallback_triggered` from the gateway trace metadata.

#### M3: Eval Harness Can Trigger Real Slack Escalations During Runs
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 346–370
* **Discrepancy Description:** The eval dataset includes ~3 `should_escalate: true` questions. Running `python scripts/eval.py` against the live Cloud Run URL will fire real Slack webhooks. The document gives no guidance on preventing this.
* **Rationale & Recommendation:** Add a `--stub-escalation` flag to `eval.py` that overrides `escalation.backend` to `stub` for the eval run. Document this in the eval section.

#### M4: `check_confidence` Algorithm Is Unspecified
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 145–153, 169
* **Discrepancy Description:** The node writes `confidence: float` and routes on a threshold, but no algorithm is specified. Developer will make an ad-hoc choice during implementation, potentially misaligned with the threshold in `config.yaml`.
* **Rationale & Recommendation:** Specify the algorithm. Recommended: `confidence = max(chunk.similarity_score for chunk in retrieved_chunks)`. Single threshold value in `config.yaml`, no secondary LLM call required.

#### M5: "No layer holds persistent in-memory state" — False Absolute
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 99
* **Discrepancy Description:** The statement is true only for conversation session state. The FastAPI process holds loaded config, factory-constructed clients, the compiled LangGraph graph object, and connection pool handles between requests. As written, the statement would mislead a developer auditing the system.
* **Rationale & Recommendation:** Replace with "No conversation session state is held in the application process — session memory persists in the PostgreSQL checkpointer in Supabase."

#### M6: "removes this problem" — Overclaim
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 25
* **Discrepancy Description:** "Removes" is applied as a single verb to three distinct problems, two of which are addressed substantively and one of which (after-hours response) is only partially addressed by the system.
* **Rationale & Recommendation:** Replace with "addresses each of these problems" or map each problem to its corresponding agent behavior.

#### M7: "stable public URL" — Misrepresents Availability
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 38
* **Discrepancy Description:** "Stable" conventionally implies reliability; the document documents 10–50 second cold-start latency (line 431), which most readers associate with instability. The goal line contradicts the documented NFR behavior.
* **Rationale & Recommendation:** Replace "stable" with "persistent."

#### M8: "without measurable quality improvement" — Uncalibrated Empirical Claim
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 418
* **Discrepancy Description:** "Measurable" implies a measurement was conducted and found no difference. No such measurement is described in the document or concepts brief. This is a design judgment stated as a measured fact.
* **Rationale & Recommendation:** Replace with "without expected quality improvement at this corpus size."

---

### 🟢 Nits

#### N1: NFR Cold Start Description Overstates Latency Under Normal Operation
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 430–431
* **Recommendation:** Revise to clarify that the 20–30 second Supabase resume time applies only when the keep-alive has failed or the demo has been idle more than 7 days.

#### N2: Adversarial Eval Questions Not Structurally Distinct
* **Reviewer Lens:** `egm-design`
* **Affected Scope:** Lines 350–367
* **Recommendation:** Add `"adversarial": bool` (default `false`) to the eval JSON schema.

#### N3: Tiered Alternatives Table Missing Per-Row Rejection Rationale
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Lines 380–395
* **Recommendation:** Add a "Why not for this demo" column or inline notes for alternatives with technical (not just cost) exclusion reasons.

#### N4: Implicit H4 Subheadings in Fixed Decisions
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Lines 404, 408, 412, 416
* **Recommendation:** Replace bold-text pseudo-headings with `####` Markdown headings.

#### N5: Inconsistent Horizontal Rule Syntax
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Lines 7, 372, 420 vs. 19, 29, 41, 53, 59, 379, 399
* **Recommendation:** Standardize on `---` throughout.

#### N6: Cross-Reference to concepts_brief.md Uses Bare Filename
* **Reviewer Lens:** `egm-structural`
* **Affected Scope:** Line 57
* **Recommendation:** Use `../../concepts_brief.md` or note "at the repository root."

#### N7: "complementary, not competing" — Marketing Filler
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 396
* **Recommendation:** Delete the phrase; the preceding sentence already conveys the meaningful distinction.

#### N8: "not permanent exclusions" — Double Negative
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 376
* **Recommendation:** Replace with "Most component choices can be upgraded or swapped as project requirements change."

#### N9: "Behaviour" — British Spelling in an Otherwise American-English Document
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Lines 341, 430
* **Recommendation:** Change both instances to "Behavior."

#### N10: "concrete" — Vague Intensifier
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 27
* **Recommendation:** Remove "concrete and" or restate what the demo makes concrete.

#### N11: Sentence Fragment in Polymorphic Ingestion Section
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 318
* **Recommendation:** Rewrite as a complete sentence: "Polymorphic ingestion adds four dependencies: `pymupdf`, `python-docx`, `pandas`, and `openpyxl`."

#### N12: Passive Voice — "is handled by"
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 132
* **Recommendation:** "Conditional edge functions handle routing between nodes; nodes do not branch internally."

#### N13: Informal Register — "Buyers cannot call it"
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 266
* **Recommendation:** Replace with "The endpoint is not accessible to demo visitors" or "Buyers cannot reach it without the admin key."

#### N14: "thin stub" — Filler Qualifier
* **Reviewer Lens:** `egm-style`
* **Affected Scope:** Line 189
* **Recommendation:** Remove "thin": a stub is by definition minimal.

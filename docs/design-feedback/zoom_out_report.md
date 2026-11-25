# Goldfish Review Report

**Target:** `D:\GitHub\rag-demo\docs\designs\rag-demo.md` (Lines 1–722)

## Reviewer Status

| Reviewer | Status |
| --- | --- |
| `egm-zoom-out` | completed |
| `egm-inventive-catalyst` | completed |

---

## Zoom-Out Findings

### Polymorphic Document Ingestion Is Pure YAGNI — Severity: Blocker

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** Lines 269–318 ("Polymorphic Document Ingestion"), Group 3 items 8–15 (lines 480–524), lines 318, 460, 656
* **Discrepancy Description:** The design defines five parser classes (MarkdownParser, PDFParser, DocxParser, SpreadsheetParser, TextParser), a ParserFactory, and four heavy runtime dependencies (pymupdf, python-docx, pandas, openpyxl) plus a system-level Docker package (libmupdf-dev). Every corpus document specified in this same design is a Markdown file with YAML frontmatter — all 45 of them across all three verticals (lines 221–233). No PDF, DOCX, XLSX, or CSV appears anywhere in the corpus specification. The only plausible consumer is the /admin/upload endpoint, which is itself a YAGNI addition. The polymorphic ingestion stack would never be exercised by any Goal, CUJ, or document listed in this design. Consequences compound: heavy dependencies increase cold-start time (a risk the concept brief explicitly mitigated with a 72-hour keep-alive strategy); libmupdf-dev must be present in the Dockerfile base image; and five new source files are added for no return.
* **Rationale & Recommendation:** The corpus is 45 Markdown files. The ingestion pipeline needs exactly one parser: MarkdownParser. Remove items 8–15 (except MarkdownParser and a minimal parser_factory) from the implementation plan. Remove pymupdf, python-docx, pandas, and openpyxl from pyproject.toml and the Dockerfile. Note in a README section that additional format parsers can be added when a client's corpus requires them.

---

### /admin/upload Endpoint Is Absent from Goals/CUJs and Architecturally Unsound on Cloud Run — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** Lines 257–266 ("Document Upload (Local Admin Only)"), item 36 (line 612)
* **Discrepancy Description:** The design introduces a POST /admin/upload endpoint that accepts file uploads, saves them to data/corpus/{corpus_id}/{filename}, runs the full ingestion pipeline inline, and returns a chunk count. This feature does not appear in Goals (lines 33–40), Non-Goals (lines 42–53), or any of the five CUJs. Two structural problems accompany the YAGNI concern: (1) Cloud Run containers run on an ephemeral filesystem, so any file written to data/corpus/ during a request is lost when the container restarts or scales; (2) running the full ingestion pipeline synchronously blocks the event loop for a potentially long time. The design acknowledges the endpoint is "not publicly advertised" and "omitted from the public README's usage section," signalling that the author recognises it has limited value.
* **Rationale & Recommendation:** Remove the /admin/upload endpoint entirely. The corpus is fixed synthetic files committed to the repository and ingested once via scripts/ingest.py. The Loom demonstration of "adding a document and then asking a question from it" can be shown by running scripts/ingest.py locally, which is simpler and more honest about the production path.

---

### check_confidence Specified as String-Pattern Matching — Altitude Drop with Fragile Architecture — Severity: Major

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** Lines 564–565 (item 27), lines 118–120 (node topology table, check_confidence row)
* **Discrepancy Description:** Item 27 specifies that check_confidence "Checks state['answer'] for refusal indicators (phrases like 'I don't have', 'not in the documents')." This is an implementation-level detail that does not belong in a high-level design document, and the specified approach is fragile. If the LLM uses different phrasing (which language models do), detection fails silently and a refusal answer is classified as "confident" and returned to the user as if it were a grounded response. The concept brief Theme 6 defines check_confidence as checking confidence — not answer text. The correct architectural signal is already in state: citations (empty list signals no grounded answer) and similarity scores in retrieved_chunks.
* **Rationale & Recommendation:** Respecify check_confidence at the correct altitude: "Returns 'confident' if citations is non-empty and at least one retrieved chunk has a similarity_score above config.retrieval.confidence_threshold; returns 'uncertain' otherwise." Remove the string-matching specification entirely. The architectural principle — route on structured state signals, not on LLM text — is the design decision that belongs here.

---

### channels/email.py Stub File Contradicts Concept Brief Resolution — Severity: Nit

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** Lines 189–190, item 38 (lines 619–621)
* **Discrepancy Description:** The concept brief Theme 10 explicitly resolved the email channel: "replace with a one-paragraph README section titled 'Extending to Additional Channels' describing the adapter interface." The design creates channels/email.py as a "thin stub for Loom simulation, not deployed." Creating a source file (even a thin one) adds a test surface, an import, and a maintenance obligation. The concept brief's resolution was precise: a README paragraph, not a code file.
* **Rationale & Recommendation:** Remove item 38 (channels/email.py) from the implementation plan. Add the promised README paragraph describing the ChannelAdapter protocol and the production path. If the Loom simulation requires injecting a message via the email path, calling the FastAPI /ws/{session_id} endpoint directly with channel_id="email" in the JSON payload achieves the same effect.

---

### fallback_triggered Metadata Field Traces a Code Path That Was Explicitly Cut — Severity: Nit

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** Lines 329, 604 (cost_tracker.py specification, gateway/router.py)
* **Discrepancy Description:** The concept brief Theme 3 explicitly dropped the multi-LLM fallback mechanism. The cost_tracker.py specification includes fallback_triggered as a LangSmith span field. No fallback mechanism is defined anywhere in the design — there is no secondary provider, no retry logic, no circuit breaker. Every trace will record fallback_triggered: false, a meaningless field that implies a capability that does not exist.
* **Rationale & Recommendation:** Remove fallback_triggered from the cost_tracker span metadata. The remaining fields (model_used, input_tokens, output_tokens, estimated_cost_usd, latency_ms) are all grounded in the actual implementation.

---

### Static Pricing Table in cost_tracker.py Is a Stale-Prone Implementation Detail — Severity: Nit

* **Reviewer Lens:** `egm-zoom-out`
* **Affected Scope:** Line 604 (cost_tracker.py specification)
* **Discrepancy Description:** The design specifies that estimated_cost_usd is "computed from a static pricing table keyed by model name." A design document should specify what is logged and why, not prescribe the internal mechanism. Static pricing tables require manual updates whenever a provider changes pricing, and the design gives no indication of when or how the table would be maintained. For the demo, Gemini Flash and Ollama are both free-tier — cost is zero regardless of the lookup table.
* **Rationale & Recommendation:** Respecify as: "estimated_cost_usd — approximate cost per call. Zero for free-tier models (Ollama, Gemini Flash on AI Studio). For paid models, computed from token counts and a configurable per-token rate in config.yaml." Moving the rate to config.yaml makes it maintainable without code changes.

---

## Inventive Catalyst Findings

### Low-Confidence Generation Auto-Fires Slack Webhook Without User Consent — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** LangGraph Node Topology (lines 134–153), items 27 and 29 (lines 564–565, 571–573), CUJs 2 and 3 (lines 69–79)
* **Discrepancy Description:** The design routes check_confidence → escalate when the node deems an answer "uncertain," automatically firing the Slack Incoming Webhook. This conflates two distinct user intents — low retrieval confidence and explicit user request for human help — and treats the conflation as unavoidable. A user who asks a borderline question is immediately escalated to Slack without consent or warning. The eval harness will trigger the same path for every adversarial or borderline question, generating spurious escalations in the demo Slack workspace during every evaluation run.
* **Rationale & Recommendation:** Invert the confidence failure signal from a push-to-human action into a pull-from-user offer. When check_confidence returns uncertain, route to refuse instead of escalate. The refusal message already contains "Would you like me to connect you with a support agent?" (line 568), surfacing escalation as an explicit user choice. The escalation node is then triggered only via CUJ 3. This eliminates surprise Slack messages, makes eval results interpretable, and reduces LangSmith trace noise.

---

### Cross-Corpus Transcript Contamination When User Switches Vertical Mid-Session — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** Technical Plan — Session Persistence (lines 322–323), item 40 widget.js (lines 632–633), AgentState transcript field (line 171)
* **Discrepancy Description:** The design stores the full conversation transcript as a string in AgentState (keyed on session_id via the PostgreSQL checkpointer) and explicitly preserves it when the user switches corpus via the vertical switcher: "does not reset the session (the conversation continues with the new corpus)." This means the generate node receives a transcript containing questions and answers about billing (Customer Support) when the user has switched to HR Portal. The LLM system prompt builds context from that cross-corpus transcript, which will produce confused answers and may surface documents from the wrong vertical as apparent sources.
* **Rationale & Recommendation:** Segment the session into per-corpus conversation threads keyed by (session_id, corpus_id) rather than session_id alone. When the user switches corpus, the front-end sends a new composite key to the WebSocket handler. The checkpointer stores and resumes each vertical conversation independently. If single-thread simplicity is required, the alternative is to clear transcript in state when corpus_id changes.

---

### Health Endpoint Performs No Database Query; Keep-Alive Will Not Prevent Supabase Pause — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** Technical Plan — Hosting and Infrastructure table (lines 337–344), Non-Functional Requirements — Cold Start Behaviour (lines 429–432), item 45 cloud-scheduler-keepalive.yaml (lines 659–661)
* **Discrepancy Description:** The design claims the Cloud Scheduler keep-alive prevents Supabase from pausing: "HTTP GET to /health every 72 hours... keeps the Supabase connection warm." But the /health endpoint returns {"status": "ok"} with no database interaction. A pure-HTTP health check does not create a Supabase connection, does not execute any SQL, and therefore does not reset Supabase's inactivity timer. Supabase's pause trigger is based on database activity (queries), not HTTP activity to the application layer. The stated mitigation will not work as described.
* **Rationale & Recommendation:** Modify the /health handler to execute a lightweight database probe (SELECT 1 via the Supabase client) in addition to returning the status response. This single query resets Supabase's inactivity clock on every keep-alive fire. Alternatively, name the endpoint /health/deep and keep a separate /health for Cloud Run's own liveness probe, routing the scheduler job to /health/deep.

---

### Ingestion-Only Libraries Bundled in Serve Container, Compounding Cold Start — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** System Overview (line 99), Group 3 items 8–18 (lines 483–526), pyproject.toml (line 460), deploy/Dockerfile (lines 655–657), Cold Start Behaviour (lines 429–432)
* **Discrepancy Description:** The design bundles the full polymorphic ingestion library stack — pymupdf, python-docx, pandas, openpyxl — into the serve-time container. The ingestion pipeline (scripts/ingest.py) is a one-shot CLI script, not an on-request path. Pandas alone pulls NumPy and several C extensions, adding 150–400 MB to the container image and 1–3 seconds of import time. The design simultaneously tries to minimise cold start latency (concepts_brief Theme 2) and pack the container with libraries that only the ingestion script needs. This directly undermines the cold start mitigation strategy. (Corroborates the Zoom-Out BLOCKER on polymorphic ingestion YAGNI.)
* **Rationale & Recommendation:** Split dependencies into two sets. The serve container installs only runtime dependencies (fastapi, uvicorn, langgraph, langchain, langchain-google-genai, supabase, psycopg2-binary, langsmith, pyyaml). The ingestion toolchain (pymupdf, python-docx, pandas, openpyxl, ragas) belongs in a separate optional dependency group (pyproject.toml [ingestion] and [eval] extras) installed only in the ingestion/eval environment.

---

### Triple-Redundant Refusal Detection Creates Routing Ambiguity — Severity: Major

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** Items 25–27 (lines 555–565), grade_relevance.py, generate.py, check_confidence.py
* **Discrepancy Description:** The design uses three overlapping, independent mechanisms to detect when the agent should not return an answer: (1) grade_relevance checks similarity scores before generation; (2) the generate system prompt instructs the LLM to refuse if passages do not support an answer; (3) check_confidence parses the LLM's text output for refusal phrases after generation. The triple overlap creates routing ambiguity: if grade_relevance passes but the LLM still generates a refusal phrase, check_confidence routes to escalate rather than refuse. The actual confidence signal — similarity_score — is already present in retrieved_chunks and len(citations) is a structurally cleaner signal than phrase detection. (Corroborates the Zoom-Out MAJOR on check_confidence string-matching.)
* **Rationale & Recommendation:** Assign each detection responsibility to exactly one mechanism. grade_relevance owns the pre-generation gate: if no chunk meets the similarity threshold, route to refuse immediately (never enter generate). generate outputs a structured response ({"answer": str, "citations": list[str]}) where an empty citations list signals no grounded answer. check_confidence reads len(state["citations"]) == 0 as the uncertain signal, without any string parsing.

---

### grade_relevance and check_confidence Labelled as Conditional Edges but Filed as Nodes — Severity: Nit

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** Node topology table (lines 145–152), items 25 and 27 (lines 555–558, 564–565), Mermaid diagram (lines 134–143)
* **Discrepancy Description:** grade_relevance and check_confidence are described as "Conditional edge function (not a node)" in their implementation items but appear in the node topology table with input/output state keys as if they are add_node() calls. The Mermaid diagram correctly uses {} diamond notation for both. Placing them in src/agent/nodes/ and the node table will lead an implementer to call graph.add_node("grade_relevance", grade_relevance) and then also pass the same function to graph.add_conditional_edges(), which is incorrect LangGraph usage.
* **Rationale & Recommendation:** Remove grade_relevance and check_confidence from the node table. Move their files to src/agent/edges/ or document them inline in graph.py as named routing functions. Update the graph.py description (item 30, line 576) to explicitly state the add_conditional_edges call pattern.

---

### libmupdf-dev System Dependency Is Unnecessary — Severity: Nit

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** Item 44 deploy/Dockerfile (line 656)
* **Discrepancy Description:** The Dockerfile instructs installation of the system package libmupdf-dev. Since PyMuPDF version 1.18.0 (released 2020), the package ships with MuPDF statically compiled into the wheel. Installing libmupdf-dev will either install a conflicting version of MuPDF or fail to find the package, depending on the Debian release pinned to the python:3.12-slim image. If the Zoom-Out BLOCKER on polymorphic ingestion is accepted, the entire PyMuPDF dependency disappears from the Dockerfile.
* **Rationale & Recommendation:** Remove libmupdf-dev from the Dockerfile's apt-get install step. PyMuPDF installs as a self-contained wheel via pip install pymupdf.

---

### Same GOOGLE_API_KEY Used for Both Generator and Ragas Judge — Severity: Nit

* **Reviewer Lens:** `egm-inventive-catalyst`
* **Affected Scope:** Item 43 scripts/eval.py (lines 643–649), Evaluation Architecture (lines 348–354)
* **Discrepancy Description:** The eval harness scores answerable questions with ragas faithfulness and answer_relevancy "via LLM-as-judge, using the same GOOGLE_API_KEY." The generator (Gemini Flash via AI Studio) and the ragas evaluator both resolve to Gemini-family models through the same API key. Using a model from the same provider family as both generator and judge introduces a stylistic preference bias: the evaluating model may assign higher faithfulness scores to outputs that share the phrasing style of Gemini generation.
* **Rationale & Recommendation:** Configure ragas to use a different provider as the LLM-as-judge for the published baseline (for example, using ANTHROPIC_API_KEY for ragas judges). Cross-provider evaluation is more credible to a technical reviewer. The eval harness should accept a --judge-provider argument and fall back to the same GOOGLE_API_KEY with a logged warning when no judge key is present.

---

## Combined Priority Issues

The following list deduplicates overlapping findings and ranks them by severity across both reviewers.

### 1. Polymorphic Ingestion Stack Belongs in Ingestion-Only Environment, Not the Serve Container — 🔴 Blocker

* **Reviewers:** `egm-zoom-out` (Blocker), `egm-inventive-catalyst` (M-4)
* **Affected Scope:** Lines 269–318, 480–524, 460, 655–657
* **Summary:** Five parser classes and four heavy libraries (pymupdf, python-docx, pandas, openpyxl) are added to a container that never ingests anything — the entire corpus is 45 pre-committed Markdown files. This competes directly with the cold-start mitigation strategy from concepts_brief Theme 2. The polymorphic ingestion design is unexercised YAGNI and its packaging cost is immediately harmful.
* **Action:** Keep only MarkdownParser. Move all other ingestion dependencies to a pyproject.toml [ingestion] extra. Remove them from the serve Dockerfile.

---

### 2. check_confidence Uses Fragile String Matching Instead of Deterministic State Signals — 🟡 Major

* **Reviewers:** `egm-zoom-out` (Major), `egm-inventive-catalyst` (M-5)
* **Affected Scope:** Lines 555–565 (grade_relevance, generate, check_confidence), lines 118–120
* **Summary:** Both reviewers independently flagged the same design defect: the design specifies three overlapping refusal-detection mechanisms, with the final one — check_confidence — scanning LLM output text for hardcoded English phrases. The confidence signal is already present in retrieved_chunks similarity scores and in whether citations is non-empty. String matching on LLM output is fragile, altitude-dropping, and unnecessary.
* **Action:** Assign each detection responsibility to exactly one mechanism. check_confidence should read len(citations) == 0 as the uncertain signal. Remove all string-match specifications from the design.

---

### 3. Low-Confidence Answers Auto-Escalate to Slack Without User Consent — 🟡 Major

* **Reviewer:** `egm-inventive-catalyst` (M-1)
* **Affected Scope:** Lines 134–153, 564–573, CUJs 2–3 (lines 69–79)
* **Summary:** When check_confidence returns uncertain, the graph routes directly to the Slack Incoming Webhook. This fires without asking the user, generates spurious Slack messages during eval runs, and conflates low retrieval confidence with an explicit user request for human escalation.
* **Action:** Route uncertain → refuse (not → escalate). The refusal node already surfaces the escalation offer as a user choice. Escalation fires only on explicit user consent (CUJ 3).

---

### 4. /admin/upload Endpoint Has No CUJ, Is Architecturally Broken on Cloud Run — 🟡 Major

* **Reviewer:** `egm-zoom-out` (Major); corroborated implicitly by `egm-inventive-catalyst` (M-4)
* **Affected Scope:** Lines 257–266, item 36 (line 612)
* **Summary:** The endpoint saves files to Cloud Run's ephemeral filesystem (data is lost on restart), runs ingestion synchronously on the event loop, and is untracked by any Goal or CUJ. The design itself acknowledges it is "not publicly advertised."
* **Action:** Remove the endpoint. The Loom demo of live document ingestion should be recorded against a local instance running scripts/ingest.py.

---

### 5. Health Endpoint Does Not Probe the Database; Keep-Alive Will Not Prevent Supabase Pause — 🟡 Major

* **Reviewer:** `egm-inventive-catalyst` (M-3)
* **Affected Scope:** Lines 337–344, 429–432, item 45 (lines 659–661)
* **Summary:** The Cloud Scheduler pings /health, which returns {"status": "ok"} with no database interaction. Supabase's pause timer resets on database activity, not HTTP activity. The documented mitigation is ineffective.
* **Action:** Add a SELECT 1 database probe to the /health handler (or /health/deep), so the keep-alive job resets the Supabase inactivity clock.

---

### 6. Cross-Corpus Transcript Contamination When User Switches Vertical — 🟡 Major

* **Reviewer:** `egm-inventive-catalyst` (M-2)
* **Affected Scope:** Lines 322–323, item 40 (lines 632–633), AgentState transcript field (line 171)
* **Summary:** Session transcript is keyed only on session_id. When the user switches corpus via the vertical switcher, the generate node continues to receive questions and answers from the previous vertical, producing contaminated context and potentially surfacing wrong-corpus documents.
* **Action:** Key session state on (session_id, corpus_id), or clear transcript in state when corpus_id changes.

---

### 7. grade_relevance and check_confidence Registered as Nodes; Should Be Conditional Edge Functions — 🟢 Nit

* **Reviewer:** `egm-inventive-catalyst` (N-1)
* **Affected Scope:** Node topology table (lines 145–152), items 25 and 27, Mermaid diagram (lines 134–143)
* **Summary:** Both functions appear in the node table with I/O state keys but their implementation items describe them as "conditional edge function (not a node)." The Mermaid diagram is correct; the table and file placement are not. An implementer following the table will call add_node() for them, which is incorrect in LangGraph.
* **Action:** Remove them from the node table. Move to src/agent/edges/ or document inline in graph.py. Update the graph.py description to show the add_conditional_edges call pattern.

---

### 8. channels/email.py Stub Contradicts Concept Brief Resolution — 🟢 Nit

* **Reviewer:** `egm-zoom-out` (Nit)
* **Affected Scope:** Lines 189–190, item 38 (lines 619–621)
* **Summary:** Concept brief Theme 10 resolved email to a README paragraph, not a code file. A thin stub still creates a test surface, an import, and a maintenance obligation.
* **Action:** Remove item 38. Add the README paragraph describing the ChannelAdapter extension point.

---

### 9. fallback_triggered Span Field References a Mechanism That Was Cut — 🟢 Nit

* **Reviewer:** `egm-zoom-out` (Nit)
* **Affected Scope:** Line 604 (cost_tracker.py specification)
* **Summary:** Concept brief Theme 3 dropped multi-LLM fallback. cost_tracker.py still carries a fallback_triggered field, which will always be false and implies a capability that does not exist.
* **Action:** Remove fallback_triggered from the LangSmith span metadata specification.

---

### 10. libmupdf-dev System Package Is Unnecessary and Likely Conflicts — 🟢 Nit

* **Reviewer:** `egm-inventive-catalyst` (N-2)
* **Affected Scope:** Item 44 deploy/Dockerfile (line 656)
* **Summary:** PyMuPDF ships with MuPDF statically compiled since v1.18.0. The apt-get install of libmupdf-dev either installs a conflicting version or fails. If the Blocker on polymorphic ingestion is accepted, this dependency disappears entirely.
* **Action:** Remove libmupdf-dev from the Dockerfile. If PyMuPDF is retained for another reason, install it via pip only.

---

### 11. Static Pricing Table in cost_tracker.py Is Stale-Prone — 🟢 Nit

* **Reviewer:** `egm-zoom-out` (Nit)
* **Affected Scope:** Line 604 (cost_tracker.py specification)
* **Summary:** Specifying a static pricing table in the design document is an implementation detail that will require code changes on every provider pricing update. The demo models (Ollama, Gemini Flash free tier) have zero cost regardless.
* **Action:** Specify estimated_cost_usd as "computed from a configurable per-token rate in config.yaml; zero for free-tier models."

---

### 12. Same Provider Used for Both Generator and Ragas Judge — 🟢 Nit

* **Reviewer:** `egm-inventive-catalyst` (N-3)
* **Affected Scope:** Item 43 scripts/eval.py (lines 643–649)
* **Summary:** Using Gemini as both the RAG generator and the LLM-as-judge for ragas evaluation introduces stylistic bias. Cross-provider evaluation is more credible to a technical reviewer.
* **Action:** Accept a --judge-provider argument in eval.py; fall back to GOOGLE_API_KEY with a logged warning. Document the judge model in the published score table.

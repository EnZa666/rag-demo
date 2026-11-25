# Intermediate Zoom-Out Report — Stage 8

**Target:** `D:\GitHub\rag-demo\docs\designs\rag-demo.md` (Lines 1–722)
**Stage:** 8 — Intermediate Zoom Out (Uninterrupted Full Flow)
**Prior Stages Referenced:** Stage 5 (zoom_out_report.md), Stage 6 (comprehension_report.md), Stage 7 (critic_report.md)

---

## New Zoom-Out Findings

These findings were not present in `zoom_out_report.md` (Stage 5). They are either net-new simplicity/altitude observations or systemic coherence failures revealed only after all prior lenses had been applied.

---

### CUJ 3 vs. Topology: Escalation Cannot Be User-Initiated as Specified — Severity: Blocker

* **Affected Scope:** CUJ 3 (lines 76–79), Mermaid diagram (lines 134–143), node topology table (lines 145–152)
* **Flag:** Systemic — corroborated by Stage 6 Comprehension (Finding 1, Blocker), Stage 7 Critic (`egm-design` B1), and Stage 5 `egm-inventive-catalyst` (M-1)
* **Simplicity/Altitude Rationale:** CUJ 3 names two escalation triggers: (a) the customer clicked the escalation offer shown in a refusal response, and (b) the customer "typed a request to speak with a person." The LangGraph topology provides only one path to the `escalate` terminal node: `check_confidence → uncertain`. There is no intent classifier, keyword trigger, or pre-graph routing step anywhere in the design that handles trigger (b). A user typing "Can I speak to a human?" will traverse retrieve → grade_relevance → generate → check_confidence, and the graph will route to `return` rather than `escalate`. The CUJ promise and the specified architecture are mutually exclusive: implementing the architecture as drawn cannot satisfy the CUJ as written. This is a scope gap, not a local implementation detail — resolving it requires either adding a new pre-graph intent classification component (scope increase) or narrowing the CUJ (scope clarification). Neither option is documented.
* **Recommendation:** Make the scope decision explicitly in the design. The simpler resolution is to remove "typed a request to speak with a person" from CUJ 3 and replace it with "has clicked the escalation offer shown in a refusal response." This keeps the topology exactly as drawn, requires no new component, and matches the concept brief Theme 1 single-code-path resolution. If user-typed escalation is a hard requirement, add a pre-graph intent routing step as a named node in the topology and specify it as a new implementation item.

---

### Unscored Cross-Vertical Boundary Tests Consume 7–8% of Eval Budget — Severity: Nit

* **Affected Scope:** `eval_dataset.json` distribution (line 644), Evaluation Architecture section (lines 350–354)
* **Flag:** New (pure zoom-out) — Stage 6 Comprehension noted the scoring gap (Finding 6, Nit) but did not connect it to the constrained dataset budget concern
* **Simplicity/Altitude Rationale:** The eval distribution includes approximately 2 cross-vertical boundary test questions in a dataset of 25–30 total questions. The five published sub-scores are ragas faithfulness, answer relevancy, refusal accuracy, escalation accuracy, and citation precision. Cross-vertical boundary behavior — whether the `retrieve` node correctly filters by `corpus_id` — does not map to any of these five scoring buckets and is not listed as a sixth metric in the Goals section. Two of the constrained 25–30 question slots are occupied by entries that cannot be scored by any mechanism in `scripts/eval.py` and cannot contribute to any published result. The corpus-isolation invariant is a deterministic filter property already validated in `tests/test_retrieve.py` (item 50), which is the appropriate testing venue for it.
* **Recommendation:** Remove the 2 cross-vertical boundary test entries from the dataset distribution and reallocate the slots to the most informative scored category. If cross-corpus correctness must appear in the published eval, define a sixth sub-score rule explicitly in the Evaluation Architecture section — but that is scope addition and should be a named decision in this document.

---

## Cross-Stage Synthesis

The following systemic altitude-level problems emerge from examining Stage 6 and Stage 7 findings together with the Stage 5 baseline.

### Three Independent Lenses Converged on CUJ 3 / Escalation Architecture

The escalation path was flagged four separate times across three stages and four reviewer roles:

| Stage | Reviewer | Framing |
| --- | --- | --- |
| Stage 5 | `egm-inventive-catalyst` (M-1) | Auto-escalation fires Slack without user consent; inverts escalation from push to pull |
| Stage 5 | `egm-zoom-out` | check_confidence uses fragile string-matching to detect uncertain state |
| Stage 6 | Comprehension (Finding 1, Blocker) | No intent detection path exists for user-initiated escalation |
| Stage 7 | `egm-design` (B1, Blocker) | `check_confidence → uncertain → escalate` is automatic, contradicting CUJ 3 |

Each reviewer approached from a different angle (user experience, implementation accuracy, comprehension, design correctness) and independently reached the same section. The convergence pattern indicates that the escalation path is a design-level scope resolution gap — not a local wording issue — that must be resolved before implementation begins. The fix is a single scope decision (narrow CUJ 3 or add an intent node) that removes the ambiguity for all four findings simultaneously.

### Three Independent Lenses Converged on check_confidence Node Definition

| Stage | Reviewer | Framing |
| --- | --- | --- |
| Stage 5 | `egm-zoom-out` (Major) | String-matching on LLM output is fragile; confidence signal is already in state |
| Stage 5 | `egm-inventive-catalyst` (M-5) | Triple-redundant refusal detection creates routing ambiguity |
| Stage 6 | Comprehension (Finding 2, Major) | Node writes to state but is defined as a conditional edge — mutually exclusive in LangGraph |
| Stage 7 | `egm-design` (M4) | Confidence algorithm is unspecified |

Four lenses flagging the same node from different angles (altitude, redundancy, LangGraph model correctness, algorithm underspecification) confirms that the `check_confidence` specification is the least well-defined component in the design. It needs to be fully respecified: its LangGraph role (node vs. edge function), its algorithm, and its routing targets all require explicit documentation before implementation.

### Missing Risks and Mitigations Section Is a Structural Altitude Signal

Stage 7 `egm-design` and `egm-structural` both independently raised the absence of a Risks and Mitigations section as a Major finding. The concepts brief contains a risk table (embedding dimension lock-in, eval harness triggering live Slack escalations, schema migration, Loom recording quality). None of these risks migrated into the design document. This is an altitude issue: the design document is operating at an implementation specification altitude in its detailed plan while omitting the architectural risk posture that belongs at design altitude. The fix is a single section addition, not a rewrite, but it represents a gap between what the brainstorm resolved and what the design document carries forward.

### Overall Document Coherence After All Stages

The design document is architecturally coherent at the system level. Technology choices are consistent, the build ordering is correctly sequenced, and the factory pattern for provider swappability is structurally sound. The coherence failures are specific, not pervasive:

- The CUJ 3 vs. topology mismatch (the only Blocker introduced at Stage 8) requires a scope decision before the document can be acted on without ambiguity.
- The polymorphic ingestion YAGNI (Stage 5 Blocker) is the only scope addition that is architecturally harmful rather than merely extra work.
- The check_confidence underspecification (convergence of four findings) is the most critical component-level gap.
- All remaining findings from prior stages improve quality or correctness but do not block implementation of the core design.

The document is actionable for the core pipeline if the CUJ 3 scope decision is resolved and the Stage 5 polymorphic ingestion Blocker is accepted.

---

## Priority Issues

Only new findings not present in `zoom_out_report.md` (Stage 5) are listed here. Findings from prior stages are ranked in `zoom_out_report.md` and `critic_report.md`.

---

### 🔴 Blocker — CUJ 3 Specifies User-Initiated Escalation That the Topology Cannot Fulfill

* **Affected Scope:** CUJ 3 (lines 76–79), Mermaid diagram (lines 134–143), node topology table (lines 145–152)
* **Why Blocker:** The CUJ and the architecture are internally contradictory. An implementer following this document cannot satisfy both. The gap requires a scope decision between two options with significantly different complexity profiles (add an intent classifier node, or narrow the CUJ). Without that decision, the implementation scope is ambiguous. This is a design-level coherence failure, not a local correction.
* **Action:** Choose one: (a) Remove the "typed a request to speak with a person" trigger from CUJ 3 and replace with "clicked the escalation offer in a refusal response" — this keeps the topology as-is; or (b) Add a pre-graph intent routing step to the node topology and specify it as a new implementation item. Document the choice and its rationale explicitly in the design.

---

### 🟢 Nit — Cross-Vertical Boundary Tests Consume Eval Budget Without Scoring Coverage

* **Affected Scope:** eval_dataset.json distribution (line 644), Evaluation Architecture section (lines 350–354)
* **Why Nit:** The 2 unscored entries are a small budget waste and a minor coherence gap; they do not block implementation and do not affect the published sub-scores.
* **Action:** Remove the 2 cross-vertical boundary test entries from the dataset distribution. The corpus-isolation invariant is already unit-tested in `tests/test_retrieve.py` (item 50), which is the correct venue for deterministic filter behavior verification.

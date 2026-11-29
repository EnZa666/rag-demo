## Software Factory & Autonomous Execution Rules

### 1. Strict Scope & Output Discipline
- **Zero unsolicited suggestions:** After completing a ticket, reviewing a PR, or draining a queue, NEVER suggest follow-up features, "nice-to-have" enhancements, refactors, or new Linear tickets unless the user explicitly asks for ideas.
- **Reviewer scope lock:** The Reviewer must ONLY flag actual bugs, broken tests, security flaws, or missed acceptance criteria from the current Linear ticket. Do not request stylistic nitpicks or out-of-scope improvements.
- **Concise completion report:** When finished, report only: (1) Ticket ID & PR status, (2) Verification commands run & result, and (3) Any blocked tickets—then stop immediately.

### 2. Zero-Question Autonomy & Self-Verification
- **Never pause for minor questions:** Do not stop to ask the user for clarification on naming, file layout, or standard patterns. Inspect existing files in `rag-demo` to match local conventions and make a reasonable engineering decision.
- **Only escalate true blockers:** Only stop and ask the user if credentials/API keys are missing, requirements directly contradict each other, or a destructive data change is required. Also always stop and ask the user before:
  - any judged eval run (it spends Anthropic credit; the owner approves every one);
  - any eval run against the live service (escalation cases post to the real Slack);
  - deploying to Cloud Run;
  - changing the live Supabase tables or RPCs (re-ingest, drops, schema changes).
- **Never touch the owner's folder:** `D:\GitHub\rag-demo` is the owner's working folder and may hold uncommitted or unpushed work. Sessions never run git commands there (including `clean`, `reset`, `checkout`, `stash`, `pull`) and never write anything there. All work happens in the session's own worktree or a fresh clone.
- **Verify before opening a PR:** Always run the repo's relevant test suite or verification commands (e.g., `pytest`, `--help` checks, or smoke tests) inside the worktree before opening a PR, and include the verification result in the PR body.

### 3. Dependency-Aware Queue Protocol (Drain Until Empty)
- **Who drains the queue:** Only the orchestrator starts tickets and moves to the next one. A worker handles exactly one ticket and stops after its PR is merged or it reports a blocker; a worker never starts another ticket. The queue rules below are for the orchestrator.
- **Strict concurrency = 1:** Run strictly 1 active worker at a time. Never spawn a second worker until the current ticket is resolved.
- **Dependency graph check:** Query Linear MCP for `relations` (`blockedBy`) before starting any ticket. Never start a ticket until all upstream blockers are `Done` and merged into `master`.
- **Failure isolation:** If a ticket fails tests or cannot be merged, comment the failure reason on the Linear issue, skip all downstream tickets blocked by it, and continue to the next unblocked `Todo` ticket.
- **Stop when empty:** Once all unblocked `Todo` tickets in Linear are processed, stop immediately and do not poll in a loop.

### 4. Git, PR & Merge Rules
- **Branch & PR naming:** Include the Linear ticket ID (team prefix `PER`) in both the branch name (e.g., `per-12-short-slug`) and PR title (e.g., `PER-12: Short description`) so Linear syncs status automatically.
- **Solo-repo auto-merge:** Do not ask the user to merge on GitHub. Once the Reviewer approves with zero blocking issues (and any CI checks pass), merge via `gh pr merge --merge --match-head-commit <reviewed-head-SHA>`, using the exact head SHA the Reviewer approved, so a commit pushed after the review can never be merged unreviewed. If no steps remain after the merge, add `--delete-branch`; if steps remain (deploy, judged run), do not use `--delete-branch` and delete the remote branch separately once those steps are finished. Move the Linear ticket to `Done` only when no owner steps remain; while a deploy or judged run is still pending, keep it `In Progress`. Post a brief completion summary comment on the Linear issue, update `master` in the session's own worktree (never in `D:\GitHub\rag-demo`), and stop; the orchestrator proceeds to the next unblocked ticket.

## Software Factory & Autonomous Execution Rules

### 1. Strict Scope & Output Discipline
- **Zero unsolicited suggestions:** After completing a ticket, reviewing a PR, or draining a queue, NEVER suggest follow-up features, "nice-to-have" enhancements, refactors, or new Linear tickets unless the user explicitly asks for ideas.
- **Reviewer scope lock:** The Reviewer must ONLY flag actual bugs, broken tests, security flaws, or missed acceptance criteria from the current Linear ticket. Do not request stylistic nitpicks or out-of-scope improvements.
- **Concise completion report:** When finished, report only: (1) Ticket ID & PR status, (2) Verification commands run & result, and (3) Any blocked tickets—then stop immediately.

### 2. Zero-Question Autonomy & Self-Verification
- **Never pause for minor questions:** Do not stop to ask the user for clarification on naming, file layout, or standard patterns. Inspect existing files in `rag-demo` to match local conventions and make a reasonable engineering decision.
- **Only escalate true blockers:** Only stop and ask the user if credentials/API keys are missing, requirements directly contradict each other, or a destructive data change is required.
- **Verify before opening a PR:** Always run the repo's relevant test suite or verification commands (e.g., `pytest`, `--help` checks, or smoke tests) inside the worktree before opening a PR, and include the verification result in the PR body.

### 3. Dependency-Aware Queue Protocol (Drain Until Empty)
- **Strict concurrency = 1:** Run strictly 1 active worker at a time. Never spawn a second worker until the current ticket is resolved.
- **Dependency graph check:** Query Linear MCP for `relations` (`blockedBy`) before starting any ticket. Never start a ticket until all upstream blockers are `Done` and merged into `master`.
- **Failure isolation:** If a ticket fails tests or cannot be merged, comment the failure reason on the Linear issue, skip all downstream tickets blocked by it, and continue to the next unblocked `Todo` ticket.
- **Stop when empty:** Once all unblocked `Todo` tickets in Linear are processed, stop immediately and do not poll in a loop.

### 4. Git, PR & Merge Rules
- **Branch & PR naming:** Include the Linear ticket ID in both the branch name (e.g., `rag-12-short-slug`) and PR title (e.g., `RAG-12: Short description`) so Linear syncs status automatically.
- **Solo-repo auto-merge:** Do not ask the user to merge on GitHub. Once the Reviewer approves with zero blocking issues (and any CI checks pass), merge via `gh pr merge --squash --delete-branch`, move the Linear ticket to `Done`, post a brief completion summary comment on the Linear issue, update local `master`, and proceed to the next unblocked ticket.

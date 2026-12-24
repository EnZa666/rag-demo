## Software Factory & Autonomous Execution Rules

### 1. Strict Scope & Output Discipline
- **Zero unsolicited suggestions:** After completing a ticket, reviewing a PR, or draining a queue, NEVER suggest follow-up features, "nice-to-have" enhancements, refactors, or new Linear tickets unless the user explicitly asks for ideas.
- **Reviewer scope lock:** The Reviewer must ONLY flag actual bugs, broken tests, security flaws, or missed acceptance criteria from the current Linear ticket or GitHub issue. Do not request stylistic nitpicks or out-of-scope improvements.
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

### 3. Git, PR & Merge Rules
- **Branch & PR naming:** Software factory work comes from GitHub issues and needs no Linear ID. For work that has a Linear ticket, include the Linear ticket ID (team prefix `PER`) in both the branch name (e.g., `per-12-short-slug`) and PR title (e.g., `PER-12: Short description`) so Linear syncs status automatically.
- **Merging:** Only the software factory's land stage merges. No other session or agent merges a pull request.

# Protect merged worktrees before HQ launches or resumes a run
Applies when: A launch removed a worktree the owner wanted preserved. Later previews identified additional worktrees containing local proof files.
Root cause: hq conduct and hq wake invoke automatic pruning without access to preservation requests made in chat.
Fix: Run hq worktrees prune --dry-run --repo <repo> before launch. Inspect local edits and ignored evidence. Archive valuable files and verify the copies. With authorization, use git worktree lock --reason on worktrees to preserve. Release only your own locks when authorized. A removed checkout can be recreated from its original commit, but ignored files need a separate backup.
Evidence: dream:sessions/claude-code/c5261bd7-8a06-4955-853f-2141b779003f.jsonl, dream:sessions/codex/01a2959e-93f8-7cc2-9008-2a6b59199b58.jsonl, dream:sessions/claude-code/32d65a09-65a9-4cda-8455-7fe146c0d3ba.jsonl, dream:sessions/claude-code/9fb64afd-5f83-4e18-a710-510121d98f6e.jsonl, dream:sessions/codex/01a2a2a9-93ec-7960-850c-4d8f2cdf8e05.jsonl
Occurrences: 1 · Last confirmed: 2026-12-24 · Status: active

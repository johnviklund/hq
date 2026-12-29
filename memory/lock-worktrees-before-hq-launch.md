# Protect merged worktrees before HQ launches or resumes a run
Applies when: A launch removed a worktree the owner wanted preserved. Later previews identified additional worktrees containing local proof files.
Root cause: hq conduct and hq wake invoke automatic pruning without access to preservation requests made in chat.
Fix: Run hq worktrees prune --dry-run --repo <repo> before launch. Inspect local edits and ignored evidence. Archive valuable files and verify the copies. With authorization, use git worktree lock --reason on worktrees to preserve. Release only your own locks when authorized. A removed checkout can be recreated from its original commit, but ignored files need a separate backup.
Evidence: Dream review https://github.com/johnviklund/hq/pull/361
Occurrences: 1 · Last confirmed: 2026-12-24 · Status: active

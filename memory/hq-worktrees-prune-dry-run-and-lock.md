# Preview HQ worktree cleanup and protect worktrees that must survive
Applies when: A state inspection removed five finished worktrees and their local branches, four belonging to other work.
Root cause: The prune command performs cleanup unless --dry-run is supplied. Launching hq conduct also attempts cleanup.
Fix: Run hq worktrees prune --dry-run first and verify ownership of every listed worktree. Only authorize actual cleanup when all listed worktrees may be removed. Use git worktree lock to protect worktrees that must survive automatic cleanup and preserve existing locks.
Evidence: dream:sessions/t3-code/5e37e06b-cc63-4d02-808a-1833a82e8081.jsonl, dream:sessions/codex/01a2c67e-cb92-7a92-afdd-1d8faea97dcf.jsonl
Occurrences: 1 · Last confirmed: 2026-12-31 · Status: active

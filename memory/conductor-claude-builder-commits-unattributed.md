# Claude Code sandbox sessions can lose conductor commit attribution
Applies when: Selecting a builder for a batch or investigating a failed attribution probe or an uncredited commit.
Root cause: The Claude sandbox shell dropped core.hooksPath from GIT_CONFIG_PARAMETERS. The real-client measurement reproduced the missing hook, and the builder documented an explicit hook-path workaround.
Fix: Before batch approval, use an authorized Conductor attribution probe in a disposable repo. If it fails, propose an eligible fallback and keep per-run checks enabled. For an existing builder session, pass the current conductor step's hook directory explicitly with git -c core.hooksPath=<step-hooks-directory> commit and stop if the hook cannot run. For rejected commits, verify the worktree and idle locks, preserve the commit on a recovery branch, back up and remove the failed step's queued writes from the active queue, restore the checked parent with git reset --keep, and resume the finding through conductor.
Evidence: dream:sessions/codex/01a2712b-a7aa-78f0-8d0f-aec3a9e57a56.jsonl, dream:sessions/codex/01a27b85-df2c-75e1-a6c7-8afc5d1e56fd.jsonl, dream:sessions/codex/01a27b5e-b363-7981-8f7d-37f3b87d766c.jsonl
Evidence: [HQ #346](https://github.com/johnviklund/hq/issues/346) (batch ending at PR #344)
Occurrences: 2 · Last confirmed: 2026-12-21 · Status: active
Enforced by: pending — [HQ #346](https://github.com/johnviklund/hq/issues/346)

# Use `needs-human` for the hq gate and `Escalated` for board status
Applies when: Live GitHub queries found 23 open issues with the stray label and zero open issues with `needs-human`.
Root cause: The label migration used the board status name for the live repository label. Repository labels and Project Status options are configured independently.
Fix: Verify the live labels and affected issue set during a gate rename. Move the affected issues to `needs-human`, verify their coverage, and remove the stray label after migration.
Evidence: dream:sessions/claude-code/00ab41e4-66d6-4be0-bd95-196c20c846df.jsonl
Occurrences: 1 · Last confirmed: 2026-11-30 · Status: active

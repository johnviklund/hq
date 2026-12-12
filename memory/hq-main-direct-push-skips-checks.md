# hq's main takes direct pushes, so CI checks and CODEOWNERS can't block a change
Applies when: A direct push to main showed 'skipped 4 required status checks'. A DESIGN.md edit claimed CODEOWNERS means config changes only land through PRs the owners approve, which isn't true for hq.
Root cause: main accepts direct pushes that bypass required status checks and has no code-owner review rule.
Fix: Follow [AGENTS.md](../AGENTS.md) for the shipping path and local checks before a direct push. Describe CODEOWNERS as a record of ownership.
Evidence: dream:sessions/claude-code/83937148-9668-45a7-bf9e-1283481778d5.jsonl, dream:sessions/claude-code/a1e9916d-8943-480b-8f95-ea23bad15c48.jsonl
Occurrences: 1 · Last confirmed: 2026-12-12 · Status: active

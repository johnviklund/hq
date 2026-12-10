# hq's main takes direct pushes, so CI checks and CODEOWNERS can't block a change
Applies when: A direct push to main showed 'skipped 4 required status checks'. A DESIGN.md edit claimed CODEOWNERS means config changes only land through PRs the owners approve, which isn't true for hq.
Root cause: main accepts direct pushes that bypass required status checks and has no code-owner review rule. hq conduct opens a PR for each issue no matter what AGENTS.md says.
Fix: Run pytest, Ruff, hq check all and hq check web locally before any direct push to main. Don't describe CODEOWNERS as enforcing anything on hq. After an hq conduct run, ask whether to merge its PR or put the commits on main.
Evidence: dream:sessions/claude-code/83937148-9668-45a7-bf9e-1283481778d5.jsonl, dream:sessions/claude-code/a1e9916d-8943-480b-8f95-ea23bad15c48.jsonl
Occurrences: 1 · Last confirmed: 2026-12-10 · Status: active

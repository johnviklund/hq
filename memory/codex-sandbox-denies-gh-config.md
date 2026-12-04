# In hq, the conductor's Codex sandbox always denies ~/.config/gh
Applies when: benchmarks/check_seed.py could not read the three local seed repos inside the Codex sandbox in worktree 168, even though seed.jsonl and incumbent.json were unchanged.
Root cause: By design, the conductor denies Codex any read of ~/.config/gh and confines it to the repo (decision on sandboxed runs and the codex-seat fix).
Fix: Do not treat this as a code defect. Ask the human to disable the conductor sandbox for that one worktree, or run the script outside Codex, and record the result as evidence.
Evidence: dream:decisions/hq/decisions.jsonl#answer_f57c091bcb2988fd, dream:decisions/hq/decisions.jsonl#answer_633346c4076e86b9
Occurrences: 1 · Last confirmed: 2026-12-04 · Status: active

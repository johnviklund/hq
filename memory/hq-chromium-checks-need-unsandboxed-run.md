# In hq, Chromium proof rows stay BLOCKED inside the conductor sandbox
Applies when: jflow checks run by hq conduct report Chromium or UI regression rows as BLOCKED and stop for the human (seen on #162, #166, #167, #176, #181, #189, #191, and #192).
Root cause: The conductor sandbox blocks Chromium's local Unix sockets, and conductor's `sandbox_policy` matches `sandbox.repos` only on the worktree folder name (`192`) or exact worktree path rather than the common repo root (`hq`), so per-repo config never matches `hq conduct` worktrees.
Fix: Until `conductor.py` matches `sandbox.repos` against the common git root and `~/.config/conductor/config.json` sets an `"hq"` entry, either run the Chromium checks directly on the worktree outside conductor's sandbox or disable the sandbox for that single worktree path.
Evidence: dream:decisions/hq/decisions.jsonl#answer_b4f3d370bb9f0a9c, dream:decisions/hq/decisions.jsonl#answer_f5df7daed23fd98d, dream:decisions/hq/decisions.jsonl#answer_bb9a81616dd95194, dream:decisions/hq/decisions.jsonl#answer_4441b87bf54bb1a2, dream:decisions/hq/decisions.jsonl#answer_edf583d1cf44e657 · #192
Occurrences: 2 · Last confirmed: 2026-12-03 · Status: active
Enforced by: pending — match linked worktree common root in conductor.py sandbox_policy and set "hq" in ~/.config/conductor/config.json

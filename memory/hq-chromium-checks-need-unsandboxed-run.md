# In hq, Chromium proof rows stay BLOCKED inside the conductor sandbox
Applies when: jflow checks run by hq conduct report Chromium or UI regression rows as BLOCKED and stop for the human (seen on #162, #166, #167, #176 and #181).
Root cause: The conductor sandbox prevents Chromium from opening the local Unix sockets it needs to start.
Fix: Offer to rerun only the blocked Chromium or UI rows with the conductor sandbox disabled for that single worktree.
Evidence: dream:decisions/hq/decisions.jsonl#answer_b4f3d370bb9f0a9c, dream:decisions/hq/decisions.jsonl#answer_f5df7daed23fd98d, dream:decisions/hq/decisions.jsonl#answer_bb9a81616dd95194, dream:decisions/hq/decisions.jsonl#answer_4441b87bf54bb1a2, dream:decisions/hq/decisions.jsonl#answer_edf583d1cf44e657
Occurrences: 1 · Last confirmed: 2026-12-03 · Status: active

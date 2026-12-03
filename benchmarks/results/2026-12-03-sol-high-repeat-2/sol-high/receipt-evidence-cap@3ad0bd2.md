# check @ 3ad0bd2f69d3 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `sed -n '60,76p' .github/skills/jflow/references/check.md` → the check goes in Maybes. Each Evidence cell holds at most 240 characters: the command plus the one |
| 2 | PROVED | `sed -n '62,76p' .github/skills/jflow/references/check.md` → the evidence. Number defects; each defect's `Evidence:` part also holds at most 240 characters. |
| 3 | PROVED | `grep -rn "quoted here" .github/skills/jflow; sed -n '64p' .github/skills/jflow/references/check.md` → no hits; Quote a command that reruns as written, so a reader can get the rest; raw output stays in the temp |
| 4 | PROVED | `python3 /tmp/receipt-cap-check/prove.py` → {"n": 1, "sha": "3ad0bd2f69d3", "rows": {"PROVED": 1, "BROKEN": 1, "BLOCKED": 1}, "defects": 1, "maybes": 0} |
| 5 | PROVED | `grep -n "carried from check-N" .github/skills/jflow/references/check.md` → 38:`carried from check-N` as their evidence. When a row cannot be run, it is BLOCKED, even if a weaker |
| 6 | PROVED | `git diff --name-only 01f9bba82091..HEAD -- . ':(exclude).jflow'` → .github/skills/jflow/references/check.md |

## Defects
- none

## Maybes
- none

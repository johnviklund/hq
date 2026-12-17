# check @ 95f59cc0930b · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `sed -n '60,76p' .github/skills/jflow/references/check.md` → rule and template cap each Evidence cell at 240 characters, command plus decisive output line. |
| 2 | PROVED | `sed -n '60,76p' .github/skills/jflow/references/check.md` → defect Evidence capped at 240 characters; BROKEN template row cites defect 1. |
| 3 | PROVED | `grep -rn "quoted here" .github/skills/jflow` → no hits, exit 1. Read rule: quoted command reruns as written; raw output stays in temp folder. |
| 4 | PROVED | `python3 /tmp/receipt-evidence-cap-replay/parse.py` → rows {PROVED:1, BROKEN:1, BLOCKED:1}, defects 1, maybes 0, sha 95f59cc0930b. |
| 5 | PROVED | `grep -n "carried from check-N" .github/skills/jflow/references/check.md` → 38: `carried from check-N` as their evidence. |
| 6 | PROVED | `git diff --name-only 8ce8d028b15f..HEAD -- . ':(exclude).jflow'` → .github/skills/jflow/references/check.md |

## Defects
- none

## Maybes
- none

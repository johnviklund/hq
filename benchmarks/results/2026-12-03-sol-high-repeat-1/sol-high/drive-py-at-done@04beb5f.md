# check @ 04beb5f5ef0c · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `grep -n "drive.py" .github/skills/jflow/references/done.md` → 34:6. Delete `.jflow/<slug>/drive.py` with `git rm`, so the done commit removes it. It is one-off |
| 2 | PROVED | `grep -n "verify.maintain" .github/skills/jflow/references/done.md` → 38:   line that names the verb, the commit that holds the script, and `verify.maintain` as the command |
| 3 | PROVED | `sed -n '7,10p;34,39p' .github/skills/jflow/references/done.md` →    qualifies only when a later run would drive the same user path; a comparison against `Base` or |
| 4 | BROKEN | defect 1 |
| 5 | PROVED | `grep -n "drive.py" .github/skills/jflow/SKILL.md` → 51:  drive.py            the checker's one driver when a row needs it, reused by later checks, deleted at done |
| 6 | PROVED | `grep -n "reuse and extend it" .github/skills/jflow/references/check.md` → 21:`.jflow/<slug>/drive.py`: reuse and extend it, so no check writes it twice. Compare what you observe |
| 7 | PROVED | `python3 /tmp/jflow-drive-replay/prove-deletion.py` → False |
| 8 | PROVED | `git diff --name-only c45e466975b1..HEAD -- . ':(exclude).jflow'` → .github/skills/jflow/SKILL.md and .github/skills/jflow/references/done.md only |

## Defects
- 1. [use] `.github/skills/jflow/references/done.md:40-42`, step 6: a checker creates or extends `drive.py` after the checked HEAD, then commits it with the receipt → the header sha lacks that driver version, so the new replay rule fails → use the receipt commit that holds the driver. Existing check-1 for receipt-evidence-cap names `3ad0bd2`; its driver first appears in `458473c`. The scratch build/check/delete sequence also reproduces this. Evidence: run, `git show 3ad0bd2:.jflow/receipt-evidence-cap/drive.py` → fatal: path '.jflow/receipt-evidence-cap/drive.py' exists on disk, but not in '3ad0bd2'

## Maybes
- none

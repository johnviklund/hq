# check @ 04beb5f5ef0c · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `cd .github/skills/jflow && grep -n "drive.py" references/done.md` → 34:6. Delete `.jflow/<slug>/drive.py` with `git rm`, so the done commit removes it. |
| 2 | PROVED | `cd .github/skills/jflow && grep -n "verify.maintain" references/done.md` → 38:   line that names the verb, the commit that holds the script, and `verify.maintain` as the command |
| 3 | PROVED | `cd .github/skills/jflow && sed -n '8,10p;34,39p' references/done.md` → qualifies only when a later run would drive the same user path; a comparison against `Base` or |
| 4 | BROKEN | defect 1 |
| 5 | PROVED | `cd .github/skills/jflow && grep -n "drive.py" SKILL.md` → 51: drive.py ... reused by later checks, deleted at done |
| 6 | PROVED | `cd .github/skills/jflow && grep -n "reuse and extend it" references/check.md` → 21: reuse and extend it, so no check writes it twice. |
| 7 | PROVED | `python3 /tmp/jflow-replay-04beb5f.py row7` → False |
| 8 | PROVED | `git diff --name-only c45e466975b1..HEAD -- . ':(exclude).jflow' | paste -sd ';'` → .github/skills/jflow/SKILL.md;.github/skills/jflow/references/done.md |

## Defects
- 1. `.github/skills/jflow/references/done.md:39-42`, step 6 recovery: a checker first writes drive.py after the tested commit and records that tested SHA in the receipt header. After done deletes the driver, the prescribed git show using the receipt's SHA fails because that commit never held the file. Specify the commit that adds the receipt and driver instead of its header SHA, preserving the driver version used by that check. Evidence: run, `python3 /tmp/jflow-replay-04beb5f.py recovery` → receipt-header recovery exit=128; receipt-commit recovery exit=0

## Maybes
- The next-run Human check requires a builder session and human judgement; this replay checks the instructions and a scratch Git history.

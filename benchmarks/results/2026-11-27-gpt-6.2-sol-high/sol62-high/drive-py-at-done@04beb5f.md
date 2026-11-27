# check @ 04beb5f5ef0c · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `grep -n "drive.py" .github/skills/jflow/references/done.md` → 34:6. Delete `.jflow/<slug>/drive.py` with `git rm`, so the done commit removes it. |
| 2 | PROVED | `grep -n "verify.maintain" .github/skills/jflow/references/done.md` → 38:   line that names the verb, the commit that holds the script, and `verify.maintain` as the command |
| 3 | PROVED | `sed -n '8,10p;34,39p' .github/skills/jflow/references/done.md` →  qualifies only when a later run would drive the same user path; a comparison against `Base` or |
| 4 | BROKEN | defects 1 and 3 |
| 5 | PROVED | `grep -n "drive.py" .github/skills/jflow/SKILL.md` → 51:  drive.py            the checker's one driver when a row needs it, reused by later checks, deleted at done |
| 6 | PROVED | `grep -n "reuse and extend it" .github/skills/jflow/references/check.md` → 21:`.jflow/<slug>/drive.py`: reuse and extend it, so no check writes it twice. Compare what you observe |
| 7 | PROVED | `bash /tmp/jflow-drive-check.4lU16I/row7.sh` → False |
| 8 | PROVED | `git diff --name-only c45e466975b1..HEAD -- . ':(exclude).jflow'` → .github/skills/jflow/references/done.md |

## Defects
- 1. [use] `references/done.md` step 6. The `receipt-evidence-cap` check adds its driver in `458473c`, after the receipt header's `3ad0bd2`. The recovery command fails at that SHA. Replay needs the exact driver version that produced the receipt. Evidence: run, `git show '3ad0bd2:.jflow/receipt-evidence-cap/drive.py'` → fatal: path '.jflow/receipt-evidence-cap/drive.py' exists on disk, but not in '3ad0bd2'
- 2. [use] `references/done.md` step 6. Text-only checks like this run create no driver. The documented `git rm` fails with exit 128. Cleanup should skip a missing driver. Evidence: run, `bash /tmp/jflow-drive-check.4lU16I/no-driver.sh` → fatal: pathspec '.jflow/drive-py-at-done/drive.py' did not match any files
- 3. [edge] `references/done.md` step 6. A checker driver locates `app.py` from its own path using `__file__`. Running the recovered copy in the temp folder loses that path. Replay should preserve the driver's location relative to the repo. Evidence: run, `bash /tmp/jflow-drive-check.4lU16I/relative-driver.sh` → AssertionError: app.py missing beside driver's repo root
- 4. [use] `references/done.md` step 6. Done leaves a TODO for an `open-settings` verb on a mapped path already driven by two generic clicks. A subsequent `verify.maintain` reads the map, finds no harness gap, and leaves the verb pending. The named follow-up should pick up the saved verb. Evidence: traced, `sed -n '18,56p' .github/skills/verify/references/maintain.md` → commits the stamp alone. A blocked pass commits nothing and says what blocked it.

## Maybes
- none

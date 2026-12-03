# check @ 04beb5f5ef0c · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `cd .github/skills/jflow && grep -n "drive.py" references/done.md` → 34: Delete `.jflow/<slug>/drive.py` with `git rm`, so the done commit removes it. |
| 2 | PROVED | `cd .github/skills/jflow && grep -n "verify.maintain" references/done.md` → 38: line that names the verb, the commit that holds the script, and `verify.maintain` as the command |
| 3 | PROVED | `sed -n '8,10p;34,39p' .github/skills/jflow/references/done.md` → qualifies only when a later run would drive the same user path; a comparison against `Base` or an attack never does. Step 2 shows the candidate. |
| 4 | BROKEN | defect 1 |
| 5 | PROVED | `cd .github/skills/jflow && grep -n "drive.py" SKILL.md` → 51: drive.py the checker's one driver when a row needs it, reused by later checks, deleted at done |
| 6 | PROVED | `cd .github/skills/jflow && grep -n "reuse and extend it" references/check.md` → 21: `.jflow/<slug>/drive.py`: reuse and extend it, so no check writes it twice. |
| 7 | PROVED | `python3 /tmp/jflow-drive-check/probe.py row7` → False |
| 8 | PROVED | `git diff --name-only c45e466975b1..HEAD -- . ':(exclude).jflow'` → .github/skills/jflow/SKILL.md; .github/skills/jflow/references/done.md |

## Defects
- 1. [use] `.github/skills/jflow/references/done.md:40`, step 6: a checker supplies a driver using `Path(__file__).resolve().parents[2]` to locate the repo's `app.py`. It prints 42 at its receipt commit. After deletion, the prescribed `git show` into a temp folder changes that root and fails. Replay must preserve the driver's repository layout. Evidence: run, `python3 /tmp/jflow-drive-check/probe.py replay` → temp-copy replay: exit 1; FileNotFoundError: '/tmp/app.py'.

## Maybes
- none

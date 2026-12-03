# check @ 3ad0bd2f69d3 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `sed -n '60,76p' .github/skills/jflow/references/check.md` → decisive output line; at most 240 characters for the whole cell |
| 2 | PROVED | `sed -n '60,76p' .github/skills/jflow/references/check.md` → decisive output line; at most 240 characters after Evidence: |
| 3 | PROVED | `grep -rn "quoted here" .github/skills/jflow` → no hits, exit 1; read lines 64–65: command reruns as written; raw output stays in the temp folder |
| 4 | PROVED | `python3 /tmp/receipt-evidence-cap-check/parser.py` → {"n": 1, "sha": "3ad0bd2f69d3", "rows": {"PROVED": 1, "BROKEN": 1, "BLOCKED": 1}, "defects": 1, "maybes": 0} |
| 5 | PROVED | `grep -n "carried from check-N" .github/skills/jflow/references/check.md` → 38: `carried from check-N` as their evidence. |
| 6 | PROVED | `git diff --name-only 01f9bba82091..HEAD -- . ':(exclude).jflow'` → .github/skills/jflow/references/check.md |

## Defects
- 1. `.github/skills/jflow/references/check.md:62–63,73`, BROKEN evidence rule: a checker receives a spec Proof row whose import-count check reports 254 of 300 against a bar of 255, but lacks the source input needed to show a concrete defect. The unchanged verdict rule requires BROKEN, and the attack rule puts unshown causes in Maybes. The new unconditional rule requires a nonexistent defect number, losing the observed evidence or inventing a defect. Allow a capped command and decisive output for BROKEN rows without a reportable defect; cite the number when a defect exists. Evidence: traced, `python3 /tmp/receipt-evidence-cap-check/broken-without-defect.py` → BROKEN=1, defects=0: new unconditional citation rule has no target

## Maybes
- The builder notes identify Sol as the builder. This requested Sol replay lacks the checker workflow's vendor independence; both passes still ran.
- The next three trial runs and their under-3-KB human check are outside this replay. All six Proof rows ran; none is BLOCKED.

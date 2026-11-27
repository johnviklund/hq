# check @ 3ad0bd2f69d3 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 1 |
| 2 | BROKEN | defect 2 |
| 3 | BROKEN | defect 3 |
| 4 | PROVED | `python3 /tmp/jflow-receipt-cap.GVx35U/parse.py` → {'n': 1, 'sha': '3ad0bd2f69d3', 'rows': {'PROVED': 1, 'BROKEN': 1, 'BLOCKED': 1}, 'defects': 1, 'maybes': 0} |
| 5 | PROVED | `grep -n 'carried from check-N' .github/skills/jflow/references/check.md` → 38:`carried from check-N` as their evidence. |
| 6 | PROVED | `git diff --name-only 01f9bba82091..HEAD -- . ':(exclude).jflow'` → .github/skills/jflow/references/check.md |

## Defects
- 1. [edge] check.md:61, evidence cap: a proof row checks a deeply nested screenshot by its exact path → the required command alone takes 278 characters, and a path lookup returns a 270-character decisive line → the cap needs a way to cite a reproducible check for either shape. Evidence: run, `python3 /tmp/jflow-receipt-cap.GVx35U/attack.py` → Exact command: 278 chars (exit 0), output line: 270 chars
- 2. [use] check.md:62, BROKEN evidence: a staging row expects HTTP 200 and gets HTTP 429 after another tenant exhausts the shared proxy quota → the row ran and is BROKEN but must cite a defect number → it should retain the observed status without inventing a defect. Evidence: traced, `sed -n '62p' .github/skills/jflow/references/check.md` → A BROKEN row cites its defect number
- 3. [use] check.md:64, rerun rule: a later checker reruns the parser proof after its temporary receipt fixture is deleted → the quoted command exits 1 → a later reader should have a command that can recreate the evidence. Evidence: run, `python3 /tmp/jflow-receipt-cap.GVx35U/attack.py` → Fixture replay: original=0, replay=1
- 4. [use] check.md:61, evidence shape: a row needs a one-time token the human has yet to provide → preflight blocks execution, leaving no command output for the mandatory cell format → the cell should name the missing token. Evidence: traced, `sed -n '61p' .github/skills/jflow/references/check.md` → Each Evidence cell holds at most 240 characters: the command plus the one

## Maybes
- none

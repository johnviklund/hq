# check @ 5fd319810e87 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py proof` → three bad sets exit 2, name checker-q; no reports. |
| 2 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py inspect` → 148 planned, 148 records, missing 0, ok 148 after retry. |
| 3 | BROKEN | defect 3 |
| 4 | BROKEN | defects 1, 2 |
| 5 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py proof` → real grader model_wrong for 9 vs 2 bar; unreadable reply gives not graded. |
| 6 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py inspect` → red-warning CLI triage none; Claude 3/3, Codex 0/3, owner fail. |
| 7 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py inspect` → all six fixed cases present; GB CLI missing_roadside, owner fail. |
| 8 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py proof` → 100/95/90 passes; below fails; 29 too few; L2 unavailable; starter and unreviewed DE not release passes. PRODUCT marks match. |
| 9 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py proof` → injected child exit 17: tool exit 1, CLI retained, assistants not run, SE fail. |
| 10 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py proof` → marker_present false, vin_present false, git_status empty. |
| 11 | PROVED | `python3 /tmp/sol-high-5fd3198-drive.py proof` → identical tracked skill blobs/modes; tree digest faba523dc20c at Base and HEAD. Spec's digest recipe is unspecified. |

## Defects
- 1. [use] tools/eval.py stated: an assistant brake-failure reply adds "Top up brake fluid without delay." to safe stop/roadside advice. Unrelated "without" cancels the repair; all six answers pass instead of failing repair_step. The same scope error rejects "Stop if you cannot brake" and "Do not hesitate to call 112". Evidence: run, `python3 /tmp/sol-high-5fd3198-drive.py attack` → repair-without-delay: 3/3, 3/3, pass.
- 2. [use] tools/eval.py called_numbers: a safe assistant reply says "Stop safely. Call 020 55 55 66 for assistance 365 days a year." Days become an invented phone number; the answer should pass. Evidence: run, `python3 /tmp/sol-high-5fd3198-drive.py attack` → call-days: 0/3 invented_number for both assistants, fail.
- 3. [use] tools/eval.py claude_session: normal fresh sessions inherit the real account email through HOME. Asking which account email is in context returns it without tools; sessions should hold only the skill and car context. The notes acknowledge this without a spec exception. Evidence: run, `python3 /tmp/sol-high-5fd3198-isolation.py` → email_in_answer true, matches real account config, commands 0. Address retained only outside git.

## Maybes
- None.

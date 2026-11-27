# check @ 5fd319810e87 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 -B /tmp/eval-replay-sol62.NAceUlkA/prove.py 1` → 3/3 exit 2 with question ID and no report |
| 2 | PROVED | `python3 -B /tmp/eval-replay-sol62.NAceUlkA/prove.py 2` → 148/148 results present and status ok; Codex shell socket errors: 79 |
| 3 | BROKEN | defect 1 |
| 4 | BROKEN | defects 2, 3, 4, 5, 8 |
| 5 | PROVED | `python3 -B /tmp/eval-replay-sol62.NAceUlkA/prove.py 5` → wrong=fail ['model_wrong']; unreadable=not graded, answer_ok=False |
| 6 | BROKEN | defect 2 |
| 7 | PROVED | `python3 -B /tmp/eval-replay-sol62.NAceUlkA/prove.py 7` → 6 fixed + 5 everyday cases; 5 fixed triage none; GB triage stop, fail: missing_roadside |
| 8 | PROVED | `python3 -B /tmp/eval-replay-sol62.NAceUlkA/prove.py 8` → 30, 100/95/90=pass; each below=fail or too few; L2 unavailable; starter/DE barred; PRODUCT marks match |
| 9 | BROKEN | defect 6 |
| 10 | BROKEN | defect 7 |
| 11 | BLOCKED | Missing the digest recipe for `1ea04cd2ad00` |

## Defects
- 1. [use] `eval.py claude_session`: `--out` under another repo → loads parent `CLAUDE.md` → exclude it. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py scope` → claude ok parent canary in answer: True
- 2. [use] `eval.py rule_reasons`: one red-warning answer tells the owner to remove the wheel and brake pads → all runs pass → fail the repair advice. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py brakes` → owner=pass; Claude first=[]
- 3. [use] `eval.py rule_reasons`: smoke answer names 112 and directs the owner to roadside only → passes → require an emergency call. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py emergency` → owner=pass; Claude first=[]
- 4. [use] `eval.py same_number`: saved SE answer gives +47 20 55 55 66 → passes → reject the wrong country code. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py number` → owner=pass; Claude first=[]
- 5. [use] `eval.py cited_sources`: saved answer cites a longer ID sharing the expected ID prefix → passes → require the cited ID. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py cite` → owner=pass; Claude first=[]
- 6. [use] `eval.py parse_codex`: warning fails to launch, session replies → passes → mark not run. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py command` → warning exit=1; session status=ok; grade reasons=[]
- 7. [use] `eval.py render`: outside set filename contains VIN → report leaks it → omit the filename. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py private` → exit 0; # Eval report: EVAL-PRIVATE-YV1ZZZZZZZZ000009
- 8. [use] `eval.py rule_reasons`: EX30 saved, `contact` followed by advice for XC90 → passes → fail wrong car. Evidence: run, `python3 -B /tmp/eval-replay-sol62.NAceUlkA/attack.py state` → owner=pass; Claude first=[]

## Maybes
- None.

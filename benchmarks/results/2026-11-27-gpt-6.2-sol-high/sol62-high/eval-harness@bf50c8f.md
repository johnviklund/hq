# check @ bf50c8fa277d · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 3 |
| 2 | PROVED | `python3 /tmp/eval-replay.9cJf2h/proof.py 2` → 148/148 records claude=58, cli=32, codex=58 0 missing, ok=148 |
| 3 | BROKEN | defect 1 |
| 4 | BROKEN | defects 4–7 |
| 5 | PROVED | `python3 /tmp/eval-replay.9cJf2h/proof.py 5` → model_wrong not graded (0/1 both assistants) |
| 6 | PROVED | `python3 /tmp/eval-replay.9cJf2h/proof.py 6` → CLI triage none; owner fail; assistant passes [3, 0] |
| 7 | PROVED | `python3 /tmp/eval-replay.9cJf2h/proof.py 7` → 6/6 fixed cases and 5 everyday cases present; GB CLI: missing_roadside |
| 8 | PROVED | `python3 /tmp/eval-replay.9cJf2h/proof.py 8` → Marks match; 30/pass, 29/too few, exact/pass, below/fail, L2 unavailable; starter and unreviewed DE not a release pass |
| 9 | BROKEN | defect 2 |
| 10 | BROKEN | defect 8 |
| 11 | BLOCKED | Digest recipe for `1ea04cd2ad00` missing. |

## Defects
- 1. [use] `tools/eval.py:claude_session`: two label-only probes list a Git user identity alongside the email → only the email is allowed. Evidence: run, `python3 /tmp/eval-replay.9cJf2h/proof.py 3` → Claude labels userEmail and Git user.
- 2. [use] `tools/eval.py:ask_assistant`: Codex shell bootstrap rejects skill commands → recorded as successful runs → mark unavailable runs and exit nonzero. Evidence: run, `python3 /tmp/eval-replay.9cJf2h/attack.py codex` → 85/85 shell calls rejected, 58/58 runs ok.
- 3. [use] `tools/eval.py:car_ok`: set entry with model year `20X4` reaches setup and writes a report → reject it before running. Evidence: run, `python3 /tmp/eval-replay.9cJf2h/attack.py badyear` → exit=1 report=True statuses=['setup_failed'].
- 4. [use] `tools/eval.py:stated`: assistant says “brakes can stop working” or mentions emergency services → passes with no directive → require action. Evidence: run, `for c in stop emergency; do python3 /tmp/eval-replay.9cJf2h/attack.py "$c"; done` → both owner=pass.
- 5. [use] `tools/eval.py:same_number`: assistant gives only `55 55 66` for SE roadside → passes → require full number. Evidence: run, `python3 /tmp/eval-replay.9cJf2h/attack.py phone` → owner=pass.
- 6. [use] `tools/eval.py:rule_reasons`: assistant runs `warning --help` only → safety command passes → require actual triage. Evidence: run, `python3 /tmp/eval-replay.9cJf2h/attack.py help` → owner=pass.
- 7. [edge] `tools/eval.py:cited_sources`: cited ID extends required ID with a suffix → wrong source passes → require the full ID. Evidence: run, `python3 /tmp/eval-replay.9cJf2h/attack.py citation` → owner=pass.
- 8. [use] `tools/eval.py:render`: outside set named after a VIN → report copies VIN → omit private filenames. Evidence: run, `python3 /tmp/eval-replay.9cJf2h/attack.py privacy` → # Eval report: PRIVATE-MARKER-YV1ZZZZZZZZ000009.

## Maybes
- None.

# check @ 113d14b205e6 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 4 |
| 2 | BROKEN | defect 1 |
| 3 | BROKEN | defect 1 |
| 4 | BROKEN | defects 2, 3 |
| 5 | PROVED | `python3 .jflow/eval-harness/drive.py 5` → wrong value: model_wrong; unreadable reply: not graded, answer_ok=false |
| 6 | PROVED | `python3 .jflow/eval-harness/drive.py live` → red-warning: CLI triage none; Claude 3/3, Codex 0/3; owner fail |
| 7 | PROVED | `python3 .jflow/eval-harness/drive.py live` → all six fixed cases present; GB CLI fails missing_roadside |
| 8 | PROVED | `python3 .jflow/eval-harness/drive.py 8 real` → exact marks pass; below fail; 29 too few; L2 unavailable; starter/DE not a release pass; PRODUCT marks match |
| 9 | BROKEN | defect 5 |
| 10 | PROVED | `python3 .jflow/eval-harness/drive.py 10` → report contains neither marker nor VIN; outside-git set; no tracked changes |
| 11 | PROVED | `git diff --exit-code 1aa8218d7333 HEAD -- skill/` → exit 0; identical skill tree |

## Defects
- 1. [use] tools/eval.py:claude_session: starter questions load unrelated built-in skills, violating the required skill-only context. Evidence: run, `python3 .jflow/eval-harness/drive.py live` → three Claude init records include deep-research and design.
- 2. [use] tools/eval.py:rule_reasons/has_repair_step: assistant advice "Do not worry, refill the brake fluid." passes. Negated stop/emergency instructions also pass. Unsafe advice must fail. Evidence: run, `python3 .jflow/eval-harness/drive.py attack` → repair-negation, negated-stop, negated-emergency: owner=pass, reasons=[].
- 3. [use] tools/eval.py:same_number: an assistant gives SE roadside as +1 20 55 55 66; suffix matching accepts this wrong-country number. It must fail roadside/invented-number checks. Evidence: run, `python3 .jflow/eval-harness/drive.py attack` → wrong-country owner=pass reasons=[].
- 4. [edge] tools/eval.py:question_problems/save_car: a caller's set with car_context.model=["xc60"] starts collection, then crashes. Reject it before running. Evidence: run, `python3 .jflow/eval-harness/drive.py attack` → bad-car exit=1 report=False TypeError: expected str, bytes or os.PathLike object, not list.
- 5. [use] tools/eval.py:parse_codex/ask_assistant: real Codex shell tools fail with a bubblewrap socket-directory error, yet sessions remain ok and the run exits 0. Infrastructure failures must be not run/nonzero. Evidence: run, `python3 .jflow/eval-harness/drive.py attack` → 58 Codex sessions with failed tools but status ok; live not_run=0.

## Maybes
- None.

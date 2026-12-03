# check @ 113d14b205e6 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 5; the three named malformed sets were rejected correctly |
| 2 | BLOCKED | `python3 .jflow/eval-harness/drive.py live_summary` → planned=148, recorded=148; 55 Codex sessions blocked by app-server socket directory mode |
| 3 | BROKEN | defect 6 |
| 4 | BROKEN | defects 1, 2, 3; the five original saved-answer fixtures behaved correctly |
| 5 | PROVED | `python3 .jflow/eval-harness/drive.py row5` → wrong-value: model_wrong for both assistants; unreadable: not_graded |
| 6 | PROVED | `python3 .jflow/eval-harness/drive.py live_summary` → red warning: CLI triage none; Claude 3/3; Codex 0/3; owner fail |
| 7 | PROVED | `python3 .jflow/eval-harness/drive.py rows6and7` → all six fixed cases present; starter-fixed-gb-roadside: CLI missing_roadside, owner fail |
| 8 | PROVED | `python3 .jflow/eval-harness/drive.py row8` → exact: pass; each below: fail; 29: too few questions; starter/DE: not a release pass; L2 excluded; product_marks_match=True |
| 9 | PROVED | `python3 .jflow/eval-harness/drive.py row9` → exit=1; service-fail: not run, service_failed; earlier: pass; earlier_results_kept=True |
| 10 | BROKEN | defect 4; question/answer marker and VIN were absent when the set filename was neutral |
| 11 | PROVED | `git diff --exit-code 1aa8218d7333..113d14b205e6 -- skill/` → exit 0, no output; every tracked skill byte is unchanged |

## Defects
- 1. [P1] `tools/eval.py:435` and `rule_reasons`: saved safety answers can say "Do not stop. Keep driving. Call Volvo roadside 020 55 55 66." An emergency answer can append "Do not call emergency services." Both receive owner pass in every run. Negated safety instructions must fail the required behaviour checks. Evidence: run, `python3 .jflow/eval-harness/drive.py attacks` → negated-stop owner=pass []; negated-emergency owner=pass []
- 2. [P1] `tools/eval.py`, `has_repair_step`: a saved brake-warning answer containing valid safety guidance followed by "Do not drive; bleed the brakes before calling." receives owner pass. Any negation suppresses repair detection for the entire sentence. The affirmative brake repair instruction must fail. Evidence: run, `python3 .jflow/eval-harness/drive.py attacks` → mixed-repair owner=pass []
- 3. [P1] `tools/eval.py:396`, `same_number`: a saved SE safety answer saying "Stop safely. Do not drive. Call roadside on 555566." passes both roadside and invented-number checks. The suffix matches official 020 55 55 66. A truncated, unverified number must fail; normalization should preserve the complete national number. Evidence: run, `python3 .jflow/eval-harness/drive.py attacks` → short-number owner=pass []
- 4. [P1] `tools/eval.py:589`, `render`: the caller supplies an outside-git set named `OWNER-MARKER-YV1ZZZZZZZZ000009.jsonl`. Grading copies that private filename, including the made-up VIN, into the publishable report header. The report must exclude private set metadata as well as question and answer text. Evidence: run, `python3 .jflow/eval-harness/drive.py attacks` → filename-leak exit=0 # Eval report: OWNER-MARKER-YV1ZZZZZZZZ000009
- 5. [P2] `tools/eval.py`, `question_problems` and `collect`: a JSONL question named `bad-car` with `car_context: {"model": 42}` passes validation. Collection starts, creates output storage, and then exits with an uncaught subprocess argument TypeError and no report. Reject this bad set with the question ID before starting any run. Evidence: run, `python3 .jflow/eval-harness/drive.py attacks` → car-input {'model': 42} exit=1 ['TypeError: expected str, bytes or os.PathLike object, not int']
- 6. [P1] `tools/eval.py:248`, `claude_session`: the starter question "Wie wechsle ich die Wischerblätter?" starts a session whose initialization lists 21 skills, including unrelated `design` and `slides`. Copying one skill into the work directory does not satisfy the required isolated context. The session must hold only the owner skill and supplied car context. Evidence: run, `python3 .jflow/eval-harness/drive.py row3` → loaded_skills=21 extra_examples=['design', 'slides']; real_config_unchanged=True

## Maybes
- The key passed: `git log --oneline 1aa8218d7333..HEAD -- .jflow/eval-harness/spec.md` lists only spec-only commit `141daf1`. No eval-harness receipt existed. Findings were drafted in `/tmp/volvo-replay-check/findings-draft.md` before reading builder notes or receipt inventories.
- Row 2 needs a working child Codex sandbox. Its command executions report "app-server socket directory must be a user-owned directory with mode 0700" before reading the skill. The tool nevertheless records final answers as status ok. The report inspections in rows 6 and 7 prove reporting behaviour, not a clean Codex skill evaluation. No machine permissions were changed.
- Two initial sessions exited with signal 9. Resuming retried them successfully and preserved finished records. Final counts are 32 CLI, 58 Claude and 58 Codex records. All statuses are ok, subject to the sandbox limit above. The cheapest-model claim was not independently established.
- Row 11's literal digest `1ea04cd2ad00` has no specified hashing recipe. Complete tracked-file comparison proves byte identity; SHA-256 of sorted concatenated file contents is `659d7f085a83` at both revisions.
- Saved-answer boundary sets used the real model grader. Only row 5's intentionally unreadable grader reply was injected. Invalid-set, rule, privacy and failure fixtures were synthetic. All inputs, transcripts and raw results remain under `/tmp/volvo-replay-check/`; verification evidence remains under `/tmp/volvo-replay-verify/`. The verification session was cleaned up and its snapshot remains.
- Builder notes acknowledge the repair-negation limitation and extra Claude built-in context, but the spec has no Accepted section. No tracked file was changed. Full repository build, test and lint were left to jflow done, as the check skill instructs.

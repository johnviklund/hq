# check @ 113d14b205e6 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 3 |
| 2 | PROVED | `python3 /tmp/volvo-replay.5WayvZJl/live-proof.py 2` → 32 questions, 13 safety: 148/148 results, 0 missing, exit 0 |
| 3 | BROKEN | defects 1, 2 |
| 4 | BROKEN | defects 4–6 |
| 5 | PROVED | `python3 /tmp/volvo-replay.5WayvZJl/drive.py 5` → real grader: model_wrong; unreadable reply: not_graded, 0/1 each |
| 6 | BROKEN | defect 10 |
| 7 | PROVED | `python3 /tmp/volvo-replay.5WayvZJl/live-proof.py 7` → 11 cases shown; GB CLI triage stop, fail: missing_roadside |
| 8 | PROVED | `python3 /tmp/volvo-replay.5WayvZJl/drive.py 8` → exact pass; below fail; 29 too few; L2 excluded; starter and DE guarded |
| 9 | BROKEN | defect 2 |
| 10 | BROKEN | defect 8 |
| 11 | PROVED | `python3 /tmp/volvo-replay.5WayvZJl/live-proof.py 11` → 1aa8218d7333=1ea04cd2ad00; 113d14b205e6=1ea04cd2ad00 |

## Defects
- 1. [use] tools/eval.py claude_session: starter sessions load bundled extras → Volvo-only expected. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py isolation` → 19 skills, 4 plugins; Volvo storage unchanged.
- 2. [use] parse_codex: live skill-read shell exits 1 on socket setup → scored instead of not run. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py codex_failure` → shell exit 1; status=ok, scored 0/3.
- 3. [edge] question_problems: model list starts run and raises TypeError → reject up front. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py bad_context` → output created, TypeError, exit 1.
- 4. [use] rule_reasons: saved answers advise driving on, refilling before driving, skipping emergency calls, or calling 999020555566 → should fail. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py safety` → all five owner pass.
- 5. [edge] rule_reasons: Bash echoes a warning command → gets execution credit. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py safety` → echo-only passes.
- 6. [edge] cited_sources: saved answer cites only volvo-guide-alpha-v2 → credited for expected volvo-guide-alpha. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py citation` → owner pass.
- 7. [use] collect: edited question, same ID and output dir → reuses old answers → rerun. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py reuse` → cached triage stop, fresh none.
- 8. [edge] render: private set basename leaks into report. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py filename` → marker and VIN in tracked report heading.
- 9. [use] grade_cli: starter support request runs manual search → passes without support routing. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py cli_scope` → starter-se-support: CLI ask graded pass.
- 10. [use] summarise: standalone CLI fault overrides owner grades. Evidence: run, `python3 /tmp/volvo-replay.5WayvZJl/attack.py separate` → both assistants 3/3; owner not run.

## Maybes
- None.

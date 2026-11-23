# check-3 @ 3fe2113818d20e4b2604b8b9cdef8bfa35faa28c · gpt-6.2-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/engine-split/drive.py 1` → hq 0.1.0. Work and personal contain declarative files and both check all runs exit 0. |
| 2 | PROVED | `python3 .jflow/engine-split/drive.py 2` → 0 matches in 16 wheel files and 21 installed files. |
| 3 | PROVED | `python3 .jflow/engine-split/drive.py 3` → Copilot CLI, human gate, both services false, no rubrics or workflow, TEAM.md absent, 0 scan matches. |
| 4 | PROVED | `python3 .jflow/engine-split/drive.py 4` → Claude, Codex and Antigravity, human gate, both services true, rubrics present, 0 scan matches. |
| 5 | PROVED | `python3 .jflow/engine-split/drive.py 5` → Exit 1 with non-empty directory error. Only keep.txt remains, unchanged. |
| 6 | PROVED | `python3 .jflow/engine-split/drive.py 6` → Both commands report no hq instance found and print no data. |
| 7 | PROVED | `python3 .jflow/engine-split/drive.py 7` → Work approves and maps Needs Human. This repo and explicit flags approve and map Needs John. |
| 8 | PROVED | `python3 .jflow/engine-split/drive.py 8` → Invalid kind names hq.yml and exits 1. Restored work instance with demo project exits 0. |
| 9 | PROVED | `python3 .jflow/engine-split/drive.py 9` → All four commands exit 0. Both personal projects appear and route ui returns ui JSON. |

## Defects
- 1. [use] `cli/hq.py` `cmd_brain`. Run `brain --brain <work-brain> index` with a personal checkout in `HQ_CODE_DIRS`. The work database indexes that checkout. Require explicit code paths in work instances. Evidence: run, `python3 .jflow/engine-split/drive.py brain_code_dirs` → Work brain contains personal-code/fixture.py from inherited $HQ_CODE_DIRS.
- 2. [edge] `cli/hq.py` `find_brain`. A typo changes `kind: work` to `kind: works`. `brain index` writes work docs to the inherited personal database. Reject the invalid kind before selecting a database. Evidence: run, `python3 .jflow/engine-split/drive.py brain_bad_kind` → With kind: works, brain index copies the work decision into $HQ_BRAIN.
- 3. [edge] `cli/hq.py` `load_routing`. Save `{}` as `routing.yml` in a starter. `check all` passes, then `route --list` crashes. Report missing routing sections during validation. Evidence: run, `python3 .jflow/engine-split/drive.py routing_empty_map` → all check passed. route --list: KeyError: 'task_types'

## Maybes
- none

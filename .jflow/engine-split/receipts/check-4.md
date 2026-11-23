# check-4 @ c21ede1d7b86e6350daea61b6a1df4cde31f97e2 · gpt-6.2-sol high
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
- 1. [use] `cli/hq.py` `cmd_brain`. Search an existing work index built with inherited `HQ_CODE_DIRS`. Ordinary search still returns personal code. Work search should invalidate the old index before showing hits. Evidence: run, `python3 .jflow/engine-split/drive.py brain_cached_code` → Personal code hits after upgrade: 1 on search, 0 after --reindex.
- 2. [edge] `cli/hq.py` `cmd_brain`. Mistype `--root` from a work checkout with `HQ_BRAIN` set. `brain add` saves the work note in the personal checkout. An invalid explicit root should fail before writing. Evidence: run, `python3 .jflow/engine-split/drive.py brain_bad_root` → Invalid --root exits 0. Work notes written into $HQ_BRAIN: 1.
- 3. [edge] `cli/hq.py` `load_routing`. Set `task_types: {}` in a legacy checkout with valid agents and no task routes. Both `check all` and `route --list` now fail. An empty task map should still validate and list zero routes. Evidence: run, `python3 .jflow/engine-split/drive.py routing_no_types` → route --list: previous exit 0, current exit 1.

## Maybes
- none

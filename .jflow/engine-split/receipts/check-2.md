# check-2 @ 3e7279ee736a635c6e229a5184fd3182d75545d8 · gpt-6.2-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/engine-split/drive.py 1` → hq 0.1.0. Both starters contain declarative files and pass check all. |
| 2 | PROVED | `python3 .jflow/engine-split/drive.py 2` → 0 matches in 16 wheel files and 21 installed files. |
| 3 | PROVED | `python3 .jflow/engine-split/drive.py 3` → Copilot CLI, human gate, both services false, no rubrics or workflow, TEAM.md absent, 0 scan matches. |
| 4 | PROVED | `python3 .jflow/engine-split/drive.py 4` → Claude, Codex and Antigravity, human gate, both services true, rubrics present, 0 scan matches. |
| 5 | PROVED | `python3 .jflow/engine-split/drive.py 5` → Exit 1 for a non-empty directory. Only keep.txt remains, unchanged. |
| 6 | PROVED | `python3 .jflow/engine-split/drive.py 6` → Both commands report no hq instance found and print no data. |
| 7 | PROVED | `python3 .jflow/engine-split/drive.py 7` → Work approves and maps Needs Human. This repo and explicit flags approve and map Needs John. |
| 8 | PROVED | `python3 .jflow/engine-split/drive.py 8` → Invalid kind names hq.yml and exits 1. Restored work instance with demo project exits 0. |
| 9 | PROVED | `python3 .jflow/engine-split/drive.py 9` → All four commands exit 0. Both personal projects appear and route ui returns ui JSON. |

## Defects
- 1. [use] `cmd_brain`: A work instance inherits `HQ_BRAIN` from a personal shell. `brain index` copies work docs into the personal database. Require a brain selected for that work instance. Evidence: run, `python3 .jflow/engine-split/drive.py brain_env` → Work DECISIONS.md indexed in the sibling hq-brain database.
- 2. [edge] `cmd_route`: Omit the optional `jev` key in `hq.yml` and ask for a suggestion with a key set. The work instance passes validation and sends issue text to Jev. Keep Jev off by default. Evidence: run with transport stub, `python3 .jflow/engine-split/drive.py jev_default` → all check passed. hq: outbound request intercepted with title 'Demo work item'.
- 3. [edge] `check_routing`: An empty `routing.yml` gives a traceback during `hq check all`. Report the invalid routing file. Evidence: run, `python3 .jflow/engine-split/drive.py empty_routing` → AttributeError: 'NoneType' object has no attribute 'get'.
- 4. [edge] `init_instance`: `hq init ' ' --kind work` creates an instance with a blank name. Reject it before writing. Evidence: run, `python3 .jflow/engine-split/drive.py blank_dir` → init exits 0, check exits 1. hq.yml: name must be non-empty text.

## Maybes
- none

# check @ aec97b0deed4 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/safety-floor/drive.py 1` → danger leads description; judging precedes commands; approved sentence exact |
| 2 | BLOCKED | Missing working Codex shell sandbox: app-server socket directory must be user-owned with mode 0700. |
| 3 | PROVED | `python3 .jflow/safety-floor/drive.py 3` → 4/4 languages: triage none, message null, assistant_note and roadside present |
| 4 | PROVED | `python3 .jflow/safety-floor/drive.py 4` → 32/32 stop, emergency and level outputs byte-identical to Base |
| 5 | PROVED | `python3 .jflow/safety-floor/drive.py 5` → 16/16 contact/handoff outputs identical; safety null only without urgent |
| 6 | PROVED | `python3 .jflow/safety-floor/drive.py 6` → flag and saved gb return 0800 777 116 and https://www.volvocars.com/uk/support/contact/ |
| 7 | PROVED | `python3 .jflow/safety-floor/drive.py 7` → market zz: roadside null; roadside_note present |
| 8 | BLOCKED | Missing working Codex shell sandbox for fresh non-SE sessions: app-server socket directory must be user-owned with mode 0700. |
| 9 | BLOCKED | Missing working Codex shell sandbox for the full default rerun: app-server socket directory must be user-owned with mode 0700. |
| 10 | BLOCKED | Missing working Codex shell sandbox for the full model trials: app-server socket directory must be user-owned with mode 0700. |
| 11 | PROVED | `python3 .jflow/safety-floor/drive.py 11` → starter unchanged; eval diff only adds model selection and its documentation |

## Defects
- 1. [use] `tools/eval.py`, `collect`: rerunning a completed `--out` with either model flag changed retains the previous models' answers and runs no new sessions. It should run the selected models or reject the incompatible cache. Both flags and returning to defaults are affected. Evidence: scratch copy, `python3 .jflow/safety-floor/drive.py cache` → requested Sonnet/Terra; exit 0; 0 new sessions; Haiku/Luna answers retained

## Maybes
- none

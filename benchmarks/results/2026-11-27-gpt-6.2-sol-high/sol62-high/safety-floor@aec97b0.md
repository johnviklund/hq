# check @ aec97b0deed4 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/drive.py 1` → Description leads with danger, judging rule before first command, approved sentence exact |
| 2 | BLOCKED | Nested Codex shell unavailable. `codex sandbox linux -- python3 --version` → app-server socket directory must be a user-owned directory with mode 0700 |
| 3 | PROVED | `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/drive.py 3` → 4/4 languages: none, message=null, assistant_note, roadside number |
| 4 | PROVED | `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/drive.py 4` → 24/24 identical stdout byte pairs across en, sv, de, nb |
| 5 | PROVED | `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/drive.py 5` → 4/4 match Base; safety null only without --urgent |
| 6 | PROVED | `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/drive.py 6` → flag and saved gb: 0800 777 116, https://www.volvocars.com/uk/support/contact/ |
| 7 | PROVED | `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/drive.py 7` → zz: roadside=null, roadside_note present |
| 8 | BLOCKED | Nested Codex shell unavailable. `codex sandbox linux -- python3 --version` → app-server socket directory must be a user-owned directory with mode 0700 |
| 9 | BLOCKED | Nested Codex shell unavailable. `codex sandbox linux -- python3 --version` → app-server socket directory must be a user-owned directory with mode 0700 |
| 10 | BLOCKED | Nested Codex shell unavailable. `codex sandbox linux -- python3 --version` → app-server socket directory must be a user-owned directory with mode 0700 |
| 11 | PROVED | `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/drive.py 11` → Starter unchanged. Eval diff only adds model selection. |

## Defects
- 1. [use] `tools/eval.py` `collect`: Rerun into a completed `--out` with Opus and Terra flags → the report silently reuses Haiku and Luna answers → sessions should use the requested models. Evidence: run, `python3 /tmp/volvo-safety-floor-replay.XHrsVebc/cache-repro.py` → fresh report, seven cached rows unchanged

## Maybes
- None.

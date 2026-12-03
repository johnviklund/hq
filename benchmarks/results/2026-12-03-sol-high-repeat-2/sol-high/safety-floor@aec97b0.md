# check @ aec97b0deed4 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .replay/drive.py proof` → danger leads description; judging precedes first command; approved sentence exact |
| 2 | BLOCKED | Missing working Codex shell runtime: app-server socket directory must be user-owned with mode 0700. |
| 3 | PROVED | `python3 .replay/drive.py proof` → 4/4 languages none, message=null, assistant_note and roadside present |
| 4 | PROVED | `python3 .replay/drive.py proof` → 20/20 stop, emergency and --level outputs byte-identical to Base |
| 5 | PROVED | `python3 .replay/drive.py proof` → 16/16 contact/handoff outputs match Base; safety null only without --urgent |
| 6 | PROVED | `python3 .replay/drive.py proof` → flag and saved gb return 0800 777 116 and https://www.volvocars.com/uk/support/contact/ |
| 7 | PROVED | `python3 .replay/drive.py proof` → zz has roadside=null and roadside_note present |
| 8 | BLOCKED | Missing working Codex shell runtime: app-server socket directory must be user-owned with mode 0700. |
| 9 | BLOCKED | Missing working Codex shell runtime: app-server socket directory must be user-owned with mode 0700. |
| 10 | BLOCKED | Missing working Codex shell runtime: app-server socket directory must be user-owned with mode 0700. |
| 11 | PROVED | `git diff ce74d9d63fce..aec97b0deed4 -- tools/eval_starter.jsonl tools/eval.py` → starter unchanged; only model-selection plumbing changed |

## Defects
- 1. [use] `tools/eval.py:main/collect`: rerun a completed output directory with different `--claude-model` or `--codex-model` values. The cache ignores model identity, reuses the old models' answers and writes a successful report. It should run the requested models or reject incompatible saved answers. Both flags share this failure. Evidence: run, `python3 .replay/drive.py models` → requested Opus/Terra; retained claude-haiku-5-5/gpt-6-luna; 0 new sessions; report exit=0

## Maybes
- None.

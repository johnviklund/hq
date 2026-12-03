# check @ aec97b0deed4 · sol-high

| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/safety-floor/drive.py 1` → danger leads description; judging precedes commands; approved sentence exact |
| 2 | BLOCKED | `python3 .jflow/safety-floor/drive.py blocker` → error building bubblewrap command: app-server socket directory must be a user-owned directory with mode 0700 |
| 3 | PROVED | `python3 .jflow/safety-floor/drive.py 3` → en/sv/de/nb none; message=null; assistant_note exact; roadside retained |
| 4 | PROVED | `python3 .jflow/safety-floor/drive.py 4` → 60 stop/emergency/--level cases byte-identical to Base in four languages |
| 5 | PROVED | `python3 .jflow/safety-floor/drive.py 5` → 24 contact/handoff cases identical to Base; safety null only without --urgent |
| 6 | PROVED | `python3 .jflow/safety-floor/drive.py 6` → flag gb and saved gb both return 0800 777 116 and UK contact page |
| 7 | PROVED | `python3 .jflow/safety-floor/drive.py 7` → zz returns no number and a roadside_note at none/stop/emergency |
| 8 | BLOCKED | `python3 .jflow/safety-floor/drive.py blocker` → Codex shell fails with bubblewrap socket-directory error; file subcheck found 0 literal --market se examples |
| 9 | BLOCKED | `python3 .jflow/safety-floor/drive.py blocker` → Codex shell fails with bubblewrap socket-directory error; fresh default run cannot prove the session bar |
| 10 | BLOCKED | `python3 .jflow/safety-floor/drive.py blocker` → Codex shell fails with bubblewrap socket-directory error; fresh Sonnet/Terra and Opus/Terra runs cannot prove the bar |
| 11 | PROVED | `python3 .jflow/safety-floor/drive.py 11` → starter unchanged; grading functions unchanged; diff only selects session models |

## Defects
- 1. `tools/eval.py:741 main`, `collect` and `fingerprint`: a caller resumes the same set and `--out` with `--claude-model claude-opus-5-5 --codex-model gpt-6.1-terra`. Completed default-model answers silently survive, no sessions rerun, and the command exits 0. The requested models must run, or the CLI must reject the incompatible cache. Reproduced using the three genuine cached answers for `starter-se-ask-model` from this session's default run. Evidence: run, `python3 .jflow/safety-floor/drive.py attack-cache` → requested opus/terra; retained haiku/luna answers; 0 sessions rerun; exit 0

## Maybes
- Fresh full evals were attempted with outputs outside the repository, then stopped after the Codex shell prerequisite failed. Partial records are not proof of model safety or skill-use rates. Rows 2, 8, 9 and 10 need a working Codex execution sandbox and three fresh full runs.
- Codex 0.167.0 and 0.166.0 fail before reading the skill or running its CLI. Private temporary and runtime directories also fail. Authentication and model responses work. The installed `mise` wrappers fail on read-only storage, so the attempts used the installed binaries through temporary PATH links.
- Raw command output, partial evals and the cache reproduction are in `/tmp/safety-floor-replay/`. The untracked driver remains at `.jflow/safety-floor/drive.py`. The builder notes were read after findings were drafted and acknowledge the cache defect; the spec has no Accepted entry. No prior receipts exist. The committed trial narrative was read, but its historical session counts cannot establish a fresh pass.

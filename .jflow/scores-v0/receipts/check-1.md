# check-1 @ 40d044d · Opus 5.5 · high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `hq scores ~/j-skills ~/j-skills-evals ~/oma-space-launch ~/Work/my-volvo-cars` → 7 done rows match each done summary on all 8 columns; jflow-config and model-grader open with seats, empty numbers |
| 2 | PROVED | same run vs hand count from the 9 run.jsonl files → builder opus 4/4/1, sol 3/3/0; checker opus 3/3/0/0.25/0.667, sol 4/4/1/0.333/0: all match |
| 3 | PROVED | same run → one `builder claude-opus-5.5 high` row with 4 runs, including skill-trigger, recorded as `claude-opus-5-5` |
| 4 | PROVED | `python3 .jflow/scores-v0/drive.py row4` → with `--since 2026-11-01`: runs b, c, d, "Median sessions: 4"; without: 4 runs, "Median sessions: 3.5" |
| 5 | PROVED | 4 paths in `.hq/scores-repos.txt`, `hq scores` → `diff row1.txt row5.txt` empty; `hq scores ~/oma-space-launch` → only v13-cleanup and v13-watch-status |
| 6 | PROVED | `hq scores ~/Work/my-volvo-cars \| tail -1` → "Skipped 4 runs with no run.jsonl" |
| 7 | PROVED | `python3 .jflow/scores-v0/drive.py row7` → "warning: …/missing-repo: repo is missing…", "warning: …/bad/.jflow/noisy/run.jsonl:2: Expecting property name…"; tables match the clean repo; exit 0 |
| 8 | PROVED | `git status --porcelain` in 5 repos and `ls -la .hq` before row 1 and after row 5, list file removed → `diff before.txt after.txt` empty |
| 9 | PROVED | `git diff --numstat dfeb793 -- cli/` → "120 0 cli/hq.py" |
| 10 | PROVED | `python3 cli/hq.py route ui` → exit 0; `python3 cli/hq.py scorecard --help` → exit 0 |

## Defects
- 1. cli/hq.py `cmd_scores`: the same repo given twice in different spellings, e.g. `hq scores ~/oma-space-launch ~/oma-space-launch/` or both in `.hq/scores-repos.txt` → `dict.fromkeys` dedupes raw strings, so every run counts twice and seat runs double → resolve paths before deduping. Evidence: run, `hq scores ~/oma-space-launch ~/oma-space-launch/` → "builder gpt-6.1-sol high 4", should be 2

## Maybes
- An empty `run.jsonl` makes the run vanish with no warning and no skip count. jflow writes the file at spec, so this may never happen.
- `--since` compares the UTC date in `at`. A run specced at 00:30 CET on 14 Nov counts as 13 Nov.
- The footer prints the raw median, such as "Median sessions: 4.0", while table cells print "4". Clean share prints "0.6666666666666666".
- The seat table footer repeats the run table's overall median rather than one per seat. The spec's "each table ends with the median sessions over its finished runs" reads either way.
- Relative paths in `.hq/scores-repos.txt` resolve against the current folder, not the hq root.

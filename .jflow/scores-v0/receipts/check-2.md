# check-2 @ 3810e3d · Opus 5.5 · high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 cli/hq.py scores ~/j-skills ~/j-skills-evals ~/oma-space-launch ~/Work/my-volvo-cars` → 7 done rows match each done summary on all 8 columns; jflow-config and model-grader open with seats, empty numbers |
| 2 | PROVED | same run vs hand count from the 9 run.jsonl files, danger-scope builder from its done line → builder opus 4/4/1, sol 3/3/0; checker opus 3/3/0/0.25/0.667, sol 4/4/1/0.333/0: all match |
| 3 | PROVED | same run → one `builder claude-opus-5.5 high` row with 4 runs, including skill-trigger, recorded as `claude-opus-5-5` |
| 4 | PROVED | `python3 .jflow/scores-v0/drive.py row4` → with `--since 2026-11-01`: runs b, c, d, "Median sessions: 4"; without: 4 runs, "Median sessions: 3.5" |
| 5 | PROVED | 4 paths in `.hq/scores-repos.txt`, `python3 cli/hq.py scores` → `diff row1.txt row5.txt` empty; `scores ~/oma-space-launch` → only v13-cleanup and v13-watch-status |
| 6 | PROVED | `python3 cli/hq.py scores ~/Work/my-volvo-cars \| tail -1` → "Skipped 4 runs with no run.jsonl" |
| 7 | PROVED | `python3 .jflow/scores-v0/drive.py row7` → "warning: …/missing-repo: repo is missing…", "warning: …/bad/.jflow/noisy/run.jsonl:2: Expecting property name…"; tables match clean repo; exit 0 |
| 8 | PROVED | git status in 5 repos, `ls -la .hq` and `find .jflow -newer` before and after a scores run → `diff b2.txt a2.txt` empty |
| 9 | PROVED | `git diff --numstat dfeb793 -- cli/` → "125 0 cli/hq.py" |
| 10 | PROVED | `python3 cli/hq.py route ui` → exit 0; `python3 cli/hq.py scorecard --help` → exit 0 |

## Defects

## Maybes
- Check-1 defect 1 is fixed. `scores ~/oma-space-launch <symlink to it>`, `oma-space-launch ~/oma-space-launch/` from home, and a symlink loop plus a real repo each count the runs once, with a warning for the loop.
- The first row 8 snapshot showed a new `~/j-skills/.jflow/jflow-config/drive.py`. A separate jflow-config check wrote it at 19:55:20. `cmd_scores` has no write call, and a tighter rerun showed no change.
- Check-1 maybes still stand: footer "Median sessions: 4.0" next to cells "4", clean share "0.6666666666666666", `--since` uses the UTC date, relative list paths resolve against the current folder, an empty run.jsonl vanishes uncounted.
- A repo given through a symlink shows the target's folder name in the Repo column, because the path is resolved first.

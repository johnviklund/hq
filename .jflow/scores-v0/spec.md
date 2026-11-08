# scores-v0
Status: ready
Base: dfeb793

## Problem
The trial verdict on 14 Nov needs session counts and check results per run and per seat. Today
those numbers sit in 9 `run.jsonl` files across 4 repos, and the human adds them up by hand.
Roadmap item 0.9.

## Goals
1. `hq scores [REPO...]` prints a per-run table: repo, slug, done or open, builder seat, checker
   seat, sessions, checks, fix rounds, defects, first check clean, hours, net code, tests. Finished
   runs take their numbers from the `done` line's summary. Open runs show seats and empty numbers.
2. A per-seat table: role (builder or checker) plus model plus effort. Each row shows finished
   runs, median sessions and median fix rounds. Checker rows add defects per check and the share of
   runs whose first check was clean.
3. Model ids that differ only in dots and dashes count as one model.
4. `--since DATE` keeps runs whose spec line, or first line when there is no spec line, is on or
   after DATE. Each table ends with the median sessions over its finished runs.
5. With no REPO arguments, the repo list comes from `.hq/scores-repos.txt`, one path per line.
6. Runs with no `run.jsonl` are left out, and one line says how many were skipped.
7. A missing repo or an unreadable line prints a warning naming the file and line. The tables still
   print. Unknown keys and steps are ignored.

## Non-goals
- No database, no `--json`, no judge scores, no `scores/` folder: 3.1 adds those.
- No recomputing from git or receipts, and no verdict logic or bar of 4.
- No changes to `jflow.py` or the `run.jsonl` format.
- No committed repo list.

## Constraints
- Must not break: the other `hq` commands.
- Ask first: a new dependency.
- Gate: none. The command only reads.
- Budget: about 100 lines of code.

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | Goal 1, numbers match the record | CLI on the 4 real repos | `hq scores ~/j-skills ~/j-skills-evals ~/oma-space-launch ~/Work/my-volvo-cars`, compared with each `done` line's summary | 6 finished rows match their summary on every column; 2 open rows, jflow-config and model-grader, show seats and empty numbers | new | red |
| 2 | Goal 2, seat numbers right | CLI on the 4 real repos | per-seat table compared with a count the checker makes by hand from the files | every row's runs, medians, defects per check and clean share match | new | red |
| 3 | Goal 3, Opus spellings merge | same run | builder rows | `claude-opus-5-5` (skill-trigger) and `claude-opus-5.5` runs share one builder row | new | red |
| 4 | Goal 4, median and `--since` | CLI on a temp repo with 4 finished runs of 2, 3, 4, 6 sessions, one before the date | `hq scores --since <date> <tmp>` | 3 runs listed, median sessions 4; without `--since`, 4 runs and median 3.5 | new | red |
| 5 | Goal 5, list file | CLI, no arguments | write the 4 paths to `.hq/scores-repos.txt`, run `hq scores`; then pass one repo as an argument | same tables as row 1; with the argument, only that repo's runs | new | red |
| 6 | Goal 6, skipped runs | CLI on my-volvo-cars | `hq scores ~/Work/my-volvo-cars` | a line saying 5 runs were skipped for having no `run.jsonl` | new | red |
| 7 | Goal 7, bad input does not stop it | CLI on a temp repo | one missing repo path, one run with a garbage line, one run with a `decision` step and an unknown key | warnings name the path and the file with its line number; the good runs print with the same numbers as without the bad parts; exit 0 | new | red |
| 8 | Read-only | the 4 repos and hq | `git status --porcelain` and a file listing of `.hq/` before and after rows 1 and 5 | no change in any repo, no new file | new | red |
| 9 | Within budget | git | `git diff --numstat dfeb793 -- cli/` | at most 150 net lines added | new | red |
| 10 | Other commands still work | CLI | `python3 cli/hq.py route ui` and `scorecard --help` | both exit 0 | keep | green |

## Human checks
- Read the per-seat table and say whether it answers the trial question. Not proof.

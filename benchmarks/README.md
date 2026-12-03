# benchmarks

A replay benchmark for jflow's `check` seat. It runs a candidate checker again on 19 past runs whose
defects are known, counts how many of those defects it finds, and gates every change of the check
seat on the result. Moved here from the private `j-skills-evals/replay/` folder (DECISIONS.md,
2026-11-27).

| File | Holds |
|---|---|
| `seed.jsonl` | 39 lines in 19 groups: 36 known defects and 3 clean runs |
| `check_seed.py` | the seed validator |
| `replay.py` | the replay runner |
| `incumbent.json` | the result every candidate is compared with |
| `results/<date>-<label>/` | one replay run: `run.json`, then per arm a receipt (`.md`), a grade (`.json`) and a cost ledger (`.usage.jsonl`) for each group |

`results/2026-11-08/` is the incumbent: `openai:gpt-6.1-sol:high` found 17 of 36 defects with 0
false alarms on the 3 clean runs. That run recorded no tokens or minutes, so the incumbent's check
cost is unknown.

## The gate

`hq check all` runs the gate, and CI runs `hq check all` on every push. It gates the primary check
seat, `seats.check` in `.jflow/config.json`. That seat needs a result in `results/` for the same
vendor, model and effort. A seat that names no vendor needs only its model and effort to match.
A result passes when all of these hold:

1. All 19 groups have a receipt and a complete grade, with both `found` and `extras`.
2. The 3 clean runs have 0 false alarms.
3. It finds at least as many of the 36 defects as the incumbent, or exactly 1 fewer while cutting
   check minutes or check tokens by at least 30 percent. The 1-defect trade-off needs the
   incumbent's cost, so it is off while that cost is unknown.

Fallback seats are not gated. An instance without `benchmarks/`, such as a work instance, has no
gate and holds no benchmark data. `hq benchmark results/<folder>` prints one result's verdict
against the incumbent; `--baseline FOLDER` compares it with another result instead.

To change the check seat, run the full replay on the new seat, commit its result folder, then change
the seat. A seed change needs a new incumbent measured on the new seed: `incumbent.json` names the seed by
its `seed_sha256`, and until both change together the gate fails.
When the new seat finds at least as many defects as the incumbent, point `incumbent.json`
at its result, so later candidates meet the new bar and the cost is known.

## Changing `check.md` in j-skills

An edit to jflow's `check.md` changes every checker, and j-skills has no CI for it. So the rule is
manual: before such an edit merges, run the full replay on the current check seat with the edited
file, `--check-md path/to/edited/check.md`, commit the result here, and run `hq benchmark` on it.
Merge the edit only when it passes.

## Running the replay

```sh
python3 benchmarks/replay.py --quick --arm new=openai:gpt-6.2-sol:high --label first-pass
python3 benchmarks/replay.py --arm new=openai:gpt-6.2-sol:high --label gpt-6.2-sol-high
```

`--quick` runs 4 fixed groups, one of each kind, as a cheap first pass; leave it out for all 19.
The full run takes about 50 check minutes and 3 judge minutes. `--arm name=vendor:model:effort`
adds an arm, with vendor `openai` (codex) or `anthropic` (claude). Each check clones the source repo
at the group's `found_at` and runs one fresh checker that follows jflow's `check.md`. A fixed judge,
Opus 5.5 · high, then marks which seed defects each receipt names.

Output goes to `results/<date>-<label>/`. The same label again resumes: it keeps the groups and the
`check.md` the run started with, keeps every receipt, and checks again only the groups whose receipt
is missing. A run with another `check.md`, or a folder that recorded none, needs a new label. `summary.md` shows tokens and minutes for the
checks and the judge apart, and `unknown` where a CLI reported no usage. `--dry-run` prints the
groups and commands, and `--score-only --label L` prints a folder's summary.

`--rejudge SRC --label L` copies the receipts in result folder `SRC` into a new folder and grades
them again. It runs only the judge, starts no checker and leaves `SRC` as it is. It refuses an
output folder that is `SRC` and a `SRC` that lacks any receipt.

## Comparing two runs

`hq benchmark A --compare` compares result folder `A` with the incumbent's result, defect by defect.
`--baseline B` compares it with another folder instead, and `--arm` and `--baseline-arm` name an arm
in a folder that holds more than one. It prints each run's defects found and its false alarms on
the clean runs, how many seed defects both runs, one run or neither found, the flips and their rate,
and then the bucket of every seed defect. A flip is a defect that only one of the two runs found. It
gives no verdict, and it stops with the group's name when either run has a group without a receipt
or without a complete grade, so a gap never counts as a miss.

## The seed

`python3 benchmarks/check_seed.py` checks the fields, the commits, the answer key at `found_at`,
the jflow receipt headers, the clean lines and that no work data entered. It rejects any line from a
repo outside the seed's three personal repos, so no work repo enters. It looks for the source repos in the home folder's `Work` folder, then in the home folder,
or in `--work DIR`; `--seed FILE` checks another seed file.

The seed holds every P0 to P2 defect from the jflow runs in my-volvo-cars, j-skills and
oma-space-launch, and from the `workflow` reviews in my-volvo-cars, up to 2026-11-08. Each finished
run with no defect has one `clean` line, so a replay can count false alarms. Work repos stay out.

| Field | Holds |
|---|---|
| `id` | `<run>-<n>`, or `<run>-clean` |
| `repo` | GitHub `owner/name` |
| `run` | the run folder name under `.jflow/` or `.workflow/` |
| `source` | `jflow` or `workflow-review` |
| `base` | the run's `Base:` commit |
| `found_at` | the commit the receipt or review cycle read, or for an escaped defect the commit tested |
| `found_by` | the receipt or review cycle, then model and effort; `escaped:` and who found it after done |
| `kind` | `static` when code or local runs show it, `live` when it needs a live service or a model session, `clean` |
| `where` | file and function, or the Proof row |
| `defect` | the input and what goes wrong, readable without the receipt |
| `cleared_at` | the commit a later check or review read with the defect gone, or the fix commit when no check followed; `null` while open |

A `clean` line has `null` in `where`, `defect` and `cleared_at`. Its `found_at` is the last check
or review with no defect. Shas are 12 characters and sit on each repo's `origin/main`.

## Limits

One run per seat and group, so every number is small: on 2026-11-08 one run found about half of
what had ever been found. The replay uses today's `check.md` and `verify-*` skills, not the
versions at each `found_at`. The 15 workflow-review lines come from reviews against a plan; each
checker gets the same instruction to treat the plan's acceptance section as Proof rows.

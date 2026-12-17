# benchmarks

A replay benchmark for jflow's `check` seat. It runs a candidate checker again on 19 past runs whose
defects are known, counts how many of those defects it finds, and gates every change of the check
seat on the result. Moved here from the private `j-skills-evals/replay/` folder (DECISIONS.md,
2026-11-27).

The separate offline supervision replay benchmark lives in [supervision/README.md](supervision/README.md). It does not change `hq check benchmarks` or the check-seat gate below.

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
2. The 3 clean runs have at most 2 false alarms between them.
3. It finds at most 5 fewer of the 36 defects than the incumbent, and at least 1 when the
   incumbent found any.

The gate is coarse on purpose, because one replay is noisy. Two fresh runs of the incumbent seat
found 19 and 12 defects, and one of them raised 1 false alarm (see *Run-to-run noise* below). So the
gate blocks only clear regressions and false-alarm spikes, on one full replay per candidate, which
takes about 150 check minutes. There is no cost trade-off: `hq benchmark` still prints check minutes
and tokens, but they do not change the verdict.

Fallback seats are not gated. An instance without `benchmarks/`, such as a work instance, has no
gate and holds no benchmark data. `hq benchmark results/<folder>` prints one result's verdict
against the incumbent; `--baseline FOLDER` compares it with another result instead.

To change the check seat, run the full replay on the new seat, commit its result folder, then change
the seat. A seed change needs a new incumbent measured on the new seed: `incumbent.json` names the seed by
its `seed_sha256`, and until both change together the gate fails.
When the new seat finds at least as many defects as the incumbent, point `incumbent.json`
at its result, so later candidates meet the new bar and the cost is known.

## Changing `check.md` in j-skills

An edit to jflow's `check.md` can change every checker, and j-skills has no CI for it. So the rule is
manual, and it covers only edits that change how a checker behaves: its checking steps, its verdict
rules, what counts as a defect, or what a checker reads. Before such an edit merges, run the full
replay on the current check seat with the edited file, `--check-md path/to/edited/check.md`, commit
the result here, and run `hq benchmark` on it. Merge the edit only when it passes. An edit that
changes only wording, layout or links needs no replay.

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

The private source uses the alias `private/vehicle-app`. Maintainers with access can link
the checkout at `.hq/vehicle-app` in the factory root. Git ignores that folder.
The privacy cleanup updated this alias and the J Skills commit references, including the
corresponding result filenames and seed checksum. It preserved all 39 cases, expected
findings, grades, and measurements. The original seed checksum was
`dd36f52d723d2fd9cf2d614c338394db5547e89d75aec602c398f1904f950866`.

`python3 benchmarks/check_seed.py` checks the fields, the commits, the answer key at `found_at`,
the jflow receipt headers, the clean lines and that no work data entered. It rejects any line from a
repo outside the seed's three personal repos, so no work repo enters. It looks for the source repos in the home folder's `Work` folder, then in the home folder,
or in `--work DIR`; `--seed FILE` checks another seed file.

The seed holds every P0 to P2 defect from the jflow runs in vehicle-app, j-skills and
oma-space-launch, and from the `workflow` reviews in vehicle-app, up to 2026-11-08. Each finished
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

## Noise floor, 2026-12-03

Issue #168 measured how much one replay of the unchanged incumbent seat, `openai:gpt-6.1-sol:high`,
moves from run to run. Three new folders hold the measurement:

| Folder | What it is | Found | False alarms on clean runs | Check minutes | Check tokens |
|---|---|---|---|---|---|
| `2026-11-08` | the incumbent's run | 17/36 | 0 | unknown | unknown |
| `2026-12-03-sol-high-rejudge` | the 2026-11-08 receipts graded again by the judge, with no checker | 17/36 | 0 | none run | none run |
| `2026-12-03-sol-high-repeat-1` | a fresh full replay | 19/36 | 0 | 143.9 | unknown |
| `2026-12-03-sol-high-repeat-2` | a fresh full replay | 12/36 | 1 | 159.1 | 28,272,841 |

Both repeats ran today's `check.md`, SHA-256 `6fdc782b1d16…`, on the unchanged seed. In repeat-1,
the first checker session for `safety-triage@22e6160` was killed after 3.2 minutes and left no
token count, so its token total is unknown. Its minutes include that session. The rerun of the group
used 1,160,337 tokens.

`hq benchmark A --compare --baseline B` gives these flips, the defects that only one of the two runs found:

| A against B | Both | Only A | Only B | Neither | Flips |
|---|---|---|---|---|---|
| rejudge against 2026-11-08: the judge alone | 17 | 0 | 0 | 19 | 0, 0.0 percent |
| repeat-1 against repeat-2: the checker | 11 | 8 | 1 | 16 | 9, 25.0 percent |
| repeat-1 against 2026-11-08 | 14 | 5 | 3 | 14 | 8, 22.2 percent |
| repeat-2 against 2026-11-08 | 10 | 2 | 7 | 17 | 9, 25.0 percent |

The judge flipped nothing, so the flips come from the checker. Of the 9 flips between the two
repeats, 6 are static defects and 3 are live. Across the three checker runs, 23 of the 36 defects
were found at least once and 10 were found every time. Repeat-2's false alarm is on the
`v13-cleanup` clean run.

**Recommendation, taken in #200: change the gate.** On this sample, one run of the same
seat found between 12 and 19 defects, and two of its runs differ on 8 or 9 defects. A 1-defect margin
is far inside that noise. Repeat-2 also fails the gate the incumbent sets, on its false alarm alone.
`hq check all` still passes, because the gate passes a seat when any of its results passes. The
follow-up should decide how many runs a candidate and the incumbent need, and whether the gate
compares means or per-defect agreement. Issue #200 chose one run per candidate with a coarse gate:
at most 5 fewer defects and at most 2 clean-run false alarms. All three runs of the incumbent pass it.

A full replay took about 150 check minutes per run here, not the 50 minutes estimated above.

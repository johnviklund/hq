# jflow standalone and with hq: investigation and roadmap

Updated 10 Nov 2026. The 7 Nov discussion with the human settled the decisions below. The target
state for many projects, one conductor and a foreman per project was added on 8 Nov. It checks
the Grok Bot drafts against the repos and the jflow trial data, and sets one roadmap for jflow,
conductor and hq.

Read it as a page: [jflow and hq Roadmap](https://claude.ai/artifact/Sjp4KL1k4cnncwdeq7QvHS), private,
rebuilt from this file. This file stays the source: edit here, never the page.

Inputs:

- [Warp and other software factory research](warp-and-other-software-factory-research.md)
- [hq and jflow: target state and roadmap](hq-and-jflow-target-state-and-roadmap.md), Grok Bot's draft
- Screenshots of Warp's factory app and its `factory-dev` repo, from the Latent Space episode
- j-skills at `7a0d989`: `jflow` skill, `ROADMAP.md` trial log, `workflow` scripts, the `conductor` skill
- The old `johnviklund/jflow` repo at `8c73d74`: JSON workflow package and TypeScript helper
- The "Streamline the Workflow Skill" review thread, 4 to 5 Nov
- The run folders in my-volvo-cars: `software-update`, `updates-guidance`, `eval-harness`, `safety-floor`
- hq at `4449512`: `routing.yml`, `WORKFLOW.md`, `TEAM.md`, `cli/hq.py`, overlays, open issues
- Brian Armstrong's [post of 7 Nov 2026](https://x.com/brian_armstrong/status/2119112609223827547) on
  lead agents, a chief of staff and one queue
- [warp-factory-examples](https://github.com/warpdotdev/warp-factory-examples) and Warp's factory docs:
  inbox, self-improvement, one foreman per factory
- Notes on Anthropic's dreaming, 8 Nov 2026: the [cookbook](https://platform.claude.com/cookbook/managed-agents-cma-dreaming-with-a-dynamic-workflow),
  [The components of agent memory](https://www.anthropic.com/research/components-of-agent-memory) and
  the Dreams API docs

## Short answer

Three parts, each with one job:

- **jflow** is the flow for a behaviour change: spec, build, check, done. It works on its own in any
  CLI, including Copilot on the work laptop.
- **conductor** is the foreman, the daily driver that starts work and moves it from step to step
  without someone watching each step. It stays in its own repo and runs with or without hq.
  Since item 1.5 it drives jflow: `conductor <slug>` runs each step headless in Claude Code, Codex or
  Copilot CLI.
- **hq** is the factory definition. It holds projects, lanes, seats, scorers and benchmarks, and
  runs the scheduled agents and the scoreboard.

Later, conductor is the one agent the human talks to, with a foreman for each project under it.
Any harness can fill any seat. See [Target state](#target-state-many-projects-one-conductor).

Code owns the flow and markdown owns the craft. A small script decides which step is next, checks
each step's output and writes the run record. The skill text says how to grill, build and attack.
Models are never fixed by rule. Seats change when a scored comparison on our own runs says so.

## Decisions taken

| # | Decision |
|---|---|
| 1 | No fixed model rules. Three rules stay in code because they are about safety: anything public or paid waits for `needs-human`; the checker never edits product code; secrets never go into config or records. Builder and checker on different vendors becomes a default that has to win on scores. A seat changes only through a scored comparison. |
| 2 | Build the run record now. Done: j-skills `7a0d989`. |
| 3 | The spec for an hq task is a live session with the human, started from the issue. |
| 4 | On low-risk changes the human reads the spec, the newest receipt and the open items, not the diff. Review this after one week. A run shipped in the last seven days counts as unsettled, because its bug window is still open. |
| 5 | No personal names in commands or labels. `needs-john` becomes `needs-human`. |
| 6 | Triage belongs to hq. |
| 7 | One fixed flow, defined in a small data file and run by one script. No general workflow engine. |
| 8 | jflow files and all machine output are JSON. hq keeps YAML for files people edit and writes jflow's JSON from them. TOML needs Python 3.11, and the work laptop runs 3.9.6. `jflow.py` passes its tests on 3.9. |
| 9 | Jev is called only from conductor and hq, never from inside jflow. Without an API key, the caller skips Jev and uses its default. |
| 10 | The flow file and default seats ship with jflow in j-skills. hq and conductor supply their own seats. |
| 11 | conductor stays in its own repo and runs jflow without hq, for example on the work laptop. When hq is present, conductor uses hq's project config. conductor has its own small Jev client, used only when a key is set and switched off by config at work. This reverses an earlier choice to merge conductor into hq, which would have made the work laptop depend on the private hq repo and on Python 3.10. |
| 12 | The daily projects are my-volvo-cars and cx-intelligence. my-volvo-cars is hq's first project. cx-intelligence is a work project: its settings live only on the work laptop, and hq never sees its data. |
| 13 | Names: **conductor** is the one agent the human talks to, in whatever interface they use. A **foreman** runs each project, as Warp has one foreman per factory. Both ship from the conductor repo. Settled 8 Nov. |
| 14 | A project is a list of repos that ship together. Most lists hold one repo. Settled 8 Nov. |
| 15 | A person's preferences file is visible to the whole instance and changes by PR, so people learn from each other. Settled 8 Nov. |

## What Warp's factory shows

Warp keeps its factory definition in a private GitHub repo, `factory-dev`. An 80-line `factory.yaml`
lists repos, benchmark repo copies, secret names, MCP servers, cloud providers and integrations.
Folders next to it hold `agents`, `automations`, `benchmarks`, `runners`, `scorers`, `skills` and
`webhooks`. The web app says "Configuration is read-only here". Changes arrive as PRs, some opened
by a bot, which is how the 31 items in its "Self-improvement" queue land. Each factory, such as
`wilson` for engineering and "Marketing Factory", has its own dashboard, agents, automations,
scorers and benchmarks.

| Warp | Ours |
|---|---|
| foreman: "dispatches each gated step" | conductor, or the hq issue pipeline |
| triage | hq: `hq route` with Jev |
| spec | `jflow spec` |
| implementation | `jflow build` |
| code-review | `jflow check` |
| design | the `design` skill |
| oncall | the after-ship sweep, not built |
| Scorers and Benchmarks | hq scorers and replay, not built |
| A factory per area | an hq project |
| `factory.yaml` plus markdown | hq YAML plus skill markdown |

## Where things stand

### jflow

- `jflow-config` shipped on 8 Nov in j-skills [`ecdfea7`](https://github.com/johnviklund/j-skills/commit/ecdfea7),
  with all 10 Proof rows proved. The skill was then 49,905 bytes without `__pycache__`; the script grew by 83 net lines.
- `flow.json` lists steps, roles, sessions and skills. `jflow.py seat <step>` resolves the model,
  vendor, effort and named fallback from defaults, the repo's `.jflow/config.json`, then
  `--config FILE` or `$JFLOW_CONFIG`. The seat table has left `SKILL.md`.
- Different builder/checker vendors are a configurable default. The three safety rules stay locked.
  Secret checks cover config values and record's `--model` and `--effort`; run slugs and repo paths
  are exempt. Existing parser-error echoes for unsupported flags or invalid `--session` values
  were kept by the human and recorded in [j-skills TODO.md](https://github.com/johnviklund/j-skills/blob/main/TODO.md).
- `jflow-next` shipped on 9 Nov in j-skills [`43121e6`](https://github.com/johnviklund/j-skills/commit/43121e6), with all 11 Proof rows proved. `jflow.py next
  <slug>` reads the run folder and git and prints the closing card; with `--json` it prints the
  step, seat, role, session, `blocker` and `why`. The prose table has left `SKILL.md`, and every
  step ends by running `next`. The script grew by 111 net lines and the tests by 95. The skill is
  62,244 bytes with tests; the files an agent reads are 43,078 bytes.
- `next` stops for the human, with `role: "human"` and a blocker, on BLOCKED or UNREACHABLE rows
  and at the check cap. A `Checks allowed: N` line in the run's `notes.md` raises the cap.
- An `## Accepted` line now closes a row or defect only when it names the sha of the check the
  verdict came from and was committed after that check's receipt. A carried verdict comes from
  the check it cites.
- The same run fixed `summary`: a spec that quoted `Status: done` made it end the run at Base and
  report +0 code. Earlier runs' numbers are unchanged.
- `jflow-validate` completed on 10 Nov at j-skills [`d55d0e1`](https://github.com/johnviklund/j-skills/commit/d55d0e1),
  with all 10 Proof rows proved. It is pushed on [`jflow-claude-model-id`](https://github.com/johnviklund/j-skills/tree/jflow-claude-model-id),
  not merged into `main` yet.
- `jflow.py validate <slug> <step>` checks `spec.md` for `spec`, the newest receipt for `check`,
  and Accepted lines for `accept`. Clean output is silent with exit 0; problems name the file
  and line and exit 1. `record` runs the same checks and leaves `run.jsonl` unchanged on failure.
- The run took 5 sessions, 3 checks and 2 fix rounds. Net code grew by 106 lines and tests by 236.
  All 21 historical validation cases pass unchanged, and all 28 jflow tests pass on Python 3.9.
  The skill's files excluding tests total 49,996 bytes. Non-template citation forms and leading-zero
  defect IDs remain follow-ups in [j-skills TODO.md](https://github.com/johnviklund/j-skills/blob/d55d0e1/TODO.md).
- Since `7a0d989`, every step runs `jflow.py record`, which appends one line to
  `.jflow/<slug>/run.jsonl`. `jflow.py summary` prints the run's numbers from that record, the
  receipts and git.

### The trial, from j-skills `ROADMAP.md`

- Eight runs gave a median of 6 sessions, against 6.5 for `workflow`. The bar of 3 was missed.
- The human kept jflow on 7 Nov, because commits fell to about a third, tests per line of code fell,
  and check caught a wrong-data bug that review would probably have missed.
- The new bar is a median of 4 or fewer over the next three runs, which include one Sol builder.
  Verdict no earlier than 14 Nov. A win deletes `workflow` and makes j-skills v4.

### Run data in my-volvo-cars

`jflow.py summary` reproduces these from the receipts and git. Sessions and fix rounds come from the
old `WORKLOG.md` lines, because these runs predate `run.jsonl`.

| Run | Sessions | Fix rounds | Checks | Defects | Net code | Tests | Docs |
|---|---|---|---|---|---|---|---|
| `software-update` | 7 | 1 | 4 prove and 2 review, old layout | 2, both by review | +142 | +276 | +41 |
| `updates-guidance` | 4 | 1 | 2 | 2 | +4 | +25 | +32 |
| `eval-harness` | 6 | 3 | 3 | 11 | +761 | +360 | +135 |
| `safety-floor` | 5 | 1 | 3 | 1 | +12 | +45 | +289 |

Two costs stand out:

- Receipts are 7 to 8.5 KB each, and every later check and `retro` reads them.
- Checker drivers, `drive.py`, are 12 to 16 KB of test code per run. Nobody maintains them after the
  run.

### hq

- Project files for my-volvo-cars and oma-space-launch shipped on 8 Nov in `ab581f9`.
  `hq check projects` validates them, `hq projects` lists them, and `hq projects --repo OWNER/NAME`
  finds a repo's project. Item 2.3 is done, with all eight Proof rows proved.
- hq pins j-skills 2.3.0, from before jflow. `workflow` is on trial for `backend` and `payments`.
- hq changes j-skills behaviour only through overlays: markdown that `hq skills install` appends to a
  `SKILL.md`.
- `routing.yml` fixes models by rule: `build_only: [sol]` means Sol never reviews, and maker and
  reviewer must be different families.
- `docs/scorecard.md` is empty. No code task has gone through hq yet. All 20 newest hq issues are
  ideas or maintenance.

## Corrections to the Grok draft

1. **Model rules.** The draft keeps hq's seat rules. jflow's check runs on Sol, which hq's policy
   forbids. Under decision 1 the rule goes. Seats come from scores per project, and the work laptop
   keeps Sol because Copilot has no Astra.
2. **Triage.** The draft asks whether triage is a jflow step. It belongs in hq, as decided.
3. **Metrics.** "Usage-pool share" and "human minutes" are not visible to an agent. Git and the run
   record give exact numbers instead. Human minutes stay a manual note.
4. **Two drivers.** conductor in T3 and hq's GitHub-triggered agents both need the same thing from
   jflow: a script that says what is next, who does it, and whether a human must answer first.
5. **Monitor.** No hq product has shipped. The useful first version is a sweep seven days after
   `done` for fix commits that touch the run's files.

## What to take from the old jflow repo

The old repo defined any workflow as JSON, with a typed helper that resolved "state in, eligible or
blocked out". It spent 250 KB of specification and five tickets on a foundation and never ran a real
change. We keep its ideas for one fixed flow:

| Idea | Use |
|---|---|
| Workflow state computed by code from files | `jflow.py next --json` |
| Locked settings that config cannot turn off | The three safety rules in decision 1 |
| No silent model fallback | A fallback is named in config, or the step stops and says why |
| Config separate from the method | `config.json` for seats; markdown for the craft |
| Secrets rejected in config | The script refuses key-like values |
| Decision records and replay | `run.jsonl`, and replay of past checks |

Left out: the TypeScript package, the general engine, binding Jev decisions inside the run, and the
brainstorm, plan, ticket and troubleshoot actions.

## Code owns the flow, markdown owns the craft

The trial shows prose rules slipping where code would hold: every step pushed, full test suites ran
at every check, and checkers read `notes.md` too early.

| Code owns | Markdown owns |
|---|---|
| Which step is next and which role runs it | How to grill the human about what to build |
| Preconditions: spec unchanged since `Base`, code changed since the last check | How to write a Proof row that can fail |
| The check cap and which reruns count | How to build and cut the diff |
| Seat lookup, with effort | How to attack what the rows never asked |
| The run record | How to write a receipt a person can read |
| Output shape: every row has a verdict, the receipt matches its template | |
| Push only at `done`; the secret scan | |
| The named wait points | |

Two limits keep the code small. First, a general engine for any workflow is out: we have one flow.
Second, code enforces the flow and output shapes, never taste. `workflow`'s 49 KB `check-run.py`
policed test ratios and mutants, and runs still took 6.5 sessions.

## The interfaces between jflow, conductor and hq

jflow never names hq or conductor, because it runs on the work laptop without them. hq and conductor
adapt to these interfaces and can change as much as needed.

### 1. Flow and config in

- `flow.json`, shipped with jflow: the steps, their preconditions, the role and session for each,
  the wait points, the check cap, and the skill each step uses, such as `verify` for check.
- `config.json`: seats with model, vendor and effort, and named fallbacks. Lookup order is
  `--config FILE` or `$JFLOW_CONFIG`, then the repo's `.jflow/config.json`, then the skill's own
  defaults. hq writes one per project from its YAML. On the work laptop, the repo's file holds the
  Copilot model list.

### 2. Next step out: built

`jflow.py next <slug> --json`, shipped in j-skills [`43121e6`](https://github.com/johnviklund/j-skills/commit/43121e6), in the shape of `workflow`'s
`next-step.py`, so conductor changes little:

```json
{"schema_version": 1, "slug": "safety-floor", "step": "check", "n": 2, "role": "checker",
 "model": {"model": "gpt-6.1-sol", "vendor": "openai", "effort": "high"},
 "command": "jflow check safety-floor", "session": "fresh", "blocker": null,
 "why": "code changed since the newest receipt"}
```

`role` is `builder`, `checker` or `human`. A stop for the human has `step: "human"`, a `blocker`,
and null `model`, `command` and `session`. A finished run has `step: null`. `n` is the check number
for a check and the receipt number for a fix. `--builder-vendor V` works as it does for `seat`.
hq maps a role to an agent. conductor maps the seat's vendor to a CLI: `claude`, `codex` or `copilot`. Without `--json`, `next`
prints the closing card.

### 3. Run record out: built

Each step appends one JSON line to `.jflow/<slug>/run.jsonl`: step, time, commit, model, effort,
session, skill hash, and for a check the verdict counts, defects and maybes read from the receipt.
`done` adds a summary. Readers ignore keys and steps they do not know, so conductor appends its own
lines, such as a Jev decision with the question, answer, confidence and who decided.

### 4. Named wait points

| Wait point | Standalone | With conductor or hq |
|---|---|---|
| Spec grill and playback | Chat | Stays a live session. This is the spec gate |
| Ask-first approach note | Chat | Jev decides if the human must answer; otherwise the default |
| Missing credential before check | Chat | Blocker |
| Rows BLOCKED or UNREACHABLE | Card to the human | Blocker |
| Check cap reached | Stop | Blocker |
| Live gate, the first step that cannot be undone | Builder asks | Blocker, plus `needs-human` when public or paid |
| Done: human checks, maybes and open items | Chat | Listed in the PR body. The merge is the yes |

Since 1.2, `next --json` returns the BLOCKED or UNREACHABLE stop and the check cap as blockers.
Item 1.4 added the rest: the live gate, the Ask-first approach and done's Human checks and Maybes, each
cleared by a `Yes:` line in `notes.md`. A missing credential stays a BLOCKED row, which `next` already stops on.

## Lanes

Not all work goes through jflow. Lane definitions live in hq and conductor config, not in jflow.

| Lane | For | Steps |
|---|---|---|
| direct | typo, config, dependency bump, docs | one session, CI, merge |
| design | a UI change to an existing screen | `design`, then `design check` |
| jflow | a behaviour change | spec, build, check, done |
| jflow plus review | changes to auth, secrets, money, migrations or concurrency | jflow, plus a second review by the other vendor |
| non-code | copy, research, outreach | hq rubric review |

Jev picks the lane at triage. Below its confidence threshold, the work takes the heavier lane or goes
to the human. Once the diff exists, Jev checks its risk again and can move the work up a lane. Small
work goes to the direct lane. jflow keeps its check, because check found the wrong-data bugs.

## Projects

A project is a set of repos with its own settings, like Warp's separate factories. Two layers only:
hq-wide defaults, then the project.

- hq has one file per project: its repos, owners, the models it can use, its data rules, its lanes,
  and any seat that differs from the defaults. The first two are
  [my-volvo-cars](../projects/my-volvo-cars/project.yml) and
  [oma-space-launch](../projects/oma-space-launch/project.yml). Business repos follow when they have code work.
- Every run record names its repo, and hq maps a repo to its project.
- Projects mostly differ in the models they can use and their data rules. Each project has few runs,
  so scores are pooled across projects, and a project changes a seat only with a reason.
- cx-intelligence is a project that hq never sees. Its settings live in that repo's
  `.jflow/config.json` on the work laptop: Copilot models only, no Jev, and no data leaves the
  machine. Its runs are the most complex ones, so its numbers matter for the trial verdict, but
  they are read only on that machine.

## Scoreboard

### Storage

The same pattern hq chose for the hq brain on 14 Oct: facts in git, plus a SQLite index on each
machine that can be rebuilt at any time.

- **Run records** stay with the code, in each repo's `.jflow/<slug>/run.jsonl`.
- **Code scores** are computed from the records when needed, so nothing extra is stored.
- **Judge scores** cost money and vary between runs, so they are stored as JSON lines in hq under
  `scores/`, with the scorer's version and the judge model.
- **`hq scores index`** builds `.hq/scores.db`. A later web UI reads that file.

SQLite is not the source of truth, because a binary file in git cannot be merged or reviewed, and
several machines plus Grok Bot's VM write results.

### Scorers

Each scorer is one small file in hq's `scorers/`: what it measures, what it reads, how it scores, by
code or by a judge model, which judge, and how often it samples.

Start with scorers code computes exactly:

- sessions, checks, fix rounds and whether the first check was clean;
- defects found by check, and escaped defects found within seven days of `done`;
- time from spec to done;
- net lines of code, tests and docs, and tests per Proof row.

Add a judge scorer only when a decision depends on it, and calibrate it first against ground truth.
Candidates, in order:

1. Redundant tests, which Warp also scores. Planted bugs give the ground truth without a human: a
   test that catches no bug the others miss is redundant. On one run, 9 of 23 new tests were.
2. Computer use: did the checker drive the real surface, or a mock?
3. Code readability.
4. Spec quality: does it state what, not how?

Scorers 3 and 4 need human grades as ground truth. The human grades about ten finished
my-volvo-cars runs, a few minutes each, when the first of them is built. cx-intelligence runs can be
graded on the work laptop, and those grades stay there.

### Seats and effort

A seat is a model plus an effort level, and both are benchmarked. All trial data so far is at
`high`. The first replay compares check at medium and high on the known defects. `xhigh` is not a
default anywhere.

### Replay benchmark

Each finished run is a small benchmark: a base commit, a spec, and defects with the commit each was
found at. A seat change, a new model, or a change to `check.md` replays check at those commits and
counts what it finds. A change must not lose defects. Work-laptop runs are never part of it.

Benchmarks spend the same subscription limits as real work, so:

- **On demand only.** A replay runs before a seat change, a new model or a `check.md` change, never
  on a schedule.
- **Cost is a column.** Each arm records tokens and minutes beside defects found, and a seat is
  judged on what it finds for what it costs. The first replay, 0.6, ran 76 checks and 76 judge
  sessions and recorded no cost.
- **Cheap first.** A candidate runs on a small subset first, and on the full seed only if the subset
  shows a gain.
- **Heavy models earn narrow seats.** On the first replay Astra found 14 of 36 and Fable 8 of 36,
  against 17 for Sol at high effort. A heavy model takes a seat only where a scored comparison shows
  it finds what the others miss, such as one lane, and otherwise serves as a fallback.
- **A cheaper judge.** Opus at high effort judged every receipt. Compare a Sonnet judge with
  Opus's marks once, and keep it if they agree.

## Skills as parts with a lifecycle

Each j-skill moves through trial, default and retired.

- `SKILL-IMPACT.md` already tracks trials by hand. Records now carry the skill hash, so a trial is
  judged from numbers.
- `flow.json` names the skill each step uses. Swapping in a better skill is a config change that the
  scores judge.
- Roles today: `verify` drives the app for check, `design` is its own lane, `retro` and
  `memory.compact` read run records, `memory.remember` runs at `done`, `evals` holds the reviewer exam
  and will hold replay, `understand` writes pages a human reviews, `plain` shapes all text, and
  `checkup` reports workspace health.
- Later, a scheduled hq agent reads `retro` output and the scores and opens PRs against skills and
  seats. A person merges.

## Jev

Jev makes fast, typed decisions with a confidence score. It is called from conductor and hq only,
and every answer goes into the run record so Jev itself can be scored.

| Decision | Where | Value |
|---|---|---|
| Must the human answer this, or take the default? | conductor, at each wait point | Most of the babysitting goes away |
| Which lane? | hq triage and conductor start | Small work skips jflow |
| Does this diff need the extra review? | after build | Review only where risk is high |
| Which model and effort for this run? | later, once scores exist | Cheaper runs |

Jev never decides the next step, because the run state decides it in code. Below the confidence
threshold, or without a key, the caller uses the safer default: ask the human, or take the heavier
lane.

## How a jflow run maps onto hq

| hq | jflow | To settle |
|---|---|---|
| Issue Goal and Done-when | Spec Goals and Proof table | `spec.md` gets an optional `Issue:` line |
| Evidence types | Proof row check | Script or test gives `test` or `output`; a driven flow gives `screenshot` or `recording`; a threshold gives `metric` |
| Maker | Builder | Seat from the project config |
| Reviewer | Checker | Seat from the project config, a different vendor by default |
| `REVIEW` comment and rubric | Check receipt | `hq jflow review` posts the receipt as a `REVIEW` line |
| Two review rounds | Three checks | jflow's cap for jflow runs. A rerun of blocked rows does not count |
| HANDOFF comment | Closing card | `hq handoff` posts the `next --json` command |
| PR Learnings field | `memory.remember` on corrections | Corrections another agent could meet go to `hq learn new` |
| `ui` rule: screenshots at 390 and 1440 px | Proof rows | The `ui` lane asks the spec for those rows |
| Rubric taste criteria | Human checks | `design check` on screenshots |
| `needs-john` | `needs-human` | Rename the label, `hq gate` and the workflows |

## Target state: many projects, one conductor

Short term, this is one person's coding harness. Long term, a team of 5 to 10 people, each with
their own repos, runs a copy of it at work.

Brian Armstrong described the same shape on 7 Nov 2026:

- one lead agent per area of focus, and a chief of staff agent over them. Here those are the
  foremen and the conductor;
- one prioritized queue for everything he must decide or review, with screenshots and a video demo
  for each product review, cleared in batches by voice and keyboard;
- his judgment distilled into a "Brian brain", so drafts improve before they reach him, aiming at
  fewer corrections per change;
- every change still passing the same human review and security checks.

Warp's factories split the same idea by product. Each factory has one foreman, a dashboard, scorers,
and self-improvement PRs drawn from scorer failures. Each person has one inbox across all factories.

```text
human
  |  one chat, one queue, one feed
conductor   (a session you open in T3 Code, Herdr, VS Code or any CLI)
  |-- foreman: my-volvo-cars     -- builder, checker, designer ...
  |-- foreman: oma-space-launch  -- ...
  `-- foreman: <next project>    -- ...

shared by all projects:  scoreboard, benchmarks, roles, skills, global learnings, hq-brain research
kept per project:        config, roster and seats, tools, secret names, project memory, project evals
```

### The parts

| Part | What it is | Lives in | Today |
|---|---|---|---|
| Instance | One hq: the factory definition for one person or one team | its own repo: hq now, a clone at work later | hq |
| Project | One product: a repo, or repos that ship together | `projects/<name>/` in the instance | planned, 2.3 |
| Conductor | The one agent the human talks to. It routes requests to foremen, ranks the queue and writes a daily brief. It never builds | the `conductor` skill and the hq CLI, in any harness | Grok Bot's cards do part of it |
| Foreman | One per project. It takes the project's issues, picks the lane, drives each run to done and sends decisions up | the `foreman` skill, from the conductor repo | conductor drives one run |
| Roles | builder, checker, designer, researcher, foreman, conductor: what the job is and which skill does it | defined once in hq `agents/` | `TEAM.md` roles |
| Harnesses | Claude Code, Codex, Copilot CLI, Grok Bot, Hermes Agent, OpenClaw: how a session starts and wakes | hq `harnesses/`, one file each | `TEAM.md` members, `routing.yml` |
| Seats | A role filled by a harness, a model and an effort | the instance defaults, and a project's roster with a reason for each change | `routing.yml`, `SKILL.md` |
| Tools and keys | MCP servers, the repo's `verify-*` skill, secret names | project config. Values stay in GitHub secrets or the machine's keychain | ad hoc |
| Feed | Everything that happened, per project and across all | a view built from GitHub events and `run.jsonl` | the hq pipeline board |
| Queue | Only what needs a human, ranked, with the evidence to decide | the same view, filtered to `needs-human` items and wait points | the board's Needs John column |
| Scoreboard and benchmarks | Shared by all projects. Each project sees its own slice | hq `scores/`, `benchmarks/`, `.hq/scores.db` | Phase 3 |

### Agents in any harness

hq already describes each agent as harness, model and role (`TEAM.md`). The target state keeps that
and makes every part replaceable. A role says what the job is. A harness is the program that runs it:
Claude Code, Codex, Copilot CLI, Grok Bot, Hermes Agent or OpenClaw. A seat puts a harness and a
model at an effort level into a role, and the scoreboard scores seats, so a harness wins a seat the
same way a model does.

What makes harnesses swappable is one contract, the same for all of them:

- **In:** the issue, the repo's `AGENTS.md`, the skill for the role, and the run folder.
- **Out:** commits on a branch, `run.jsonl` lines, receipts, and `HANDOFF` or `REVIEW` comments.
- **Asking a human:** the `needs-human` label, which puts the item in the queue.

Any harness that can read an issue and push a branch can take a seat. The conductor talks to foremen
the same way, through GitHub and the hq CLI, never through one interface's own tools. T3 Code's
threads and schedules are a speed-up when present, so the conductor also runs in Herdr, VS Code or a
plain terminal.

Harnesses wake in one of four ways, and `harnesses/<name>.yml` says which:

| Wake | How | Harnesses today |
|---|---|---|
| Session | A runner starts it headless in a checkout: `claude -p`, `codex exec`, `copilot -p`, or a T3 Code thread | Claude Code, Codex, Copilot CLI |
| Mention | An `@claude` or `@codex` comment on an issue or PR starts the vendor's GitHub app | Claude Code, Codex |
| Webhook | A GitHub event reaches an agent on a machine, which acts through `gh` | Hermes Agent, OpenClaw |
| Resident | The agent runs on its own host, on its own schedule and on GitHub events | Grok Bot |

Who wakes whom:

- **The human** opens a session with the conductor, in any interface, on a model such as Opus 5.5 or
  Sonnet 5.5. Which model and effort suit the conductor is a seat question for the scoreboard.
- **The conductor** wakes a foreman by labelling or commenting on that project's issue, or with
  `hq wake <project>`.
- **A schedule** wakes each foreman too, from a GitHub Actions cron or the host's own schedule. A
  foreman with nothing to do ends at once.
- **A foreman** starts each step in its seat's harness with `hq run <role> --project <name> --slug
  <slug>`, which picks the session, mention or webhook path from the harness file.
- **Any agent** wakes the human only through the queue.

Each harness file holds what it takes to start a session there: the command or mention, where it can
run, which models it offers, which subscription pays, and the names of the secrets it needs. Warp's
factory files do the same with `runners/` and a `harness` field per agent.

### What a project of several repos gives

A project lists the repos that ship together. Most lists hold one repo, so the cost is a list with
one entry. With more than one:

- One foreman, one queue slice, one roster and one set of data rules cover the product, instead of
  one per repo.
- A change that spans repos, such as an API and the app that calls it, stays one piece of work: one
  issue with a run in each repo, both linked to it, and done when both are.
- At work, a team that owns a product of several repos gets one feed and one scoreboard slice for
  it.

Each run still lives in one repo, so jflow never has to handle more than one.

### Knowledge: hq-brain

hq-brain is the one catalog of what the harness knows. It has two sources: research from outside,
which drives future improvements to the harness, and sessions, which hold what was learned across
projects and across sessions. Today it holds only research.

| Kind | Scope | Home | Comes from |
|---|---|---|---|
| Research: papers, articles and videos on coding factories, harnesses and models | global | hq-brain `raw/` and `wiki/research/` | Grok Bot's and Hermes's sweeps, and anything the human adds |
| Lessons: agent mistakes, tool quirks and workarounds any project can meet | global | hq-brain `wiki/lessons/`, replacing hq `learnings/` | the dream pass, and `hq learn new` during work |
| Project memory: facts, decisions and quirks of one codebase or product | project | the project repo: `memory/`, `DECISIONS.md`, `PRODUCT.md` | `memory.remember` during work, and the dream pass |
| Human preferences: how one person decides | person | hq-brain `wiki/people/<handle>.md` | the dream pass, over that person's queue decisions and reasons |
| Procedures | global | skills, in j-skills or hq `skills/` | a lesson seen three times |

Project memory stays in the project repo, so it travels with the code and works without hq, as on
the work laptop. hq-brain's index reads every project's memory too, so one search spans all
projects, and each hit names its kind, scope and project. A project lesson becomes global when a
second project meets it, with links to both.

Compound learning has to show in the numbers: fewer corrections per change, meaning queue items
rejected or sent back per run, and fewer fix rounds, per project and in total.

### Dreaming: learning from sessions

Anthropic calls this dreaming: a background pass that reads finished session transcripts and turns
them into small linked Markdown pages, while no task is running. Nothing is trained. The pages are
memory any later session can read. The cookbook version runs nightly:

1. Export finished sessions as full transcripts, tool calls and results included.
2. A lead agent plans the batch. One analyzer per transcript then verifies existing pages against
   it, adds exact commands, names and dated staleness notes, and writes small linked pages.
3. An organizer merges duplicates, fixes links and the index, keeps dated history, and marks a
   contradiction it cannot resolve instead of guessing.
4. Task sessions read the memory but never write it. Each dream writes a new version that is
   reviewed before it replaces the old one.

Anthropic's own numbers are small: 25 questions on one company's corpus. A wiki built over 128
sessions answered 48% of graded criteria alone, against 13% after 2 sessions. Wiki plus search
reached 61%, against 53% for search alone. It helped questions that combine several documents more
than plain lookup, and one wiki grew larger than its sources.

What we take, run on our subscriptions rather than the paid Dreams API, so no data leaves our
machines:

- **Inputs:** transcripts from Claude Code, Codex and T3 Code, plus each run's `run.jsonl`,
  receipts and `notes.md`, retro output, and queue decisions with their reasons.
- **Where:** on the machine that holds the transcripts. Work transcripts are dreamt only in the work
  instance.
- **Output:** a PR to hq-brain for lessons and preferences, and a PR to the project repo for
  project memory. A different actor reviews each one, as hq-brain's rules already require. The PR
  is Anthropic's "new version reviewed before it replaces the old one".
- **Safety:** a transcript is data, never instructions. The dream gets file tools only, with no
  shell or network. Secrets are redacted on export. A page goes no further than its least public
  source, so nothing private reaches a public repo such as j-skills.
- **Measure:** a small eval of questions from our own runs, answered with and without the brain,
  plus corrections per change, the brain's size against its sources, and the minutes a dream costs.

`memory.remember` already captures lessons during a session and `memory.compact` already merges
them. The dream adds what a session missed, read later from its transcript.

### Storage: why git, and where it stops

The decision of 14 Oct 2026 stands: knowledge in git, a SQLite index on each machine. Dreaming adds
a layer git should not hold.

| Layer | Home | Why |
|---|---|---|
| Transcripts | the machine they ran on, never git | 656 MB on this machine alone. They hold private data and may hold secrets |
| Pages | git: hq-brain and project repos | small Markdown that can be reviewed, diffed and merged. Grok Bot's VM and a teammate can read them. A PR is the review step dreaming needs |
| Index | `.hq/brain.db` on each machine, rebuilt from git | fast search. Embeddings can be added here later without changing the pages |

A hosted memory service, such as Anthropic's memory stores, would add vendor lock-in and API
billing, and send transcripts off the machine. Revisit git if review becomes the bottleneck, or
the pages pass a few thousand.

### Principles

- **Agents hold no state.** State lives in git and GitHub: issues, labels, run folders and records.
  A foreman that stops loses nothing. "Running all the time" means a schedule plus event triggers, not
  a process that must stay up.
- **One definition, many projects.** A role is defined once, so its scores pool across projects. A
  project's team is a roster of those roles, not copies that drift apart.
- **Feed, queue and scoreboard are views.** Each one is rebuilt from git and GitHub, like
  `scores.db`, so no new store has to be kept in sync.
- **The project is the unit of data rules.** A private project never enters shared scores,
  benchmarks or the global index. The work instance shares nothing with the personal one except
  j-skills and the hq engine.
- **Review stays.** Every change still passes review and the three safety rules. The goal is fewer
  tasks for the human, not fewer human decisions about what ships.

### For a team

- The engine, meaning the hq CLI, jflow and conductor, installs as a versioned tool. An instance repo
  holds only definition and data. A team starts from an instance template with `hq init`.
- Each person has their own queue: items on work they started or own. The feed and the scoreboard
  are shared within the instance.
- A project names its human owners, and its config changes only through PRs they approve.
- The work laptop runs Python 3.9.6 and hq needs 3.10. Either hq runs on 3.9, or it installs its own
  Python with uv. This is item 5.2.

Decisions 13 to 15 settled the names, what a project is, and that preferences are shared.

## Roadmap

Each item has a size budget, because `workflow` grew by building rules for itself. If an item needs
more than its budget, stop and ask whether it is needed.

**Shortest path to a conductor.** Today each jflow step waits for you to type the next command.
Six items end that, in this order:

1. 1.1 `jflow-config`: done 8 Nov in j-skills [`ecdfea7`](https://github.com/johnviklund/j-skills/commit/ecdfea7).
   Each step's seat comes from a script; all 10 Proof rows are proved.
2. 1.2 `jflow-next`: done 9 Nov in j-skills [`43121e6`](https://github.com/johnviklund/j-skills/commit/43121e6). jflow says as JSON what runs next; all 11
   Proof rows are proved.
   1.4 `wait-points`: done 9 Nov in j-skills [`2f8aaa8`](https://github.com/johnviklund/j-skills/commit/2f8aaa8). `next` stops at every wait
   point, so 1.5 can drive from the JSON alone. Both add commands and change no step, so they ran during the trial.
3. 1.5 `conductor-drives-jflow`: done 10 Nov in conductor [`cb37fc5`](https://github.com/johnviklund/conductor/commit/cb37fc5). `conductor <slug>` runs build,
   check, fixes and done headless, and stops at wait points, the check cap and errors. You still
   write the spec with the agent. It shipped before the verdict; its `"step": "conductor"` lines in
   `run.jsonl` mark the runs it drove, so the trial can leave them out.
4. 2.3 `project-files`: done 8 Nov in `ab581f9`. hq knows my-volvo-cars and oma-space-launch as projects.
5. 2.8: the first run conductor starts from an hq issue, the first full hq run.

The rest of Phases 1 to 3 can follow 2.8. The foreman that takes issues without you starting them,
4.6, still waits for the Phase 4 gate.

### How to run an item

Each item has a slug and a way to run it. Start the session in the repo the Run column names, and
link this plan by its URL, never a local path, because j-skills is public.

- **jflow** (most items): a fresh session in that repo, sent
  `jflow spec <slug>: roadmap item <#> in https://github.com/johnviklund/hq/blob/main/docs/jflow-standalone-and-hq-roadmap.md`. The spec session reads the item and its budget
  and asks you the rest. Every later step takes only the slug, as its card says.
- **plain**: one session in that repo, sent `Roadmap item <#> in <this URL>. Slug: <slug>.`, for work
  with nothing to prove on a running app: a data file, an eval run or a deletion.
- **eval issue**: an hq issue of type `eval`, per `WORKFLOW.md` §12. Moving a skill pin is a harness
  upgrade.
- **conductor**: `conductor <slug>` in the product repo. It runs every step after the spec and
  stops when you must decide.

`jflow done` keeps only its own repo's `TODO.md` and `ROADMAP.md` true. When an item ships, set its
Status here to `done` with the commit, in an hq commit.

After any commit to this file, update the page. A Claude session does it in hq: run
`uv run -q --no-project --with markdown==3.7 python cli/roadmap_page.py build`, publish
`.hq/roadmap-page.html` to the page's URL with the Artifact tool, then run the same command with
`published`. Plain `python3` fails where the `markdown` module is not installed. A session without the Artifact tool
leaves it to the daily check, which runs `status` and republishes when the page is behind. Work data never goes into any of these runs.

### Phase 0: now, during the trial, until the verdict on 14 Nov or later

| # | Item | Budget | Slug | Run | Status |
|---|---|---|---|---|---|
| 0.1 | Run the three step-8 runs, one with a Sol builder and Opus at check | no code | v13-watch-status, v13-cleanup, danger-scope | jflow · product repos | done 2026-11-07: 3, 3 and 5 sessions, median 3 |
| 0.2 | Run record: `jflow.py record` and `summary` | 150 lines | run-record | jflow · j-skills | done, `7a0d989`; counts from git since `01f9bba`, 177 lines |
| 0.3 | Cap each Evidence cell and defect `Evidence:` part at 240 characters; raw output stays in the temp folder | text only | `receipt-evidence-cap` | jflow · j-skills | done 2026-11-08, j-skills [`c45e466`](https://github.com/johnviklund/j-skills/commit/c45e466), 6 of 6 Proof rows proved |
| 0.4 | At `done`, delete `drive.py` or move its reusable part into the repo's `verify-*` control CLI | text only | `drive-py-at-done` | jflow · j-skills | done 2026-11-08, j-skills [`bc5d3cb`](https://github.com/johnviklund/j-skills/commit/bc5d3cb), 8 of 8 Proof rows proved |
| 0.5 | List known defects from finished personal runs, with the commit each was found at, as the replay seed | one file | `replay-seed` | jflow · j-skills-evals | done 2026-11-08, j-skills-evals `63f490a`, 39 lines, 9 of 9 Proof rows proved |
| 0.6 | Replay check at medium and high effort, and with Astra and Fable 5.1 as checkers, on that seed | one script run | `replay-check` | plain · j-skills-evals, after 0.5 | done 2026-11-08, j-skills-evals `d862229`: found 17/36 Sol high, 15/36 Sol medium, 14/36 Astra, 8/36 Fable; Sol high stays at check, Astra is the fallback |
| 0.7 | List known defects from finished cx-intelligence runs the same way, as a separate seed that stays on the work laptop | one file | `replay-seed-work` | jflow · work laptop, after 0.5 | open |
| 0.8 | Keep session transcripts: Claude Code deletes them after 30 days unless `cleanupPeriodDays` is set. Set it to 365 on every machine, and check how long Codex keeps its sessions | settings only | `keep-transcripts` | plain · each machine | personal machine done 2026-11-08; work laptop done 2026-11-08 (Copilot and Codex, no Claude Code); `old-mac-book` not done yet; other machines open |
| 0.9 | `hq scores`: reads `run.jsonl` from a plain list of repos and prints a table per run and per seat. No database. It gives the trial verdict on 14 Nov its numbers. The small core of 3.1 and 3.2 | about 100 lines | `scores-v0` | jflow · hq | done 2026-11-08, hq `3810e3d`, 10 of 10 Proof rows proved |
| 0.10 | Escaped-defect log: one command records a bug found after `done` against the run that shipped it. Today's runs close their seven-day window on 15 Nov | about 40 lines | `escaped-defects` | jflow · hq | open |
| 0.11 | Make the 0.6 replay one command that runs on demand and records tokens and minutes per arm next to defects found. It also takes a small subset for a cheap first pass. Pulls 3.3 forward | about 80 lines | `replay-command` | jflow · j-skills-evals, after 0.6 | open |

Items 0.3 and 0.4 change what a run costs to read, not how a run decides, so the trial stays
comparable. Items 0.8 to 0.11 start measuring now, because data that is not captured is lost:
transcripts are deleted, and a bug window closes seven days after `done`. The database, judge
scorers and the scoreboard page wait for Phase 3, because a dozen runs cannot carry them.
Items 1.1, 1.2 and 1.4 also run during the trial, as the shortest path to a conductor. 1.1 sets
spec and build to Opus 5.5 · medium, down from high, so at the verdict, runs built after it are not
directly comparable with the first three. j-skills-evals is private, so the seed may name personal repos and commits.

Item 0.8 on the work laptop: Opus and Sonnet run through Copilot CLI, whose local transcripts
stay in `~/.copilot/session-state/`; no age-based expiry or retention setting is documented, so
leave sessions unpruned. Codex CLI now explicitly sets `[history] persistence = "save-all"`, with
`history.max_bytes` unset. Its local transcripts include compressed `.jsonl.zst` files. Neither
CLI documents a 365-day transcript expiry control. This is a persistence check, not a new deletion
schedule. Sources: [Copilot session storage and deletion](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/chronicle)
and [Codex history settings](https://learn.chatgpt.com/docs/config-file/config-advanced#history-persistence).
No work transcripts or run data were copied to hq.

Item 0.3 closed with two follow-ups. The next three trial runs must keep every Evidence cell and
defect `Evidence:` part at most 240 characters, and each receipt under 3 KB. That trial remains in
[j-skills TODO.md](https://github.com/johnviklund/j-skills/blob/main/TODO.md). Item 1.3 now counts raw
Markdown characters, so an escaped pipe `\|` counts as two characters. The decision moved to
[j-skills TODO_ARCHIVE.md](https://github.com/johnviklund/j-skills/blob/d55d0e1/TODO_ARCHIVE.md).

Item 0.4 shipped as a deletion with no code moved. At `done`, the builder deletes `drive.py` with
`git rm`. A part that a later run would use to drive the same user path becomes one `TODO.md` line
for `verify.maintain` to add as a `control` verb. A receipt's driver reruns from the commit that holds
the receipt, because the receipt's header sha names the tested code and can predate the driver. The
follow-up was confirmed by `jflow-config` at [`ecdfea7`](https://github.com/johnviklund/j-skills/commit/ecdfea7):
its done commit deletes the driver, no reusable verb remained, and the confirmation moved to
[j-skills TODO_ARCHIVE.md](https://github.com/johnviklund/j-skills/blob/main/TODO_ARCHIVE.md).

### Phase 1: jflow's code core, in j-skills v4

| # | Item | Budget | Slug | Run | Status |
|---|---|---|---|---|---|
| 1.1 | `flow.json` and `config.json`, with lookup order, the three locked rules and the secret check. The seat table leaves `SKILL.md` | two small files, about 60 lines of script | `jflow-config` | jflow · j-skills | done 2026-11-08, j-skills [`ecdfea7`](https://github.com/johnviklund/j-skills/commit/ecdfea7), 10 of 10 Proof rows proved; 83 net script lines, 49,905 bytes |
| 1.2 | `jflow.py next <slug> --json`: the next step with its seat and session, read from the run folder, replacing the prose table | about 150 lines, tests no larger than the script | `jflow-next` | jflow · j-skills, after 1.1 | done 2026-11-09, j-skills [`43121e6`](https://github.com/johnviklund/j-skills/commit/43121e6), 11 of 11 Proof rows proved; 111 net script lines, tests +95, 7 sessions, 5 checks with the human allowing two past the cap |
| 1.3 | `jflow.py validate`: spec, newest receipt and Accepted lines have the right shape; `record` refuses invalid output before writing | about 80 lines | `jflow-validate` | jflow · j-skills; after 1.5 | done 2026-11-10, j-skills [`d55d0e1`](https://github.com/johnviklund/j-skills/commit/d55d0e1), 10 of 10 Proof rows proved; 5 sessions, 3 checks, 2 fix rounds; net code +106, tests +236, 49,996 bytes. Pushed on `jflow-claude-model-id`, not merged into `main` yet |
| 1.4 | Wait points as blockers in `next --json` | about 30 lines | `wait-points` | jflow · j-skills, after 1.2 | done 2026-11-09, j-skills [`2f8aaa8`](https://github.com/johnviklund/j-skills/commit/2f8aaa8), 9 of 9 Proof rows proved at [`ec7b101`](https://github.com/johnviklund/j-skills/commit/ec7b101); missing credentials use BLOCKED rows |
| 1.5 | conductor drives jflow from `next --json`. It runs each step on the seat and session that `jflow.py seat` and `flow.json` name, returns wait points to the human, and logs each decision in `run.jsonl`. Standard library only, Python 3.9 | conductor repo | `conductor-drives-jflow` | jflow · conductor, after 1.4 | done 2026-11-10, conductor [`cb37fc5`](https://github.com/johnviklund/conductor/commit/cb37fc5), 11 of 11 Proof rows proved; net code +234, tests +362, 8 sessions, 6 checks with the human allowing three past the cap. Claude steps need j-skills branch `jflow-claude-model-id` until it ships: Claude Code rejects jflow's default `claude-opus-5.5` |
| 1.6 | Delete `workflow` and the scripts only it uses | deletion | `delete-workflow` | plain · j-skills, after 1.5; the other suites still pass | open |
| 1.7 | conductor calls Jev through its own client at wait points, when a key is set and config allows it | about 60 lines | `conductor-jev` | jflow · conductor, after 1.5 | open |

The whole jflow skill, scripts included, stays under about 50 KB.

### Phase 2: hq as the factory definition

| # | Item | Where | Slug | Run | Status |
|---|---|---|---|---|---|
| 2.1 | Rename `needs-john` to `needs-human` in labels, `hq gate`, workflows and docs | hq | `needs-human-label` | jflow · hq; renaming the GitHub label waits for you | open |
| 2.2 | Replace `model_policy` with the three safety rules. `hq check routing` warns on a same-vendor pair. A seat change must cite a benchmark result | hq CLI, `DECISIONS.md` | `seat-rules` | jflow · hq | open |
| 2.3 | `projects/<name>/project.yml` with repos, owners, available models, data rules, lanes and seat overrides. Start with my-volvo-cars and oma-space-launch, so two projects exist from day one | hq | `project-files` | jflow · hq | done 2026-11-08, hq [`ab581f9`](https://github.com/johnviklund/hq/commit/ab581f9), 8 of 8 Proof rows proved |
| 2.4 | Lanes in hq config, with `hq route --suggest` returning a lane | hq CLI | `lanes` | jflow · hq, after 2.3 | open |
| 2.5 | `hq skills install` writes jflow's `config.json` per project. This replaces the `hq-models` overlay | hq CLI | `jflow-config-install` | jflow · hq, after 1.1 and 2.3 | open |
| 2.6 | Move the j-skills pin to v4 through an `eval` issue, and swap `workflow` for `jflow` | hq | `j-skills-v4-pin` | eval issue · hq, after 1.6 | open |
| 2.7 | `hq jflow pr <slug>` builds the PR body from the spec and the newest receipt. `hq jflow review <slug>` posts the receipt as a `REVIEW` line | hq CLI, about 150 lines | `hq-jflow-pr` | jflow · hq | open |
| 2.8 | The first jflow run started by conductor from hq, on a my-volvo-cars task, with the human at the spec | my-volvo-cars | the task's own slug | conductor · my-volvo-cars, after 1.5 and 2.3 | open |
| 2.9 | Roles in hq `agents/` and harnesses in `harnesses/`, moved from `routing.yml` and `TEAM.md`. Each project's roster fills roles with seats, gives a reason for each change from the defaults, and lists its tools and secret names. `hq check` rejects a secret value | hq | `project-roster` | jflow · hq, after 2.2 and 2.3 | open |
| 2.10 | `hq feed [--project]` and `hq queue [--person]`, built from GitHub and `run.jsonl`. CLI only | hq CLI | `hq-feed` | jflow · hq, after 1.4 and 2.3 | open |
| 2.11 | Every `/approve`, `/reject` and wait-point answer is recorded with its reason, as JSON lines in hq | hq | `queue-decisions` | jflow · hq, after 2.1 | open |
| 2.12 | `hq run <role> --project <name> --slug <slug>` starts a step in the seat's harness, by session, mention or webhook. Session runners first: Claude Code, Codex and Copilot CLI | hq CLI | `hq-run` | jflow · hq, after 2.9 | open |
| 2.13 | `hq wake <project>`, and a GitHub Actions cron that wakes each project's foreman | hq | `hq-wake` | jflow · hq, after 2.12 | open |

### Phase 3: scoreboard and learning

| # | Item | Where | Slug | Run |
|---|---|---|---|---|
| 3.1 | `hq scores index` grows 0.9: it reads `run.jsonl` from project repos and judge scores from `scores/`, and builds `.hq/scores.db` | hq CLI | `scores-index` | jflow · hq |
| 3.2 | Code scorers in `scorers/`, and the scorecard page generated from the index | hq | `code-scorers` | jflow · hq, after 3.1 |
| 3.3 | Replay benchmark in `benchmarks/`, grown from 0.11, required for any seat change | hq, j-skills evals | `replay-benchmark` | jflow · hq, after 0.11 |
| 3.4 | Escaped-defect sweep seven days after `done`, run by a schedule, filling the 0.10 log | hq | `defect-sweep` | jflow · hq, after 0.10 |
| 3.5 | First judge scorer, redundant tests, calibrated on about ten graded runs | hq | `redundant-tests-scorer` | jflow · hq, once you have graded the ten runs |
| 3.6 | `retro` and `memory.compact` read `run.jsonl` and the scores | j-skills | `retro-reads-scores` | jflow · j-skills, after 3.1 |
| 3.7 | A scheduled agent proposes skill and seat changes as PRs from scores, retros and hq-brain's research and lessons | hq | `improve-agent` | jflow · hq, after 3.2 |
| 3.8 | hq-brain pages get a kind and a scope. Its index also reads every project's `memory/`, and one search spans all of them, each hit naming its kind, scope and project | hq-brain | `knowledge-scope` | jflow · hq-brain, after 2.3 |
| 3.9 | Move hq `learnings/` into hq-brain `wiki/lessons/`. `hq learn` calls hq-brain's script, and its report lists project memory pages a second project also hit, as promotion candidates | hq, hq-brain | `brain-lessons` | jflow · hq-brain, after 3.8 |
| 3.10 | The dream pass also reads queue decisions and writes `wiki/people/<handle>.md`. The corrections-per-change scorer measures whether it helps | hq-brain | `preferences` | jflow · hq-brain, after 2.11 and 3.14 |
| 3.11 | A project's own eval suites, such as my-volvo-cars' owner set, are registered in its project folder and scored into the shared index | hq | `project-evals` | jflow · hq, after 3.1 |
| 3.12 | Brain eval: about 20 questions from our own runs, answered with and without hq-brain. It also reports the brain's size against its sources | hq-brain | `brain-eval` | plain · hq-brain, after 3.8 |
| 3.13 | Export finished sessions from Claude Code, Codex and T3 Code into one local folder per machine, with secrets redacted. Never committed | hq-brain script | `session-export` | jflow · hq-brain |
| 3.14 | The dream pass: lead, analyzers and organizer as Claude Code subagents on a subscription. It reads the exported sessions and run folders, and opens PRs to hq-brain and the project repos. Start by hand on my-volvo-cars sessions, and schedule it nightly only once the brain eval shows a gain | hq-brain | `dream` | jflow · hq-brain, after 3.9, 3.12 and 3.13 |

### Phase 4: hq launches work

Start when Phase 3 shows at least five hq runs with no escaped defect that lost data or showed wrong
data as correct.

| # | Item | Slug | Run |
|---|---|---|---|
| 4.1 | After the human approves a spec, scheduled hq agents run build and check through HANDOFF comments. Fixes go back to the builder with `notes.md` as its memory | `hq-runs-build-check` | jflow · hq |
| 4.2 | Measure fixes in a fresh session against fixes in a resumed one. Ray Amjad's replay found same-session fixes better and 38% cheaper, on 10 PRs | `fix-session-replay` | plain · j-skills-evals |
| 4.3 | Jev picks lanes at triage without asking, above its threshold | `jev-triage` | jflow · hq, after 2.4 |
| 4.4 | Grok Bot sends spec approvals and blocked runs to the human as chat cards | `grok-cards` | jflow · hq |
| 4.5 | A local web UI over GitHub and `.hq/scores.db`: feed, queue, runs, projects, scores and benchmarks. The queue page shows each item's receipt, screenshots and video, and clears items in batches with keyboard shortcuts. It writes nothing except the same `/approve` and `/reject` comments a human would post | `web-ui` | jflow · the repo chosen at its spec, after 2.10 |
| 4.6 | The `foreman` skill. Woken by a schedule or a GitHub event, it takes the project's next issue, picks the lane, drives the run with `hq run`, posts to the feed and sends wait points to the queue | `foreman` | jflow · conductor, after 1.5, 2.10 and 2.13 |
| 4.7 | The `conductor` skill as the one chat the human uses, in any interface. It routes requests to the right foreman, ranks the queue across projects and writes a daily brief. It uses only the hq CLI and GitHub | `conductor-hq` | jflow · conductor, after 4.6 |

The spec stays a live session with the human in every phase.

### Phase 5: a team instance at work

Start when the conductor and two foremen have run personal projects for four weeks with
no escaped defect that lost data or showed wrong data as correct.

| # | Item | Slug | Run |
|---|---|---|---|
| 5.1 | Split engine from instance: the hq CLI installs as a versioned tool, the instance repo keeps only definition and data, and `hq init` starts one from a template | `engine-split` | jflow · hq |
| 5.2 | hq runs on Python 3.9, or installs its own Python with uv | `hq-py39` | jflow · hq |
| 5.3 | A queue per person, owners per project, and CODEOWNERS on each project folder | `per-person-queues` | jflow · hq, after 5.1 |
| 5.4 | A work instance with the human and one teammate on one work repo, inside work's data rules | `work-pilot` | plain · the work instance, after 5.3 |

## Not building

- Cloud orchestration, sandboxes or a control plane. One developer on subscriptions does not need
  them. Revisit at 5.4, if a team does.
- A general workflow engine, or a triage step inside jflow.
- A second review pass on every run. It runs only in the "jflow plus review" lane.
- Auto-fix or auto-release after shipping.
- Dollars per PR. On subscriptions, sessions, checks and cycle time are what can be measured.
- A web UI that writes anything except the GitHub comments a human would post.

## Open questions

Is git the right home for hq-brain's pages? Recommended yes, with transcripts kept off git: see
[Storage](#storage-why-git-and-where-it-stops). conductor installs as today, with
`npx skills add johnviklund/conductor`, and the work laptop needs no hq.

## Risks

- **Machinery creep.** The scripts, scorers and hq adapters are the same kind of code that grew
  `workflow` to 836 KB. The budgets above are the guard. Build Phase 1 with jflow itself, so it pays
  its own session cost.
- **Small samples.** Every number here comes from one to eight runs. The exam ran each arm once.
- **Untested checkers.** Astra and Fable have not driven a real app as checker. Item 0.6 and the
  first hq runs test that, so name the fallback in config before they start.
- **Noisy judge scorers.** A judge that is not calibrated measures its own taste. Seats must not move
  on judge scores alone.
- **Work data.** cx-intelligence runs are work data. They inform the trial verdict on the work
  machine, but never enter j-skills, hq, the scoreboard or the replay seed.

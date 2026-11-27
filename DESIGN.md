# hq: design

How hq is built. The desired state is in [PRODUCT.md](PRODUCT.md), the decisions behind this design
and their reasons are in [DECISIONS.md](DECISIONS.md), and the order of the work is in
hq's [open issues](https://github.com/johnviklund/hq/issues), with the `next` label first. Item numbers
such as 1.5 refer to the old plan; done items in [ROADMAP_ARCHIVE.md](ROADMAP_ARCHIVE.md) end with them.

## The three parts

Three parts, each with one job, configured as versioned, deterministic code:

- **jflow** is the flow for a behaviour change: spec, build, check, done. It works in two modes:
  standalone **file mode** for solo repos, and **GitHub issue and PR mode** with worktrees for
  multiplayer repos. It runs in any CLI, including Copilot CLI across multiple model vendors on the
  work laptop.
- **conductor** is the foreman, the daily driver that starts work and moves it from step to step
  without someone watching each step. It stays in its own repo and runs with or without hq.
  Since item 1.5 it drives jflow: `conductor <slug>` runs each step headless in Claude Code, Codex,
  Copilot CLI or Antigravity (once added), and handles linked git worktrees.
- **hq** is the factory engine and definition. As a versioned engine it provides deterministic CLI
  rules for routing, lanes, Kanban board sync, PR proof receipts, scores and replays. Each
  **instance repo** (personal or work) holds only its own projects, harnesses, seats, scorers and
  data rules.

With one project, you talk to the conductor as that project's foreman. Once several projects run,
the same skill also works across them: one ranked queue and a daily brief. "Foreman" is a title the
conductor takes for one project, not a separate skill.
Any harness can fill any seat. See [Target state](#target-state-many-projects-one-conductor).

Code owns the flow and markdown owns the craft. A small script decides which step is next, checks
each step's output and writes the run record. The skill text says how to grill, build and attack.
Models are never fixed by rule. Seats change when a scored comparison on our own runs says so.

## Factory as code: Engine and Instance

Like Warp Factories, the factory is defined as declarative, versioned code in git so runs behave
deterministically and agents can propose PRs to improve the factory itself. To support both solo
personal use and multiplayer work without mixing data or workflows, the **engine** is separated from
each **instance**:

- **The engine** (`hq` CLI, `jflow`, `conductor`) is installable, Python 3.9+ compatible, and holds
  zero personal projects, personal names or venture-specific stages.
- **Personal instance** holds personal projects (`my-volvo-cars`, `oma-space-launch`), personal
  harnesses (Claude Code, Codex, Antigravity, Grok Bot, and Hermes Agent when installed), and the
  private **venture pipeline** as one configured use case running on the factory's `non-code` and
  `jflow` lanes.
- **Work instance** holds work projects and repos, routes multiple model vendors through Copilot
  CLI, syncs to a shared work GitHub Project Kanban, and enforces work's data rules with zero
  personal data.
- An instance repo is marked by `hq.yml` (`name`, `kind: work|personal`, `gate_label`,
  `gate_column`). `hq` finds it from `--root`, `$HQ_ROOT` or the current directory, never from its
  own install. The engine's gate defaults are `needs-human` / `Escalated`. A work instance
  borrows nothing from the shell: no `$HQ_BRAIN`, no `../hq-brain`, no `$HQ_CODE_DIRS`, and Jev
  stays off unless `hq.yml` says `jev: true`.

## Two jflow modes: file mode and GitHub issue/PR mode

`jflow` keeps one core loop (`spec -> build -> check -> done`) and runs in two modes configured per
repo or project:

| Aspect | File mode (solo standalone) | GitHub issue and PR mode (multiplayer) |
|---|---|---|
| Queue and priority | a roadmap file in the repo, or ad hoc slug | GitHub Issues and a shared GitHub Project Kanban across repos |
| Spec home | `.jflow/<slug>/spec.md` in git | GitHub Issue body, labelled `ready-for-agent` (inspired by `to-spec`) |
| Durable knowledge | Repo docs as needed | Grilling updates `DECISIONS.md` / ADRs and `GLOSSARY.md` in git (inspired by `grill-with-docs`) |
| Isolation | Current checkout | Dedicated branch and git worktree per issue |
| Proof and approval | Receipt committed, push at `done` | Pull Request (`Closes #N`) with clean code/tests/docs; spec link, newest receipt and human checks in PR body/comment |
| Ephemeral run state | `.jflow/<slug>/` tracked in git | Kept outside the PR diff (gitignored worktree state or local state dir); `run.jsonl` saved to local/instance scores |

Solo repos keep file mode by default so small projects stay fast with zero PR ceremony. Shared and
work repos use GitHub issue and PR mode so multiple humans and agents work in parallel worktrees on
the same repo, review clean diffs without `.jflow/` clutter, and share one Kanban across repos.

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
| Output shape: every row has a verdict, the receipt matches its template, the spec's `Serves` names a `PRODUCT.md` outcome | |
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
  [my-volvo-cars](projects/my-volvo-cars/project.yml) and
  [oma-space-launch](projects/oma-space-launch/project.yml). Business repos follow when they have code work.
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
- net lines of code, tests and docs, and tests per Proof row;
- slop: lint and type suppressions, unsafe casts and module mocks a run adds to Python and JS/TS
  code, read from its diff.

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
| Gate label for public or paid actions | `needs-human` | Done: label, `hq gate` and the workflows renamed |

## Target state: many projects, one conductor

With one project there is no layer across projects: you talk to the conductor as that project's
foreman. The shape below is for several projects, where the same skill also works across them.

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
| Project | One product: a repo, or repos that ship together | `projects/<name>/` in the instance | done, 2.3 |
| Conductor | The one agent the human talks to. Across several projects it routes requests to each project's foreman, ranks the queue and writes a daily brief. It never builds | the `conductor` skill and the hq CLI, in any harness | Grok Bot's cards do part of it |
| Foreman | One per project. It takes the project's issues, picks the lane, drives each run to done and sends decisions up | the `conductor` skill, in its foreman role for one project | conductor drives one run |
| Roles | builder, checker, designer, researcher, foreman, conductor: what the job is and which skill does it | defined once in hq `agents/` | `TEAM.md` roles |
| Harnesses | Claude Code, Codex, Antigravity, Copilot CLI (multi-vendor at work), Grok Bot, Hermes Agent: how a session starts and wakes | hq `harnesses/`, one file each | `TEAM.md` members, `routing.yml` |
| Seats | A role filled by a harness, a model and an effort | the instance defaults, and a project's roster with a reason for each change | `routing.yml`, `SKILL.md` |
| Tools and keys | MCP servers, the repo's `verify-*` skill, secret names | project config. Values stay in GitHub secrets or the machine's keychain | ad hoc |
| Board and feed | Everything active across repos, synced from labels and PR state | a GitHub Project Kanban (`hq board`) over each repo's open issues | `.github/workflows/board.yml` |
| Queue | Only what needs a specific human, with the evidence to decide | Kanban filtered by assignee and `needs-human`, plus PR review requests | the board's Escalated column |
| Scoreboard and benchmarks | Shared by all projects. Each project sees its own slice | hq `scores/`, `benchmarks/`, `.hq/scores.db` | Phase 3 |

### Agents in any harness

hq already describes each agent as harness, model and role (`TEAM.md`). The target state keeps that
and makes every part replaceable. A role says what the job is. A harness is the program that runs it:
Claude Code, Codex, Antigravity, Copilot CLI, Grok Bot or Hermes Agent. At work, Copilot CLI routes
multiple model vendors (such as Anthropic, OpenAI and Google) through one CLI using `conductor`'s
vendor-to-CLI map; at home, each vendor can use its own CLI. A seat puts a harness and a model at an
effort level into a role, and the scoreboard scores seats, so a harness wins a seat the same way a
model does.

What makes harnesses swappable is one contract, the same for all of them:

- **In:** the GitHub issue (or local spec in file mode), the repo's `AGENTS.md`, `DECISIONS.md` and
  `GLOSSARY.md`, the skill for the role, and the run state.
- **Out:** clean commits on a branch/worktree, a PR with the proof receipt, `run.jsonl` lines, and
  label/Kanban updates.
- **Asking a human:** the `needs-human` label or PR review request, which puts the item in the
  assignee's queue.

Any harness that can read an issue and push a branch can take a seat. The conductor talks to foremen
the same way, through GitHub and the hq CLI, never through one interface's own tools. T3 Code's
threads and schedules are a speed-up when present, so the conductor also runs in Herdr, VS Code or a
plain terminal.

Harnesses wake in one of four ways, and `harnesses/<name>.yml` says which:

| Wake | How | Harnesses |
|---|---|---|
| Session | A runner starts it headless in a worktree: `claude -p`, `codex exec`, `copilot -p`, Antigravity, or a T3 Code thread | Claude Code, Codex, Antigravity, Copilot CLI (multi-vendor) |
| Mention | An `@claude` or `@codex` comment on an issue or PR starts the vendor's GitHub app | Claude Code, Codex |
| Webhook | A GitHub event reaches an agent on a machine, which acts through `gh` | Hermes Agent (when installed) |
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

### For a team (first-stage target)

Work multiplayer is a first-stage requirement alongside solo personal use:

- The engine, meaning the hq CLI, jflow and conductor, installs as a versioned tool. An instance
  repo holds only definition and data. A team starts from an instance template with `hq init`.
- Multiple humans work on the same repo and across multiple repos through GitHub Issues, PRs,
  isolated worktrees and a shared GitHub Project Kanban.
- Each person sees their own queue via Kanban assignee filters and PR review requests; the board
  and scoreboard are shared within the instance.
- A project names its human owners, and its config changes only through PRs they approve.
- The work laptop runs Python 3.9.6, and hq runs on Python 3.9 and later; CI runs the tests on 3.9
  too (`hq-py39`).

Decisions 13 to 15 and the 2026-11-23 decision settled the names, projects, preferences, dual-mode
`jflow` and the Engine/Instance split.

## UI

hq builds no custom web portal. In multiplayer and factory projects, GitHub Issues, pull requests
and a GitHub Project Kanban are the visual queue and review UI. The roadmap page is a view rebuilt
from `PRODUCT.md`, this file and hq's open issues.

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

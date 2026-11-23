# Roadmap
Updated: 2026-11-23

What to build next, and why. Each item names the outcome it moves in [PRODUCT.md](PRODUCT.md); how
hq is built is in [DESIGN.md](DESIGN.md). Done items are in [ROADMAP_ARCHIVE.md](ROADMAP_ARCHIVE.md).
Each heading ends with the item's old number from the plan, which DESIGN.md and DECISIONS.md use.

Trial: the three step-8 runs finished on 7 Nov with 3, 3 and 5 sessions. Verdict, 16 Nov: jflow
stays, and workflow goes once what other skills still need from it has moved.

Each item has a size budget, because `workflow` grew by building rules for itself. If an item needs
more than its budget, stop and ask whether it is needed. Work multiplayer (Engine/Instance split,
Python 3.9 support, GitHub Issue/PR/worktree mode, Copilot CLI verification and GitHub Project
Kanban) is now first-stage work alongside solo personal use, not gated behind Phase 5. Two gates
remain: Phase 2 machinery items wait for first-hq-run so real use shows which machinery is worth
building, and Phase 4 unattended launch items wait for five hq runs with no escaped defect that lost
data or showed wrong data as correct, plus sandboxed-runs. jflow items never wait for hq: jflow also
runs standalone in file mode on small solo repos.

Start the session in the repo the item's `Run` line names, and link `ROADMAP.md` by its URL, never
a local path, because j-skills is public. Items that run in j-skills, such as delete-workflow and
escaped-defects, live in [j-skills' ROADMAP.md](https://github.com/johnviklund/j-skills/blob/main/ROADMAP.md)
and start there with `jflow spec <slug>`; an item here that waits for one of them notes it in
`Why now`.

- **jflow** (most items): a fresh session in that repo, sent
  `jflow spec <slug>: roadmap item <slug> in https://github.com/johnviklund/hq/blob/main/ROADMAP.md`.
  The spec session reads the item and its budget and asks you the rest. Every later step takes only
  the slug, as its card says.
- **plain**: one session in that repo, sent
  `jflow spec <slug>: roadmap item <slug> in <that URL>`, for work with nothing to prove on a
  running app: a data file, an eval run or a deletion. Spec, build and check may share that session.
- **eval issue**: an hq issue of type `eval`, per `WORKFLOW.md` §12. Moving a skill pin is a harness
  upgrade.
- **conductor**: `conductor <slug>` in the product repo. It runs every step after the spec and
  stops when you must decide.

When an item ships, set its Status to `done <date> <sha>`, and `roadmap tidy` moves it to the
archive.

## Next up
1. engine-split · separates the deterministic code-defined engine from personal data so a work instance can install cleanly
2. hq-py39 · unblocks running the hq CLI on the work laptop's Python 3.9.6
3. jflow-issue-pr-mode · lets multiplayer repos run from GitHub Issues into worktrees and clean PRs while solo repos keep file mode
4. copilot-work-probe · verifies conductor's Copilot CLI flags across multiple model vendors on the work laptop
5. first-hq-run · proves one full issue-to-PR conductor run end to end and unblocks Phase 2

## Features

### kanban-queue · GitHub Project Kanban replaces ROADMAP.md for live multiplayer queues · new

- **Status:** open
- **Problem:** `ROADMAP.md` holds `Next up` and sections in one file per repo, which causes merge
  conflicts with multiple humans and cannot span multiple repos, while `hq board` still maps only
  the old venture columns and `needs-john`.
- **Impact:** replaces `ROADMAP.md` queues with one multi-repo GitHub Project Kanban filterable by
  human assignee, removing custom web-portal scope.
- **Why now:** needed for multiplayer work across multiple repos alongside `jflow-issue-pr-mode`.
- **Solved when:** `hq board` and its workflow sync issues and PRs across repos into deterministic
  Kanban columns (`Backlog`, `Ready`, `In Progress`, `Needs Human`, `Done`) driven by labels such as
  `ready-for-agent` and `needs-human`, with assignee views per human.
- **Out of scope:** building a custom web UI; GitHub Projects is the UI.
- **Budget:** about 80 lines
- **Run:** jflow · hq
- **Serves:** One queue for what needs you
- **After:** none
- **Open for spec:** which exact Kanban columns and label mappings work best for both personal and
  work GitHub orgs?

### first-hq-run · conductor starts a jflow run from an hq issue · 2.8

- **Status:** open
- **Problem:** conductor drives jflow, and hq knows its projects, but no run has started from an hq
  issue yet. Until one does, nothing in Phases 2 to 4 has been tried end to end.
- **Impact:** proves one full `conductor` run from an `hq` issue and unblocks all Phase 2 items.
- **Solved when:** a my-volvo-cars task goes from an hq issue through spec, build, check and done,
  with the human at the spec and conductor running the rest.
- **Budget:** one run
- **Run:** conductor · my-volvo-cars
- **Serves:** A foreman per project
- **After:** conductor-drives-jflow, project-files
- **Open for spec:** which my-volvo-cars task; the slug is the task's own

### per-person-queues · a queue per person and owners per project · 5.3

- **Status:** open
- **Problem:** hq assumes one owner and one queue, which does not work when multiple humans share
  the same repo and multiple repos at work.
- **Impact:** separates queues and ownership per teammate so a team shares one instance and Kanban
  without collisions.
- **Why now:** multiplayer work is now first-stage work and waits only on `engine-split` and
  `kanban-queue`.
- **Solved when:** each person sees their own queue by assignee, each project names its owners, and
  CODEOWNERS covers each project folder.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A team instance at work
- **After:** engine-split, kanban-queue

### work-pilot · a work instance with one teammate · 5.4

- **Status:** open
- **Problem:** hq has only run personal projects, so it is unknown whether the engine works for
  multiple humans across work repos through Copilot CLI and GitHub Issues/PRs inside work's data
  rules.
- **Impact:** proves the multiplayer work factory with a second person inside work data rules before
  wider team rollout.
- **Why now:** unblocked from Phase 5 so work validation starts as soon as the work prerequisites
  land.
- **Solved when:** the human and one teammate run work repos through a work instance using Copilot
  CLI, GitHub Issues, worktrees, PRs and a shared Kanban, inside work's data rules.
- **Budget:** not set
- **Run:** plain · the work instance
- **Serves:** A team instance at work
- **After:** engine-split, hq-py39, jflow-issue-pr-mode, copilot-work-probe, per-person-queues

### hq-jflow-pr · the PR body and review come from the run · 2.7

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** hq's PR and `REVIEW` comment are written by hand, while the spec and the newest
  receipt already hold what a reviewer needs.
- **Impact:** removes manual PR body and `REVIEW` writing on every `hq` run; no run has timed those
  minutes yet.
- **Solved when:** `hq jflow pr <slug>` builds the PR body from the spec and the newest receipt,
  and `hq jflow review <slug>` posts the receipt as a `REVIEW` line.
- **Budget:** about 150 lines
- **Run:** jflow · hq
- **Serves:** Every change proved

### hq-feed · optional CLI feed and queue summary across projects · 2.10

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** checking what needs attention from the terminal still means opening GitHub, while
  `run.jsonl` and GitHub issues hold the state.
- **Impact:** gives terminal users a one-command summary across projects alongside the GitHub
  Project Kanban.
- **Solved when:** `hq feed [--project]` and `hq queue [--person]` print the feed and the queue,
  built from GitHub and `run.jsonl`.
- **Out of scope:** any UI; GitHub Project Kanban is the visual board.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** One queue for what needs you
- **After:** wait-points, project-files

### jev-triage · Jev picks the lane without asking · 4.3

- **Status:** blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
- **Problem:** every task waits for a person to pick its lane, though small work could skip jflow.
- **Impact:** skips `jflow` overhead on small tasks when Jev is confident; no count of direct-lane
  tasks exists yet.
- **Solved when:** Jev picks lanes at triage without asking whenever its confidence is above its
  threshold, and below it the task takes the heavier lane or goes to the human.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A foreman per project
- **After:** lanes

### grok-cards · spec approvals and blocked runs reach the human as chat cards · 4.4

- **Status:** blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
- **Problem:** the human learns about a spec waiting for approval or a blocked run only by checking.
- **Impact:** sends spec approvals and blocked runs to chat so blocked runs do not sit unseen until
  the next manual check.
- **Solved when:** Grok Bot sends spec approvals and blocked runs to the human as chat cards.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** One queue for what needs you

### foreman · a foreman takes the project's next issue and drives it unattended · 4.6

- **Status:** blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
- **Problem:** work starts only when the human starts it, one project at a time, after spec approval
  a person still starts build and check by hand, and a crashed or stalled unattended run would leave
  its claimed issue stuck in progress.
- **Impact:** starts and drives each project's next run without a person launching build, check or
  the next issue by hand, and prevents stalled runs from wedging the queue.
- **Solved when:** the conductor, as the project's foreman and woken by a schedule or a GitHub
  event, takes the project's next ready issue with an expiring lease it renews while working, picks
  the lane, drives build, check and fix unattended in an isolated worktree after spec approval with
  `hq run`, opens a PR and updates the Kanban queue.
- **Budget:** not set
- **Run:** jflow · conductor
- **Serves:** A foreman per project
- **After:** conductor-drives-jflow, hq-wake, sandboxed-runs
- **Open for spec:** would a Claude Code project, whose threads run jflow steps, do this for Claude
  seats? Try one real item through a project and compare sessions and corrections with a
  conductor run before building.

### conductor-hq · conductor is the one chat the human uses · 4.7

- **Status:** blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
- **Problem:** with a foreman per project, the human would talk to several agents and rank their
  queues by hand.
- **Impact:** collapses project foremen into one chat, one ranked queue and one daily brief across
  projects.
- **Solved when:** conductor routes requests to the right foreman, ranks the queue across projects
  and writes a daily brief, using only the hq CLI and GitHub, in any interface.
- **Budget:** not set
- **Run:** jflow · conductor
- **Serves:** One queue for what needs you
- **After:** foreman
- **Open for spec:** would a Claude Code project, whose threads run jflow steps, do this for Claude
  seats? Try one real item through a project and compare sessions and corrections with a
  conductor run before building.

## Architecture

### engine-split · the hq CLI installs as a versioned, code-configured engine · 5.1

- **Status:** open
- **Problem:** hq's engine and personal instance data (including venture workflows and personal
  projects) share one repo, so a work instance means a fork.
- **Impact:** lets both personal and work instances install one versioned, deterministic engine from
  a template without forking `hq`, unblocking `per-person-queues` and `work-pilot`.
- **Why now:** needed immediately to run a clean work instance without personal data or venture
  coupling.
- **Solved when:** the hq CLI installs as a versioned tool, an instance repo keeps only declarative
  code config and data, and `hq init` starts a personal or work instance from a template.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A team instance at work
- **After:** none

### hq-py39 · hq runs on the work laptop's Python · 5.2

- **Status:** open
- **Problem:** `pyproject.toml` requires Python 3.10 or later, and the work laptop runs 3.9.6.
- **Impact:** lets `hq` run on the work laptop's Python 3.9.6 instead of failing on the 3.10
  requirement.
- **Why now:** blocks installing and running `hq` on the work laptop today.
- **Solved when:** hq runs on Python 3.9, or installs its own Python with uv.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A team instance at work
- **After:** none

### jflow-issue-pr-mode · jflow supports both solo file mode and GitHub issue/PR mode · new

- **Status:** open
- **Problem:** `jflow` today commits `.jflow/<slug>/` files into the repo checkout and pushes
  straight to a branch, which works for solo repos but causes collisions and review noise in
  multiplayer work repos that require GitHub Issues, branches/worktrees and clean PRs.
- **Impact:** lets small solo repos stay in lightweight file mode while shared and work repos run
  from GitHub Issues into isolated worktrees and clean PRs with zero `.jflow/` files in teammates'
  diffs.
- **Why now:** blocks multiplayer work adoption where Issues, PRs and clean diffs are mandatory.
- **Solved when:** a repo config selects `file` mode (current default) or `github` mode; in `github`
  mode `jflow spec` publishes the spec and Proof table to a GitHub Issue (`ready-for-agent`) and
  updates durable repo docs (`DECISIONS.md`, `GLOSSARY.md`) when needed, `build`/`check` run in a
  dedicated branch and git worktree with ephemeral `.jflow/` state kept out of the PR diff, and
  `done` opens or updates a PR (`Closes #N`) with the proof receipt and open human checks in the PR
  body or comment.
- **Out of scope:** removing solo file mode; small personal projects keep it as the default.
- **Budget:** about 150 lines plus skill text
- **Run:** jflow · j-skills
- **Serves:** Every change proved
- **After:** none
- **Open for spec:** should ephemeral `.jflow/` state live gitignored inside the worktree or under
  `~/.local/state/jflow/<repo>/<issue>/`, and should `jflow.py` store the issue spec hash locally to
  detect edits after `Base`?

### knowledge-scope · one search across hq-brain and every project's memory · 3.8

- **Status:** open
- **Problem:** hq-brain and each project's `memory/` are searched separately, and a hit does not
  say what kind of page it is or which project it came from.
- **Impact:** one search spans `hq-brain` and every project's `memory/` with kind, scope and
  project on each hit instead of separate searches.
- **Solved when:** hq-brain pages have a kind and a scope, its index also reads every project's
  `memory/`, and one search spans all of them, each hit naming its kind, scope and project.
- **Budget:** not set
- **Run:** jflow · hq-brain
- **Serves:** Learning that compounds
- **After:** project-files

### seat-rules · three safety rules replace model_policy · 2.2

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** `model_policy` in `routing.yml` and `cli/hq.py` fixes model rules, while decision 1
  says only three safety rules stay fixed and seats change only through a scored comparison.
- **Impact:** removes fixed `model_policy` rules so every seat change cites a benchmark result and
  same-vendor builder and checker raise a warning.
- **Solved when:** `model_policy` is gone, the three safety rules are in place, `hq check routing`
  warns on a same-vendor builder and checker, and a seat change must cite a benchmark result.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Any harness, any model

### lanes · hq suggests a lane for each task · 2.4

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** every task goes through jflow, though typos, config and docs need only one session
  and CI. The plan's Lanes section defines five lanes, and nothing in hq knows them yet.
- **Impact:** gives `hq route --suggest` all five lanes so small work can take the direct lane
  instead of full `jflow`.
- **Solved when:** lanes live in hq config, and `hq route --suggest` returns a lane for a task.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A foreman per project
- **After:** project-files

### project-seats · a project's roster sets its seats, and hq writes jflow's config from it · 2.5 and 2.9

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** seats would come from four places: jflow's `config.json`, the seat overrides in
  `project.yml`, a per-project install step and a roster. Roles and harnesses also sit in
  `routing.yml` and `TEAM.md`.
- **Impact:** collapses four seat config sources into one project roster and rejects secret values
  in `hq check`.
- **Solved when:** roles live in hq `agents/` and harnesses in `harnesses/`; each project's roster
  fills roles with seats, gives a reason for each change from the defaults, and lists its tools and
  secret names; `hq skills install` writes jflow's `config.json` per project from it; `hq check`
  rejects a secret value.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Any harness, any model
- **After:** jflow-config, project-files, seat-rules

### queue-decisions · every queue answer is recorded with its reason · 2.11

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** `/approve`, `/reject` and wait-point answers leave no record of why, so nothing can
  learn from them.
- **Impact:** records every `/approve`, `/reject` and wait-point answer with its reason, unblocking
  `corrections-scorer` and `preferences`.
- **Solved when:** every `/approve`, `/reject` and wait-point answer is stored with its reason as
  JSON lines in hq.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** One queue for what needs you
- **After:** needs-human-label

### hq-run · hq starts a step in the seat's harness · 2.12

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** each step starts only when a person opens a session in the right CLI.
- **Impact:** starts any step in Claude Code, Codex, Antigravity or Copilot CLI from one command
  instead of opening each CLI by hand.
- **Solved when:** `hq run <role> --project <name> --slug <slug>` starts a step in the seat's
  harness by session or mention, with session runners for Claude Code, Codex, Antigravity and
  Copilot CLI (supporting multiple model vendors through one CLI at work) first.
- **Out of scope:** webhook runners for Hermes Agent until Hermes Agent is installed.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A foreman per project
- **After:** project-seats

### hq-wake · a schedule wakes each project's foreman · 2.13

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** nothing starts a project's work unless a person does, and a stalled unattended claim
  would stay stuck in progress unless something checks its lease.
- **Impact:** wakes each project's foreman on a schedule so idle issues do not wait for a person to
  remember them, and reclaims stalled runs automatically.
- **Solved when:** `hq wake <project>` exists, a GitHub Actions cron wakes each project's foreman,
  and `hq wake` returns any issue whose unattended lease has expired to `Ready` or `Needs Human`.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** A foreman per project
- **After:** hq-run
- **Open for spec:** where should the lease timestamp live (issue comment, label or project field)
  and what lease duration fits a `conductor` step?

### sandboxed-runs · an unattended step is confined to its repo and named hosts · new

- **Status:** blocked: waits for five hq runs, which show what each project's steps need to reach
- **Problem:** once hq starts runs with nobody watching, each step runs code nobody here wrote,
  such as dependencies and scripts an agent wrote, with the whole machine in reach. In a probe on
  17 Nov a Codex step under conductor's flags read `~/.ssh` and the `gh` login and reached any
  host, and Claude steps run with no sandbox at all.
- **Impact:** the worst case of an unattended step shrinks from the machine and its keys to one
  repo.
- **Why now:** waiting costs nothing while the human starts every run; it blocks the items that
  start runs without one.
- **Solved when:** in a conductor run, a step on each seat's CLI cannot write outside the repo,
  read `~/.ssh` or the GitHub login, or reach a host the project did not list, and check still
  proves the change on the real app.
- **Out of scope:** cloud sessions, containers and any sandbox hq builds itself; this uses what
  each CLI ships.
- **Budget:** about 80 lines and one trial run
- **Run:** jflow · conductor
- **Serves:** A foreman per project
- **After:** codex-seat-commits
- **Open for spec:** the 17 Nov probe found six things to settle. Claude needs `strictAllowlist`,
  or the model adds hosts to its own command. Inside Claude's sandbox 11 placeholder files show as
  untracked and `git add -A` fails. Each command gets a private localhost, so the app must start
  and be driven in one command. No GitHub login is in reach, so who pushes at done? Chromium needed
  `--no-sandbox` and all Unix sockets allowed; is a narrower list enough? How do Antigravity and
  Copilot sandbox steps? Where does a project list its hosts, writable caches and local ports?

## Tooling

### copilot-work-probe · verify conductor's Copilot CLI runner across model vendors · new

- **Status:** open
- **Problem:** `conductor.py` includes `copilot -p` flags, but they have never been live-probed
  across multiple model vendors on the work laptop; the 17 Nov Codex probe caught a blocking `.git`
  read-only bug that unit tests missed.
- **Impact:** catches any Copilot CLI flag, model-ID, session-resume or worktree-commit failure
  before `work-pilot` starts.
- **Why now:** work uses Copilot CLI for all model vendors, so `work-pilot` depends on it working
  reliably.
- **Solved when:** on the work laptop, a throwaway worktree run drives build on one vendor and check
  on another vendor through Copilot CLI with `conductor.py`, commits cleanly, resumes the builder
  session on fix, and fixes any broken flag in `conductor.py`.
- **Out of scope:** copying any work repo data off the work laptop; host allowlists belong to
  `sandboxed-runs`.
- **Budget:** one probe plus about 20 lines if flags need adjustment
- **Run:** plain · conductor
- **Serves:** Any harness, any model
- **After:** none
- **Open for spec:** which exact model IDs and `--reasoning-effort` values work in the work Copilot
  CLI, and does Copilot CLI offer any filesystem/host sandbox flag?

### antigravity-harness · conductor drives jflow steps on Antigravity seats · new

- **Status:** open
- **Problem:** Antigravity is one of the three harnesses available at home today alongside Codex and
  Claude, while `conductor.py` supports only `claude`, `codex` and `copilot`.
- **Impact:** lets `conductor` drive `jflow` steps on Antigravity seats alongside Claude and Codex,
  covering all three installed personal harnesses.
- **Why now:** Antigravity is installed now, while Hermes Agent is not yet installed.
- **Solved when:** `conductor` runs a `jflow` step headless on an Antigravity seat from config and
  logs its session in `run.jsonl`.
- **Out of scope:** Hermes Agent support, which waits until Hermes Agent is installed, and host
  allowlists, which belong to `sandboxed-runs`.
- **Budget:** about 40 lines
- **Run:** jflow · conductor
- **Serves:** Any harness, any model
- **After:** none
- **Open for spec:** which Antigravity CLI flags handle headless runs, session resume, model
  selection and sandboxing?

### conductor-jev · conductor asks Jev at wait points · 1.7

- **Status:** open
- **Problem:** conductor stops for the human at every wait point, though many have a safe default.
- **Impact:** answers safe wait points automatically so the human stops approving routine defaults;
  no count of wait points per run exists yet.
- **Solved when:** at a wait point, conductor asks Jev through its own client when a key is set and
  config allows it, and below Jev's threshold or without a key it asks the human.
- **Budget:** about 60 lines
- **Run:** jflow · conductor
- **Serves:** One queue for what needs you
- **After:** conductor-drives-jflow

### session-export · finished sessions in one local folder per machine · 3.13

- **Status:** open
- **Problem:** sessions from Claude Code, Codex, Antigravity and T3 Code sit in separate places,
  and Claude Code deletes them after 30 days by default.
- **Impact:** copies Claude Code, Codex, Antigravity and T3 Code sessions into one redacted local
  folder before Claude's 30-day expiry deletes them.
- **Solved when:** finished sessions from Claude Code, Codex, Antigravity and T3 Code are exported
  into one local folder per machine, with secrets redacted.
- **Out of scope:** committing them anywhere.
- **Budget:** not set
- **Run:** jflow · hq-brain
- **Serves:** Learning that compounds

### brain-lessons · lessons move into hq-brain · 3.9

- **Status:** open
- **Problem:** lessons sit in hq `learnings/` and in each project's `memory/`, so a lesson two
  projects both hit is never seen as shared.
- **Impact:** surfaces lessons hit by two projects as shared promotion candidates instead of
  leaving them isolated in separate repos.
- **Solved when:** hq `learnings/` is in hq-brain `wiki/lessons/`, `hq learn` calls hq-brain's
  script, and its report lists project memory pages that a second project also hit, as candidates
  for promotion.
- **Budget:** not set
- **Run:** jflow · hq-brain
- **Serves:** Learning that compounds
- **After:** knowledge-scope

### improve-agent · a scheduled agent proposes skill and seat changes · 3.7

- **Status:** open
- **Problem:** skill and seat changes come only from a person reading retros and scores.
- **Impact:** turns scores, retros and `hq-brain` lessons into reviewable PRs instead of waiting
  for manual reading.
- **Solved when:** a scheduled agent opens PRs for skill and seat changes from scores, retros and
  hq-brain's research and lessons, and a person merges.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Learning that compounds
- **After:** code-scorers

### dream · a pass that learns from sessions and opens PRs · 3.14

- **Status:** open
- **Problem:** what sessions teach is lost unless a person runs retro and writes it down.
- **Impact:** captures lessons missed during live sessions into reviewed PRs; Anthropic's
  25-question benchmark saw wiki plus search reach 61% versus 53% for search alone.
- **Solved when:** a subscription pass on any supported harness runs lead, analyzers and organizer
  over the exported sessions and run folders, and opens PRs to hq-brain and the project repos.
- **Out of scope:** a nightly schedule until the brain eval shows a gain.
- **Budget:** not set
- **Run:** jflow · hq-brain
- **Serves:** Learning that compounds
- **After:** brain-lessons, brain-eval, session-export
- **Open for spec:** start by hand on my-volvo-cars sessions; should the first version run on
  Claude Code subagents, Codex or Antigravity?

### preferences · the dream pass writes each person's preferences · 3.10

- **Status:** open
- **Problem:** what a person prefers shows in their queue decisions, but every session starts
  without it.
- **Impact:** feeds recorded queue decisions into later sessions to lower corrections per change,
  measured by `corrections-scorer`.
- **Solved when:** the dream pass also reads queue decisions and writes `wiki/people/<handle>.md`,
  and the corrections-per-change scorer measures whether it helps.
- **Budget:** not set
- **Run:** jflow · hq-brain
- **Serves:** Learning that compounds
- **After:** queue-decisions, dream

### needs-human-label · rename needs-john to needs-human · 2.1

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** decision 5 says no personal names in commands or labels, and 24 files outside
  history in hq still say `needs-john`, among them `labels.yml`, `routing.yml`, `WORKFLOW.md` and
  `cli/hq.py`.
- **Impact:** removes personal names from 24 files, labels and workflows, unblocking
  `queue-decisions` and team reuse.
- **Solved when:** labels, `hq gate`, workflows and docs say `needs-human`, and no file outside
  history says `needs-john`.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** One queue for what needs you
- **Open for spec:** renaming the GitHub label waits for the human

### j-skills-v4-pin · hq moves to j-skills v4 · 2.6

- **Status:** blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
- **Problem:** hq pins a j-skills version that uses workflow, so it keeps the old skill after v4
  ships.
- **Impact:** moves `hq` from pinned `j-skills` 2.3.0 and `workflow` to v4 and `jflow`.
- **Why now:** waits for `delete-workflow` in `j-skills` and for Phase 2 to open after
  `first-hq-run`.
- **Solved when:** an `eval` issue moves the j-skills pin to v4 and swaps workflow for jflow.
- **Budget:** not set
- **Run:** eval issue · hq
- **Serves:** Any harness, any model
- **After:** none

## Measurement

### replay-command · the replay runs on demand and records its cost · 0.11

- **Status:** open
- **Problem:** the first replay ran 76 checks and 76 judge sessions and recorded no cost, and it is
  not a command anyone can rerun.
- **Impact:** turns the 76-check replay into one repeatable command with token and minute cost
  columns plus a cheap subset pass.
- **Solved when:** one command runs the replay on demand, records tokens and minutes per arm next
  to the defects found, and takes a small subset for a cheap first pass.
- **Budget:** about 80 lines
- **Run:** jflow · j-skills-evals
- **Serves:** Every change proved
- **After:** replay-check

### keep-transcripts · keep session transcripts on every machine · 0.8

- **Status:** started
- **Problem:** Claude Code deletes transcripts after 30 days unless `cleanupPeriodDays` is set, and
  the trial and the dream pass read them.
- **Impact:** stops Claude Code from deleting transcripts after 30 days on remaining machines such
  as `old-mac-book`.
- **Solved when:** every machine keeps its transcripts for 365 days or has no expiry. The personal
  machine and the work laptop are done; `old-mac-book` and other machines are open.
- **Budget:** settings only
- **Run:** plain · each machine
- **Serves:** Learning that compounds

### scores-index · hq scores builds a local index · 3.1

- **Status:** open
- **Problem:** `hq scores` reads `run.jsonl` from a list of repos each time, and judge scores have
  nowhere to go.
- **Impact:** builds `.hq/scores.db` from `run.jsonl` and `scores/` so `code-scorers`,
  `project-evals` and `corrections-scorer` share one index.
- **Solved when:** `hq scores index` reads `run.jsonl` from project repos and judge scores from
  `scores/`, and builds `.hq/scores.db`.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Any harness, any model
- **After:** scores-v0

### replay-seed-work · known defects from finished work runs · 0.7

- **Status:** open
- **Problem:** the replay seed holds only personal runs, while the work repo's runs are the most
  complex and matter most for the verdict.
- **Impact:** adds known defects from complex work runs to a local seed on the work laptop without
  moving work data off it.
- **Solved when:** a separate seed lists known defects from finished work runs, with the commit
  each was found at, and stays on the work laptop.
- **Out of scope:** copying work data off the work laptop.
- **Budget:** one file
- **Run:** jflow · work laptop
- **Serves:** Every change proved
- **After:** replay-seed

### fix-session-replay · fixes in a fresh session or a resumed one · 4.2

- **Status:** open
- **Problem:** jflow sends fixes back to the builder's session, and that choice rests on someone
  else's numbers: Ray Amjad's replay found same-session fixes better and 38% cheaper, on 10 PRs.
- **Impact:** measures whether resumed fixes beat fresh sessions on our own runs; Ray Amjad's 10-PR
  replay found resumed fixes 38% cheaper.
- **Solved when:** a replay compares fixes in a fresh session against fixes in a resumed one on our
  runs.
- **Budget:** not set
- **Run:** plain · j-skills-evals
- **Serves:** Every change proved

### code-scorers · code scorers and a generated scorecard · 3.2

- **Status:** open
- **Problem:** the scores the plan lists, such as sessions, checks, fix rounds and escaped defects,
  are computed by hand for each verdict.
- **Impact:** computes sessions, checks, fix rounds and escaped defects automatically instead of by
  hand for each verdict.
- **Solved when:** code scorers live in `scorers/`, and the scorecard page is generated from the
  index.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Any harness, any model
- **After:** scores-index

### replay-benchmark · a replay benchmark gates every seat change · 3.3

- **Status:** open
- **Problem:** a seat or `check.md` change can lose defects that check used to find, and nothing
  catches it.
- **Impact:** gates every seat change on defect recall and cost so a swap cannot drop defects
  `check` used to catch.
- **Solved when:** a replay benchmark in `benchmarks/`, grown from replay-command, is required for
  any seat change.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Any harness, any model
- **After:** replay-command

### defect-sweep · a scheduled sweep for escaped defects · 3.4

- **Status:** open
- **Problem:** escaped defects are logged only when someone remembers to.
- **Impact:** logs escaped defects automatically seven days after `done` instead of relying on
  manual logging.
- **Why now:** waits for `escaped-defects` in `j-skills` so bugs found after `done` have a per-run
  log.
- **Solved when:** a schedule sweeps each run seven days after `done` for fix commits that touch
  its files, and fills the escaped-defect log.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Every change proved
- **After:** none

### project-evals · a project's own evals count in the shared index · 3.11

- **Status:** open
- **Problem:** a project's own eval suites, such as my-volvo-cars' owner set, are scored apart from
  everything else.
- **Impact:** puts each project's own eval suites into `.hq/scores.db` beside shared run scores.
- **Solved when:** a project's eval suites are registered in its project folder and scored into the
  shared index.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Any harness, any model
- **After:** scores-index

### brain-eval · measure whether hq-brain helps · 3.12

- **Status:** open
- **Problem:** nobody knows whether hq-brain improves answers, or how large it is against its
  sources.
- **Impact:** measures whether `hq-brain` improves answers on about 20 real questions and tracks
  wiki size against its sources before nightly dreams start.
- **Solved when:** about 20 questions from our own runs are answered with and without hq-brain, and
  the report also gives the brain's size against its sources.
- **Budget:** not set
- **Run:** plain · hq-brain
- **Serves:** Learning that compounds
- **After:** knowledge-scope

### corrections-scorer · count corrections per change · new

- **Status:** open
- **Problem:** PRODUCT.md measures compounding learning by corrections per change, the queue items
  rejected or sent back, and preferences relies on that number, but nothing computes it.
- **Impact:** computes the main `PRODUCT.md` learning metric, corrections per change, per run, per
  project and in total.
- **Solved when:** the scoreboard shows corrections per change for each run, per project and in
  total.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Learning that compounds
- **After:** queue-decisions, scores-index

### redundant-tests-scorer · a judge scorer for redundant tests · 3.5

- **Status:** blocked: needs about ten finished runs graded by the human
- **Problem:** on one run, 9 of 23 new tests were redundant, and nothing measures it.
- **Impact:** flags tests that catch no bug other tests miss; one measured run had 9 of 23 new
  tests redundant.
- **Solved when:** a judge scorer for redundant tests is calibrated on about ten graded runs, with
  planted bugs as the ground truth.
- **Budget:** not set
- **Run:** jflow · hq
- **Serves:** Every change proved

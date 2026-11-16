# Roadmap
Updated: 2026-11-16

What to build next, and why. Each item names the outcome it moves in [PRODUCT.md](PRODUCT.md); how
hq is built is in [DESIGN.md](DESIGN.md). Done items are in [ROADMAP_ARCHIVE.md](ROADMAP_ARCHIVE.md).
Each heading ends with the item's old number from the plan, which DESIGN.md and DECISIONS.md use.

Trial: the three step-8 runs finished on 7 Nov with 3, 3 and 5 sessions. Verdict, 16 Nov: jflow
stays, and workflow goes once what other skills still need from it has moved.

Each item has a size budget, because `workflow` grew by building rules for itself. If an item needs
more than its budget, stop and ask whether it is needed. Two gates block items: Phase 4 work, hq
launching runs itself, waits for five hq runs with no escaped defect that lost data or showed wrong
data as correct; Phase 5 work, a team instance at work, waits until two foremen have finished 10
runs between them with no such defect. Phase 2 work, hq's own machinery, waits for first-hq-run, so
real use shows which machinery is worth building. jflow items never wait for hq: jflow also runs on
its own, in repos hq never sees.

Start the session in the repo the item's `Run` line names, and link `ROADMAP.md` by its URL, never
a local path, because j-skills is public.

- **jflow** (most items): a fresh session in that repo, sent
  `jflow spec <slug>: roadmap item <slug> in https://github.com/johnviklund/hq/blob/main/ROADMAP.md`.
  The spec session reads the item and its budget and asks you the rest. Every later step takes only
  the slug, as its card says.
- **plain**: one session in that repo, sent `Roadmap item <slug> in <that URL>`, for work with
  nothing to prove on a running app: a data file, an eval run or a deletion.
- **eval issue**: an hq issue of type `eval`, per `WORKFLOW.md` §12. Moving a skill pin is a harness
  upgrade.
- **conductor**: `conductor <slug>` in the product repo. It runs every step after the spec and
  stops when you must decide.

When an item ships, set its Status to `done <date> <sha>`, and `roadmap tidy` moves it to the
archive.

## Next up
1. first-hq-run · the first full hq run, which every later hq item builds on
2. delete-workflow · the verdict keeps jflow, and two skills doing one job costs every session that reads them
3. replay-command · every seat change needs a replay that records what it cost
4. escaped-defects · the first-hq-run's bug window opens at its done, and its bugs should land in its folder

## Features

### first-hq-run · conductor starts a jflow run from an hq issue · 2.8
Status: open
Problem: conductor drives jflow, and hq knows its projects, but no run has started from an hq issue
  yet. Until one does, nothing in Phases 2 to 4 has been tried end to end.
Solved when: a my-volvo-cars task goes from an hq issue through spec, build, check and done, with
  the human at the spec and conductor running the rest.
Budget: one run
Run: conductor · my-volvo-cars
Serves: A foreman per project
After: conductor-drives-jflow, project-files
Open for spec: which my-volvo-cars task; the slug is the task's own

### hq-jflow-pr · the PR body and review come from the run · 2.7
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: hq's PR and `REVIEW` comment are written by hand, while the spec and the newest receipt
  already hold what a reviewer needs.
Solved when: `hq jflow pr <slug>` builds the PR body from the spec and the newest receipt, and
  `hq jflow review <slug>` posts the receipt as a `REVIEW` line.
Budget: about 150 lines
Run: jflow · hq
Serves: Every change proved

### hq-feed · one feed and one queue across projects · 2.10
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: what needs the human is spread over GitHub issues, PRs and each repo's run folders, so the
  human checks each place by hand.
Solved when: `hq feed [--project]` and `hq queue [--person]` print the feed and the queue, built
  from GitHub and `run.jsonl`.
Out of scope: any UI; CLI only.
Budget: not set
Run: jflow · hq
Serves: One queue for what needs you
After: wait-points, project-files

### hq-runs-build-check · scheduled hq agents run build and check · 4.1
Status: blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
Problem: after the human approves a spec, someone still has to start build and check.
Solved when: after spec approval, scheduled hq agents run build and check through HANDOFF comments,
  and fixes go back to the builder with `notes.md` as its memory.
Budget: not set
Run: jflow · hq
Serves: A foreman per project

### jev-triage · Jev picks the lane without asking · 4.3
Status: blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
Problem: every task waits for a person to pick its lane, though small work could skip jflow.
Solved when: Jev picks lanes at triage without asking whenever its confidence is above its
  threshold, and below it the task takes the heavier lane or goes to the human.
Budget: not set
Run: jflow · hq
Serves: A foreman per project
After: lanes

### grok-cards · spec approvals and blocked runs reach the human as chat cards · 4.4
Status: blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
Problem: the human learns about a spec waiting for approval or a blocked run only by checking.
Solved when: Grok Bot sends spec approvals and blocked runs to the human as chat cards.
Budget: not set
Run: jflow · hq
Serves: One queue for what needs you

### web-ui · a local web UI over GitHub and the scores · 4.5
Status: blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
Problem: the feed, queue, runs and scores are only readable as CLI output, and clearing the queue
  means opening each item's receipt, screenshots and video one by one.
Solved when: a local web UI shows feed, queue, runs, projects, scores and benchmarks, and clears
  queue items in batches with keyboard shortcuts.
Out of scope: writing anything except the `/approve` and `/reject` comments a human would post.
Budget: not set
Run: jflow · the repo chosen at its spec
Serves: One queue for what needs you
After: hq-feed

### foreman · a foreman takes the project's next issue by itself · 4.6
Status: blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
Problem: work starts only when the human starts it, one project at a time.
Solved when: the conductor, as the project's foreman and woken by a schedule or a GitHub event, takes the project's next
  issue, picks the lane, drives the run with `hq run`, posts to the feed and sends wait points to
  the queue.
Budget: not set
Run: jflow · conductor
Serves: A foreman per project
After: conductor-drives-jflow, hq-feed, hq-wake

### conductor-hq · conductor is the one chat the human uses · 4.7
Status: blocked: Phase 4 gate, five hq runs with no escaped defect that lost data or showed wrong data as correct
Problem: with a foreman per project, the human would talk to several agents and rank their queues
  by hand.
Solved when: conductor routes requests to the right foreman, ranks the queue across projects and
  writes a daily brief, using only the hq CLI and GitHub, in any interface.
Budget: not set
Run: jflow · conductor
Serves: One queue for what needs you
After: foreman

### per-person-queues · a queue per person and owners per project · 5.3
Status: blocked: Phase 5 gate, two foremen finish 10 runs between them with no escaped defect that lost data or showed wrong data as correct
Problem: hq has one queue and one owner, which does not work for a team.
Solved when: each person has a queue, each project has owners, and CODEOWNERS covers each project
  folder.
Budget: not set
Run: jflow · hq
Serves: A team instance at work
After: engine-split

### work-pilot · a work instance with one teammate · 5.4
Status: blocked: Phase 5 gate, two foremen finish 10 runs between them with no escaped defect that lost data or showed wrong data as correct
Problem: hq has only run personal projects, so it is unknown whether it works for a team inside
  work's data rules.
Solved when: the human and one teammate run a work repo through a work instance, inside work's
  data rules.
Budget: not set
Run: plain · the work instance
Serves: A team instance at work
After: per-person-queues

### change-recording · a short video of each user-facing change · new
Status: open
Problem: PRODUCT.md says each queue item carries a short video, and nothing records one; only
  web-ui would show it, and that waits for the Phase 4 gate.
Solved when: a change to a screen comes with a recording of it working, made during check and
  linked from the receipt.
Budget: not set
Run: jflow · j-skills
Serves: One queue for what needs you
Open for spec: whether the recording is a required Proof row for UI changes, and when that starts

## Architecture

### seat-rules · three safety rules replace model_policy · 2.2
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: `model_policy` in `routing.yml` and `cli/hq.py` fixes model rules, while decision 1 says
  only three safety rules stay fixed and seats change only through a scored comparison.
Solved when: `model_policy` is gone, the three safety rules are in place, `hq check routing` warns
  on a same-vendor builder and checker, and a seat change must cite a benchmark result.
Budget: not set
Run: jflow · hq
Serves: Any harness, any model

### lanes · hq suggests a lane for each task · 2.4
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: every task goes through jflow, though typos, config and docs need only one session and CI.
  The plan's Lanes section defines five lanes, and nothing in hq knows them yet.
Solved when: lanes live in hq config, and `hq route --suggest` returns a lane for a task.
Budget: not set
Run: jflow · hq
Serves: A foreman per project
After: project-files

### project-seats · a project's roster sets its seats, and hq writes jflow's config from it · 2.5 and 2.9
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: seats would come from four places: jflow's `config.json`, the seat overrides in
  `project.yml`, a per-project install step and a roster. Roles and harnesses also sit in
  `routing.yml` and `TEAM.md`.
Solved when: roles live in hq `agents/` and harnesses in `harnesses/`; each project's roster fills
  roles with seats, gives a reason for each change from the defaults, and lists its tools and secret
  names; `hq skills install` writes jflow's `config.json` per project from it; `hq check` rejects a
  secret value.
Budget: not set
Run: jflow · hq
Serves: Any harness, any model
After: jflow-config, project-files, seat-rules

### queue-decisions · every queue answer is recorded with its reason · 2.11
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: `/approve`, `/reject` and wait-point answers leave no record of why, so nothing can learn
  from them.
Solved when: every `/approve`, `/reject` and wait-point answer is stored with its reason as JSON
  lines in hq.
Budget: not set
Run: jflow · hq
Serves: One queue for what needs you
After: needs-human-label

### hq-run · hq starts a step in the seat's harness · 2.12
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: each step starts only when a person opens a session in the right CLI.
Solved when: `hq run <role> --project <name> --slug <slug>` starts a step in the seat's harness by
  session, mention or webhook, with session runners for Claude Code, Codex and Copilot CLI first.
Budget: not set
Run: jflow · hq
Serves: A foreman per project
After: project-seats

### hq-wake · a schedule wakes each project's foreman · 2.13
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: nothing starts a project's work unless a person does.
Solved when: `hq wake <project>` exists, and a GitHub Actions cron wakes each project's foreman.
Budget: not set
Run: jflow · hq
Serves: A foreman per project
After: hq-run

### knowledge-scope · one search across hq-brain and every project's memory · 3.8
Status: open
Problem: hq-brain and each project's `memory/` are searched separately, and a hit does not say what
  kind of page it is or which project it came from.
Solved when: hq-brain pages have a kind and a scope, its index also reads every project's
  `memory/`, and one search spans all of them, each hit naming its kind, scope and project.
Budget: not set
Run: jflow · hq-brain
Serves: Learning that compounds
After: project-files

### engine-split · the hq CLI installs as a versioned tool · 5.1
Status: blocked: Phase 5 gate, two foremen finish 10 runs between them with no escaped defect that lost data or showed wrong data as correct
Problem: hq's engine and its data share one repo, so a second instance means a fork.
Solved when: the hq CLI installs as a versioned tool, an instance repo keeps only definition and
  data, and `hq init` starts one from a template.
Budget: not set
Run: jflow · hq
Serves: A team instance at work

### hq-py39 · hq runs on the work laptop's Python · 5.2
Status: blocked: Phase 5 gate, two foremen finish 10 runs between them with no escaped defect that lost data or showed wrong data as correct
Problem: `pyproject.toml` requires Python 3.10 or later, and the work laptop runs 3.9.6.
Solved when: hq runs on Python 3.9, or installs its own Python with uv.
Budget: not set
Run: jflow · hq
Serves: A team instance at work

## Tooling

### delete-workflow · delete workflow and the scripts only it uses · 1.6
Status: open
Problem: two skills do one job. workflow grew to 836 KB, and its runs took 3 to 10 sessions and up
  to 7 review cycles; j-skills took 232 agent sessions in two weeks, mostly building rules for the
  workflow itself.
Why now: the verdict on 16 Nov keeps jflow.
Solved when: workflow and the scripts only it uses are gone, the other suites still pass, `git push`
  still works and still scans for secrets in every repo with the hooks installed, and no surviving
  skill points at workflow. Checked on 16 Nov, these still depend on it: (1) the git hooks, since
  my-volvo-cars and j-skills run `workflow/scripts/hooks.py` before each commit and push, and the
  pre-push hook exits 1 when that file is missing, so every push would fail; (2) `SKILL-IMPACT.md`,
  the 92-row log of skill trials, read by agent-docs, checkup, retro and memory.remember;
  (3) `ROUTING.md`, read by design, agent-docs and checkup, while jflow's seats live in its
  `config.json`; (4) the evals reviewer exam, which tests workflow's `phase-4-review.md`, not
  jflow's `check.md`; (5) `workflow todo`, where memory.remember files guardrail tickets and retro
  files simplifications; (6) understand, which reads only `.workflow/` runs.
Out of scope: carrying over multi-ticket plans, mutation testing, worktree isolation, unattended mode
  or the brainstorm, improve, park and realign commands; jflow, conductor and `bootstrap update`
  replace them, and they are what made workflow grow.
Budget: deletion, plus moving the hooks and SKILL-IMPACT.md; about 100 changed lines outside the
  deletion
Run: plain · j-skills
Serves: Every change proved
After: conductor-drives-jflow, spec-why
Open for spec: where the hooks and SKILL-IMPACT.md live next, in jflow, checkup or j-skills' root;
  whether ROUTING.md readers switch to jflow's `config.json` or ROUTING.md is deleted

### conductor-jev · conductor asks Jev at wait points · 1.7
Status: open
Problem: conductor stops for the human at every wait point, though many have a safe default.
Solved when: at a wait point, conductor asks Jev through its own client when a key is set and
  config allows it, and below Jev's threshold or without a key it asks the human.
Budget: about 60 lines
Run: jflow · conductor
Serves: One queue for what needs you
After: conductor-drives-jflow

### jflow-next-properties · jflow's next-step rules are tested on generated run folders · new
Status: open
Problem: conductor trusts `jflow.py next` to pick every step and every stop for the human, and that
  logic keeps breaking in small ways. On 9 Nov alone the jflow-next and wait-points runs needed five
  fixes to it (38b1e04, f6fb039, 046bb7e, 7acdd9b, 2f8aaa8), each found by a full check session,
  not by the 14 hand-written tests.
Impact: ~1 to 2 fewer fix rounds on each future change to `next`, based on those five fixes; a
  wrong `next` in a conductor run skips a stop or loops, and nobody is watching it.
Solved when: one command generates random run folders and fails if `next` skips a wait point,
  counts a rerun of only BLOCKED or WAITING rows toward the cap, or lets an Accepted or `Yes:` line
  clear anything other than what it names; and it fails on at least one of the five past bugs.
Out of scope: TLA+, Lean or any model of the flow outside the test file; diagrams.
Budget: about 120 lines of tests, no change to jflow.py unless a test finds a bug
Run: jflow · j-skills
Serves: Every change proved
After: delete-workflow
Open for spec: is Hypothesis worth a test dependency, or does a seeded random generator do?

### needs-human-label · rename needs-john to needs-human · 2.1
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: decision 5 says no personal names in commands or labels, and 10 files in hq still say
  `needs-john`, among them `labels.yml`, `routing.yml`, `WORKFLOW.md` and `DECISIONS.md`.
Solved when: labels, `hq gate`, workflows and docs say `needs-human`, and no file outside history
  says `needs-john`.
Budget: not set
Run: jflow · hq
Serves: One queue for what needs you
Open for spec: renaming the GitHub label waits for the human

### j-skills-v4-pin · hq moves to j-skills v4 · 2.6
Status: blocked: Phase 2 waits for first-hq-run, so real use shows which machinery is worth building
Problem: hq pins a j-skills version that uses workflow, so it keeps the old skill after v4 ships.
Solved when: an `eval` issue moves the j-skills pin to v4 and swaps workflow for jflow.
Budget: not set
Run: eval issue · hq
Serves: Any harness, any model
After: delete-workflow

### retro-reads-scores · retro and memory.compact read the run record · 3.6
Status: open
Problem: retro and memory.compact judge a run from transcripts, while `run.jsonl` and the scores
  already hold its numbers.
Solved when: retro and memory.compact read `run.jsonl` and the scores.
Budget: not set
Run: jflow · j-skills
Serves: Learning that compounds
After: scores-index

### improve-agent · a scheduled agent proposes skill and seat changes · 3.7
Status: open
Problem: skill and seat changes come only from a person reading retros and scores.
Solved when: a scheduled agent opens PRs for skill and seat changes from scores, retros and
  hq-brain's research and lessons, and a person merges.
Budget: not set
Run: jflow · hq
Serves: Learning that compounds
After: code-scorers

### brain-lessons · lessons move into hq-brain · 3.9
Status: open
Problem: lessons sit in hq `learnings/` and in each project's `memory/`, so a lesson two projects
  both hit is never seen as shared.
Solved when: hq `learnings/` is in hq-brain `wiki/lessons/`, `hq learn` calls hq-brain's script,
  and its report lists project memory pages that a second project also hit, as candidates for
  promotion.
Budget: not set
Run: jflow · hq-brain
Serves: Learning that compounds
After: knowledge-scope

### preferences · the dream pass writes each person's preferences · 3.10
Status: open
Problem: what a person prefers shows in their queue decisions, but every session starts without it.
Solved when: the dream pass also reads queue decisions and writes `wiki/people/<handle>.md`, and the
  corrections-per-change scorer measures whether it helps.
Budget: not set
Run: jflow · hq-brain
Serves: Learning that compounds
After: queue-decisions, dream

### session-export · finished sessions in one local folder per machine · 3.13
Status: open
Problem: sessions from Claude Code, Codex and T3 Code sit in three places, and Claude Code deletes
  them after 30 days by default.
Solved when: finished sessions from Claude Code, Codex and T3 Code are exported into one local folder
  per machine, with secrets redacted.
Out of scope: committing them anywhere.
Budget: not set
Run: jflow · hq-brain
Serves: Learning that compounds

### dream · a pass that learns from sessions and opens PRs · 3.14
Status: open
Problem: what sessions teach is lost unless a person runs retro and writes it down.
Solved when: lead, analyzers and organizer run as Claude Code subagents on a subscription, read the
  exported sessions and run folders, and open PRs to hq-brain and the project repos.
Out of scope: a nightly schedule until the brain eval shows a gain.
Budget: not set
Run: jflow · hq-brain
Serves: Learning that compounds
After: brain-lessons, brain-eval, session-export
Open for spec: start by hand on my-volvo-cars sessions

## Measurement

### escaped-defects · log a bug found after done against the run that shipped it · 0.10
Status: open
Problem: a bug found after `done` is not recorded against the run that shipped it, so the trial
  cannot count escaped defects, and a jflow run outside hq never learns it let a bug through.
Why now: the windows of the trial runs closed on 15 Nov with no bug reported; the next window
  opens when first-hq-run is done.
Solved when: one jflow command records a bug in the folder of the run that shipped it, in any repo,
  with or without hq, and `hq scores` counts it from there.
Budget: about 40 lines
Run: jflow · j-skills
Serves: Every change proved

### corrections-scorer · count corrections per change · new
Status: open
Problem: PRODUCT.md measures compounding learning by corrections per change, the queue items
  rejected or sent back, and preferences relies on that number, but nothing computes it.
Solved when: the scoreboard shows corrections per change for each run, per project and in total.
Budget: not set
Run: jflow · hq
Serves: Learning that compounds
After: queue-decisions, scores-index

### replay-command · the replay runs on demand and records its cost · 0.11
Status: open
Problem: the first replay ran 76 checks and 76 judge sessions and recorded no cost, and it is not a
  command anyone can rerun.
Solved when: one command runs the replay on demand, records tokens and minutes per arm next to the
  defects found, and takes a small subset for a cheap first pass.
Budget: about 80 lines
Run: jflow · j-skills-evals
Serves: Every change proved
After: replay-check

### replay-seed-work · known defects from finished work runs · 0.7
Status: open
Problem: the replay seed holds only personal runs, while the work repo's runs are the most complex
  and matter most for the verdict.
Solved when: a separate seed lists known defects from finished work runs, with the commit each was
  found at, and stays on the work laptop.
Out of scope: copying work data off the work laptop.
Budget: one file
Run: jflow · work laptop
Serves: Every change proved
After: replay-seed

### keep-transcripts · keep session transcripts on every machine · 0.8
Status: started
Problem: Claude Code deletes transcripts after 30 days unless `cleanupPeriodDays` is set, and the
  trial and the dream pass read them.
Solved when: every machine keeps its transcripts for 365 days or has no expiry. The personal machine
  and the work laptop are done; `old-mac-book` and other machines are open.
Budget: settings only
Run: plain · each machine
Serves: Learning that compounds

### scores-index · hq scores builds a local index · 3.1
Status: open
Problem: `hq scores` reads `run.jsonl` from a list of repos each time, and judge scores have nowhere
  to go.
Solved when: `hq scores index` reads `run.jsonl` from project repos and judge scores from `scores/`,
  and builds `.hq/scores.db`.
Budget: not set
Run: jflow · hq
Serves: Any harness, any model
After: scores-v0

### code-scorers · code scorers and a generated scorecard · 3.2
Status: open
Problem: the scores the plan lists, such as sessions, checks, fix rounds and escaped defects, are
  computed by hand for each verdict.
Solved when: code scorers live in `scorers/`, and the scorecard page is generated from the index.
Budget: not set
Run: jflow · hq
Serves: Any harness, any model
After: scores-index

### replay-benchmark · a replay benchmark gates every seat change · 3.3
Status: open
Problem: a seat or `check.md` change can lose defects that check used to find, and nothing catches it.
Solved when: a replay benchmark in `benchmarks/`, grown from replay-command, is required for any seat
  change.
Budget: not set
Run: jflow · hq
Serves: Any harness, any model
After: replay-command

### defect-sweep · a scheduled sweep for escaped defects · 3.4
Status: open
Problem: escaped defects are logged only when someone remembers to.
Solved when: a schedule sweeps each run seven days after `done` for fix commits that touch its
  files, and fills the escaped-defect log.
Budget: not set
Run: jflow · hq
Serves: Every change proved
After: escaped-defects

### redundant-tests-scorer · a judge scorer for redundant tests · 3.5
Status: blocked: needs about ten finished runs graded by the human
Problem: on one run, 9 of 23 new tests were redundant, and nothing measures it.
Solved when: a judge scorer for redundant tests is calibrated on about ten graded runs, with planted
  bugs as the ground truth.
Budget: not set
Run: jflow · hq
Serves: Every change proved

### project-evals · a project's own evals count in the shared index · 3.11
Status: open
Problem: a project's own eval suites, such as my-volvo-cars' owner set, are scored apart from
  everything else.
Solved when: a project's eval suites are registered in its project folder and scored into the shared
  index.
Budget: not set
Run: jflow · hq
Serves: Any harness, any model
After: scores-index

### brain-eval · measure whether hq-brain helps · 3.12
Status: open
Problem: nobody knows whether hq-brain improves answers, or how large it is against its sources.
Solved when: about 20 questions from our own runs are answered with and without hq-brain, and the
  report also gives the brain's size against its sources.
Budget: not set
Run: plain · hq-brain
Serves: Learning that compounds
After: knowledge-scope

### fix-session-replay · fixes in a fresh session or a resumed one · 4.2
Status: open
Problem: jflow sends fixes back to the builder's session, and that choice rests on someone else's
  numbers: Ray Amjad's replay found same-session fixes better and 38% cheaper, on 10 PRs.
Solved when: a replay compares fixes in a fresh session against fixes in a resumed one on our runs.
Budget: not set
Run: plain · j-skills-evals
Serves: Every change proved

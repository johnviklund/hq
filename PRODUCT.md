# hq: the factory template

A code-defined, deterministic factory in which agents make, check and ship changes, and people
decide what to make and what ships. One hq instance is one factory: a group of repositories that
serve one purpose, which the instance's own `PRODUCT.md` states. What a factory produces depends on
its configuration: software, research briefs, knowledge bases, articles, reports, design assets, or
media. The way of working is the same in each: every change goes from spec to proved and shipped,
any model can fill any role, the factory keeps its own scores, and what it learns compounds. Deploy
one instance for everything, or several where work must stay apart. Three parts make it: jflow takes
one change from spec to proved and shipped; conductor runs the factory across its repositories; and
hq defines the factory as versioned code and keeps its scores. This repository is the engine and
also its first instance, the factory that builds hq itself. How it is built is in
[DESIGN.md](DESIGN.md); what comes next is in hq's
[open issues](https://github.com/johnviklund/hq/issues).

## The desired state

### One queue for what needs you
Work lives in GitHub Issues, pull requests and one GitHub Project Kanban across the factory's
repositories. Each person sees their own assigned queue and reviews work directly in GitHub with
the spec, proof receipt, screenshots and short video. A single small repository can stay
lightweight and run jflow alone from local files. `hq web` is a page on the person's own machine
that shows each of their local factories. There they chat live with a factory's conductor to write
a spec or triage an issue, start, watch, cancel and answer conductor runs across the repos, and
change a factory's settings, lanes and seats, with no terminal. Git and GitHub stay the record: the
page keeps no data of its own, a config change lands as a checked commit or pull request, and a chat
lasts only while the page runs.

### Every change proved
A change is done when a fresh agent, which did not make it, has proved it on the real thing, such
as the running app, the rendered page, the finished report, or the produced media, against a spec
the maker did not write, and then attacked what the spec never asked. You read the spec, the proof
and the open items, not the whole diff. Pull requests carry clean work, tests and durable docs, with
the proof receipt attached and no agent scratch files in teammates' diffs. A defect found after
shipping is traced back to the run that shipped it.

### One conductor per factory
You talk to one conductor for the whole factory, through whatever interface you use: a terminal, an
editor, a chat assistant or the live chat in `hq web`. From the instance it writes specs with you, ranks the issues across
every connected repository, takes the next ready issue, picks how heavy a process the task needs,
runs it in an isolated worktree in the right repository, and drives it to a ready pull request.
Small work takes a short path; risky work gets extra review. You never change repository to move
work forward. On a schedule, in a sandbox, the same conductor keeps the factory working when nobody
is watching. Several people and agents can work in the same repositories without stepping on each
other.

### Any harness, any model
Any harness and any model vendor can fill any role: each vendor's own CLI, one CLI that routes
several vendors, or resident and webhook agents on their own hosts. A role changes hands only when
a scored comparison on the factory's own runs shows the newcomer is better for what it costs. No
model is fixed by rule.

### Learning that compounds
What one session learns reaches every later session, in every repository of the factory. Each
instance has one knowledge base: research from outside, and lessons from its own runs. Durable
terms and architectural choices live in repo docs such as DECISIONS.md and GLOSSARY.md. Shared
mistakes, quirks and preferences are written down once, reviewed, and found again when they matter.

### One template, many factories
The engine installs as a versioned tool and holds no instance's data. A new factory starts from a
template. What makes an instance its own is configuration: its purpose, its connected repositories,
the harnesses and models it may use, its lanes, roles, rubrics and scorers, and its data rules.
Access to the repositories decides who can see and do the work. One person or a team can run an
instance: each person has their own assigned queue, while the board, proofs and scores are shared
within it. Instances share the engine and the skills, and nothing else.

## How we know it works

- Fewer corrections per change: PRs or queue items rejected or sent back.
- Fewer sessions, checks and fix rounds per run, and less time from spec to merged PR.
- No escaped defects that lose data or show wrong data as correct, within seven days of done.
- A role changes only with a replay or score that shows the gain and its cost.

## Principles

- **Factory as versioned, deterministic code.** Flows, lanes, harnesses, seats, board rules and
  scorers are defined in code so runs behave deterministically and agents can propose diffs to
  improve the factory itself.
- **Review stays, scaled by risk.** Every change passes automated review, security checks, CI
  and three safety rules: anything public to end users or paid waits for a human, a checker never
  edits the work it checks, and secrets never go into config or records. An instance may allow
  zero-human merge on low-risk, reversible changes such as docs, copy or flagged additive work
  from trusted authors once dual risk classifiers and all automated checks pass. Ordinary and
  high-risk changes still wait for human approval.
- **Agents hold no state.** State lives in git and GitHub, so an agent that stops loses nothing.
- **One definition, many repositories.** A role is defined once in an instance, and its scores pool
  across that instance's repositories.
- **The instance is the unit of data rules.** Scores, benchmarks and knowledge stay inside the
  instance, and its configuration says what may leave the machine.
- **Small and replaceable.** Every part has a size budget and works without the others where it
  can: jflow runs standalone in file mode on a single small repository, or in GitHub issue and PR
  mode on shared ones; conductor runs without hq.
- **The north star moves.** This document is the desired state as understood today. Evidence that
  contradicts it is a reason to change it, on purpose and with a logged decision, and it never
  stands in the way of a better architecture.

## Not building

This list holds for now and changes as the factory does.

- A web UI beyond the local `hq web` console: no hosted page, remote access, team logins, stored
  chat transcripts or second record. GitHub Issues, PRs and a GitHub Project Kanban stay the queue and the review UI.
- Cloud orchestration, a control plane or a sandbox of our own, until a team needs them. Unattended
  runs use the sandbox each CLI ships.
- A workflow engine with a flow per use case. Every factory runs the same loop: spec, make,
  independent check, done. Configuration changes what is made and how it is judged, not the steps.
- A second review on every change, only where the risk calls for it.
- Automatic fixes or releases after shipping.
- Cost in dollars per change: on subscriptions, sessions and time are what can be measured.

## Open decisions

- Whether git stays the home for the knowledge base as it grows. Today it does, with transcripts
  kept off git.
- When the engine moves out of this repository, so that the first instance holds only its own
  definition.
- Whether one conductor should later talk to the conductors of several factories. Today each
  factory has its own, and nothing sits above them: `hq web` shows the local factories side by
  side, and the person picks which conductor to chat with.

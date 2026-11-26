# hq: the software factory

A code-defined, deterministic software factory for solo personal projects and multiplayer work teams
across multiple repositories. Agents build, check and ship changes across products. Humans decide
what to build and what ships, and spend no time moving work from step to step. Three parts make it:
jflow takes one change from spec to proved and shipped, in either local file mode for solo repos or
GitHub issue and PR mode for shared repos; conductor runs each project as its foreman; and hq
defines the factory as versioned code and keeps its scores. A personal venture pipeline is one
private instance use case on top of the same factory. How it is built is in [DESIGN.md](DESIGN.md);
what comes next is in hq's [open issues](https://github.com/johnviklund/hq/issues).

## The desired state

### One queue for what needs you
In multiplayer and factory projects, work lives in GitHub Issues, pull requests and a shared GitHub
Project Kanban across repositories, replacing a single roadmap file. Each person sees their own
assigned queue and reviews work directly in GitHub with the spec, proof receipt, screenshots and
short video. Solo repos can stay lightweight with local files.

### Every change proved
A change is done when a fresh agent, which did not build it, has proved it on the real app against
a spec the builder did not write, and then attacked what the spec never asked. You read the spec,
the proof and the open items, not the whole diff. Pull requests carry clean code, tests and durable
docs, with the proof receipt attached and no agent scratch files in teammates' diffs. A bug found
after shipping is traced back to the run that shipped it.

### A foreman per project
Each project has a deterministic, code-configured foreman that takes its next ready issue, picks
how heavy a process the task needs, runs it in an isolated worktree, and drives it to a ready pull
request. Small work takes a short path; risky work gets extra review. Multiple humans and agents can
work on the same repo and across repos without stepping on each other.

### Any harness, any model
Any harness and any model vendor can fill any role: separate CLIs at home (Claude Code, Codex,
Antigravity), multiple model vendors routed through Copilot CLI at work, or resident and webhook
agents such as Grok Bot and Hermes Agent. A role changes hands only when a scored comparison on our
own runs shows the newcomer is better for what it costs. No model is fixed by rule.

### Learning that compounds
What one session learns reaches every later session, in every project. Durable terms and
architectural choices live in repo docs such as DECISIONS.md and GLOSSARY.md. Shared mistakes,
quirks and preferences are written down once, reviewed, and found again when they matter.

### A team instance at work
Work multiplayer is a first-class target, not a later phase. The factory engine installs cleanly
separate from personal data and runs inside work's data rules and Python environment. Multiple
humans share the same repositories and Project Kanban, each with their own assigned queue, while
the board, PR proofs and scores are shared within the instance.

## How we know it works

- Fewer corrections per change: PRs or queue items rejected or sent back.
- Fewer sessions, checks and fix rounds per run, and less time from spec to merged PR.
- No escaped defects that lose data or show wrong data as correct, within seven days of done.
- A role changes only with a replay or score that shows the gain and its cost.

## Principles

- **Factory as versioned, deterministic code.** Flows, lanes, harnesses, seats, board rules and
  scorers are defined in code so runs behave deterministically and agents can propose diffs to
  improve the factory itself.
- **Review stays.** Every change still passes review and three safety rules: anything public to
  end users or paid waits for a human (normal git/PR workflow on your own public repos is
  configurable per instance), a checker never edits product code, and secrets never go into config
  or records.
- **Agents hold no state.** State lives in git and GitHub, so an agent that stops loses nothing.
- **One definition, many projects.** A role is defined once, and its scores pool across projects.
- **The project is the unit of data rules.** A private project never enters shared scores,
  benchmarks or knowledge, and work data never leaves the work machine.
- **Small and replaceable.** Every part has a size budget and works without the others where it
  can: jflow runs standalone in file mode on small solo repos, or in GitHub issue and PR mode on
  shared repos; conductor runs without hq.

## Not building

- A custom web portal where GitHub Issues, PRs and a GitHub Project Kanban already do the job.
- Cloud orchestration, a control plane or a sandbox of our own, until a team needs them. Unattended
  runs use the sandbox each CLI ships.
- A general workflow engine.
- A second review on every change, only where the risk calls for it.
- Automatic fixes or releases after shipping.
- Cost in dollars per change: on subscriptions, sessions and time are what can be measured.

## Open decisions

- Whether git stays the home for the knowledge base as it grows. Today it does, with transcripts
  kept off git.

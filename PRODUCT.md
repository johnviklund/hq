# hq: the software factory

A software factory for one developer today, and for a team of 5 to 10 at work later. Agents build,
check and ship changes across several products. The human decides what to build and what ships,
and spends no time moving work from step to step. Three parts make it: jflow takes one change from
spec to shipped and proved, a foreman runs each project, and hq defines the factory and keeps its
scores. How they are built is in the [plan](docs/jflow-standalone-and-hq-roadmap.md) until it is split
into `DESIGN.md`; what comes next is in [ROADMAP.md](ROADMAP.md).

## The desired state

### One queue for what needs you
You work with a project's foreman, in whatever tool you use that day. Everything that needs you
arrives in one ranked queue, each item with the evidence to decide: the spec, the proof,
screenshots and a short video. You clear it in batches, and nothing else asks for your attention.
Once several projects run on their own, a conductor ranks one queue across all of them and writes
a daily brief.

### Every change proved
A change is done when a fresh agent, which did not build it, has proved it on the real app against
a spec the builder did not write, and then attacked what the spec never asked. You read the spec,
the proof and the open items, not the diff. A bug found after shipping is traced back to the run
that shipped it.

### A foreman per project
Each project has a foreman that takes its next task, picks how heavy a process the task needs, and
drives it to done. Small work takes a short path; risky work gets extra review. Work starts on a
schedule or an event, not because a person remembered to start it.

### Any harness, any model
Any agent program and any model can fill any role. A role changes hands only when a scored
comparison on our own runs shows the newcomer is better for what it costs. No model is fixed by
rule.

### Learning that compounds
What one session learns reaches every later session, in every project. Mistakes, quirks and your
preferences are written down once, reviewed, and found again when they matter.

### A team instance at work
A team runs its own copy of the factory inside work's data rules. Each person has their own queue;
the feed and the scores are shared. An instance holds only its own definition and data.

## How we know it works

- Fewer corrections per change: queue items rejected or sent back.
- Fewer sessions, checks and fix rounds per run, and less time from spec to done.
- No escaped defects that lose data or show wrong data as correct, within seven days of done.
- A role changes only with a replay or score that shows the gain and its cost.

## Principles

- **Review stays.** Every change still passes review and three safety rules: anything public or
  paid waits for a human, a checker never edits product code, and secrets never go into config or
  records. The goal is fewer tasks for you, not fewer decisions about what ships.
- **Agents hold no state.** State lives in git and GitHub, so an agent that stops loses nothing.
- **One definition, many projects.** A role is defined once, and its scores pool across projects.
- **The project is the unit of data rules.** A private project never enters shared scores,
  benchmarks or knowledge, and work data never leaves the work machine.
- **Small and replaceable.** Every part has a size budget and works without the others where it
  can: jflow runs in any CLI, and a foreman runs without hq.

## Not building

- Cloud orchestration, sandboxes or a control plane, until a team needs them.
- A general workflow engine.
- A second review on every change, only where the risk calls for it.
- Automatic fixes or releases after shipping.
- Cost in dollars per change: on subscriptions, sessions and time are what can be measured.
- A UI that writes anything a person could not write as a GitHub comment.

## Open decisions

- Whether git stays the home for the knowledge base as it grows. Today it does, with transcripts
  kept off git.
- Whether today's conductor repo is renamed foreman, keeping "conductor" for the layer across
  projects.

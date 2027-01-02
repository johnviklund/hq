# hq: the factory template

A code-defined, deterministic factory in which agents make, check and ship changes, and people
decide what to make and what ships. One hq instance is one factory: a group of repositories that
serve one purpose, which the instance's own `PRODUCT.md` states. What a factory produces depends on
its configuration: software, research briefs, knowledge bases, articles, reports, design assets, or
media. The way of working is the same in each: every change goes from spec to proved and shipped,
any model can fill any role, the factory keeps its own scores, and what it learns compounds. Deploy
one instance for everything, or several where work must stay apart. An hq host, a T3 Code server
with the hq engine and the factories' repos cloned onto it, runs one or more factories, and an
operator agent in the cloud manages every host's factories through T3 Code and GitHub. Three parts
make it: jflow takes one change from spec to proved and shipped; conductor runs the factory across
its repositories; and hq defines the factory as versioned code and keeps its scores. This
repository is the engine and also its first instance, the factory that builds hq itself. How it is
built is in [DESIGN.md](DESIGN.md); what comes next is in hq's
[open issues](https://github.com/johnviklund/hq/issues).

## The desired state

### One queue for what needs you
Work lives in GitHub Issues, pull requests and one GitHub Project Kanban across the factory's
repositories. Each person sees their own assigned queue and reviews work directly in GitHub with
the spec, proof receipt, screenshots and short video. A single small repository can stay
lightweight and run jflow alone from local files. `hq web` is the human console of an hq host: it
shows each factory on that host. There they chat live with a factory's conductor to write
a spec or triage an issue, start, watch, cancel and answer conductor runs across the repos, and
change a factory's settings, lanes and seats, with no terminal. Git and GitHub stay the record: the
page keeps no database or transcript files of its own, and a config change lands as a checked commit
or pull request. Direct ACP chats live in server memory only. With T3 Code configured, sessions are
meant to map to the host's T3 Code threads, survive restarts, and include factory threads started in
T3 Code. That is off for now, until hq web can tell whose a conversation is (#397).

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

### One operator across factories
Someone with several factories talks to one operator agent instead of to each conductor in turn.
The operator runs in the cloud, so it never runs a command itself: it reaches each hq host through
T3 Code's MCP endpoint and the work through GitHub. It clones a factory's repositories onto the
host, starts the factory's conductor in a T3 Code thread with the issue to work on, follows the
thread, and reports back. Each conductor still runs its own factory, and the agents in those threads
run the hq CLI and jflow on the host. The operator moves work forward but never approves it: merges,
answers to a conductor's questions and gates, and anything public or paid stay with a human, apart
from the zero-human merges an instance allows. Grok Bot fills this role first; any personal AI
assistant that can call an MCP endpoint can fill it.

### Three ways in
A person works with every host and factory in one of three ways, and can switch between them at
any point: through a personal AI assistant acting as the operator, such as Grok Bot; through T3
Code directly, in the host's threads; or through `hq web`, the host's console. All three act on the
same record, git and GitHub, so work started in one can be followed and finished in another. hq is
built toward this; today `hq web` and T3 Code work on the owner's own machine, and the operator
does not run yet. In the long run a person switches between hosts in `hq web` as easily as between
factories today. One host working well comes first, but nothing built for it should need to be
rebuilt when there are several.

### Any harness, any model
Any harness and any model vendor can fill any role: each vendor's own CLI, one CLI that routes
several vendors, or resident and webhook agents on their own hosts. A role changes hands only when
a scored comparison on the factory's own runs shows the newcomer is better for what it costs. New
models listed in an instance's pool enter automatic fixed-horizon challenger trials against the
incumbent, and winners land as reviewed config changes. No model is fixed by rule.

### Learning that compounds
What one session learns reaches every later session in that factory. Knowledge lives in three
separate containers: an HQ, its factories, and their repositories. It flows down only, never
sideways between factories or between repositories, and moving knowledge up requires a reviewed pull
request. An HQ holds deterministic configuration and steering docs shared by its factories, with no
brain of its own. Each factory keeps its own brain in a `brain/` folder of its own repository:
research from outside and lessons from its runs. Each repository holds its own code, durable docs
such as DECISIONS.md and GLOSSARY.md, and repo-level learnings. Shared mistakes, quirks and
preferences are written down once, reviewed, and found again when they matter.

### One template, many factories
The engine installs as a versioned tool and holds no instance's data. A new factory starts from a
template. What makes an instance its own is configuration: its purpose, its connected repositories,
the harnesses and models it may use, its lanes, roles, rubrics and scorers, and its data rules.
Access to the repositories decides who can see and do the work. One person or a team can run an
instance: each person has their own assigned queue, while the board, proofs and scores are shared
within it. Instances share the engine and the skills. An HQ, its factories and their repositories are separate
containers: each factory keeps its own read-write brain in `brain/` inside its own repository, and
no factory reads another factory's brain. An HQ is its own repository, and each factory under it
keeps its rules. A factory's `brain/` may be a git submodule, so a public factory repo can keep a
private brain. One hq host runs one or
more factories. Later there can be several hosts, for different people, teams or clients, each with
one or more factories, and one operator across them, so who and what may reach which host and
factory needs access control beyond repository access.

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

- A web UI beyond the `hq web` console each host serves: no hosted page, team logins, stored
  chat transcripts or second record. GitHub Issues, PRs and a GitHub Project Kanban stay the queue and the review UI.
  The operator reaches a host through T3 Code's own MCP endpoint and sign-in, not through anything
  hq serves.
- Cloud orchestration, a control plane or a sandbox of our own, until a team needs them. Unattended
  runs use the sandbox each CLI ships.
- A workflow engine with a flow per use case. Every factory runs the same loop: spec, make,
  independent check, done. Configuration changes what is made and how it is judged, not the steps.
- A second review on every change, only where the risk calls for it.
- Automatic fixes or releases after shipping.
- Live provider billing integration: hq records tokens, active time and a per-instance
  API-equivalent cost index from a dated price table, not real invoices.

## Open decisions

- Whether git stays the home for the knowledge base as it grows. Today it does, with transcripts
  kept off git.
- When the engine moves out of this repository, so that the first instance holds only its own
  definition.
- How access control works once there are several hosts: which people and operators may reach which
  host and factory, and what each may do there, such as read, start runs or change settings. Today
  there is one host, and T3 Code's own sign-in decides who reaches it.
- Whether hq itself should see the hosts: today an hq host is a deployment, not anything `hq.yml`
  or the CLI knows about, and `hq web` lists only the factories on its own machine.
- How a person reaches the `hq web` of a host that is not their own machine, and how the page
  switches between hosts. Today `hq web` binds only to `127.0.0.1`, so a remote host's page is
  reached through a tunnel such as SSH; serving it more widely waits for host access control.

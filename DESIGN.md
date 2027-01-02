# hq: design

How hq is built. The desired state is in [PRODUCT.md](PRODUCT.md), the decisions behind this design
and their reasons are in [DECISIONS.md](DECISIONS.md), and the order of the work is in
hq's [open issues](https://github.com/johnviklund/hq/issues), with the `next` label first. Item numbers
such as 1.5 refer to the old plan; done items in [ROADMAP_ARCHIVE.md](ROADMAP_ARCHIVE.md) end with them.

## The three parts

Three parts, each with one job, configured as versioned, deterministic code:

- **jflow** is the flow for one change: spec, build, check, done. It works in two modes:
  standalone **file mode** for a single repo, and **GitHub issue and PR mode** with worktrees for
  shared repos. It runs in any CLI, including one that routes several model vendors.
- **conductor** is the factory's foreman and the one agent you talk to. It starts work and moves it
  from step to step without someone watching each step. It stays in its own repo and runs with or
  without hq. Since item 1.5 it drives jflow: `conductor <slug>` runs each step headless in Claude
  Code, Codex, Copilot CLI or Antigravity, and handles linked git worktrees. From the
  instance, `hq context <repo>#<N>` finds a connected repo's checkout and steering docs, and
  `hq conduct <repo>#<N>` runs conductor in an isolated `jflow/<N>` worktree, so one session
  reaches every connected repo (#117). `hq worktrees prune` archives each finished worktree's
  `conductor.jsonl` and [owner record](#every-run-keeps-its-owner) into `<common-git-dir>/jflow/<N>/`, removes clean merged
  `jflow/<N>` worktrees, and deletes their local branch refs while skipping dirty, unpushed,
  locked, unsynced-outbox, or open T3 Code thread worktrees; `hq conduct` and `hq wake` run it
  automatically as a best-effort pass (#257).
- **hq** is the factory engine and definition. As a versioned engine it provides deterministic CLI
  rules for routing, lanes, Kanban board sync, PR proof receipts, scores and replays. Each
  **instance repo** holds only its own purpose, connected repos, harnesses, seats, scorers and data
  rules.

One instance is one factory: a group of repos that serve one purpose. You talk to its conductor,
which works across all of them: one ranked queue, one feed and a daily brief. Any harness can fill
any seat. An hq host runs one or more factories, and an operator agent manages the factories on
every host through T3 Code's MCP endpoint and GitHub. See
[Target state](#target-state-one-factory-one-conductor).

Code owns the flow and markdown owns the craft. A small script decides which step is next, checks
each step's output and writes the run record. The skill text says how to grill, build and attack.
Models are never fixed by rule. Seats change when a scored comparison on our own runs says so.

## Factory as code: Engine and Instance

Like Warp Factories, the factory is defined as declarative, versioned code in git so runs behave
deterministically and agents can propose PRs to improve the factory itself. The **engine** is
separate from each **instance**, so one engine serves any number of factories without mixing their
data or their ways of working:

- **The engine** (`hq` CLI, `jflow`, `conductor`) is installable, Python 3.9+ compatible, and holds
  no instance's repos, names or stages.
- **An instance** is one factory. Its repo holds the factory's purpose in its own `PRODUCT.md`, the
  list of repos connected to it, the harnesses and models it may use, its lanes, roles, rubrics and
  scorers, and its data rules. A software factory, a research factory, a publishing factory, and a
  media production factory differ in this configuration and in nothing else.
- **Containers: HQ, factory and repo.** An HQ, its factories and their repos are separate
  containers. Configuration, steering docs and knowledge flow down only, never sideways between
  factories or between repos. Moving knowledge up happens only through a reviewed pull request.
  Each factory keeps its own read-write brain in a `brain/` folder of its own repo, scaffolded by
  `hq brain init`, and no factory reads another's. A connected repo may keep a repo brain in its
  own `brain/` folder, and no repo reads a sibling repo's. A factory's `brain/` may be a git
  submodule: hq is public, so its brain is a submodule of the private `johnviklund/hq-brain`, with
  `ignore = all` and `branch = main`. hq never bumps the pointer, `brain/` follows hq-brain's
  `main`, and hq-brain keeps its own issues and pull requests (#285).
- **The HQ repo.** An HQ is its own git repo, described under [The HQ](#the-hq) below. It holds
  config and steering docs for its factories, and no brain.
- **One or many.** One instance can hold all of a person's or a team's work. Work that must stay
  apart gets its own instance, with its own repos, brain and scores. Instances share the
  engine and the skills.
- **Access.** Access to the connected repos decides who can see and do the work. The instance's
  settings cover what repo access cannot say: which harnesses and models may read the work, and
  what may leave the machine.
- **Hosts.** An hq host is a deployment, not a setting: a T3 Code server with the hq engine
  installed and each of its factories' repos cloned onto it, mapped in that host's `.hq/repos.yml`
  as on any machine. It runs one or more factories. Nothing in `hq.yml` names a host, and a factory
  never knows which host runs it. Several hosts, each with its own factories, are the later shape;
  who may reach which host is an open decision in `PRODUCT.md`.
- An instance repo is marked by `hq.yml` (`name`, `gate_label`, `gate_column` and its settings).
  `hq` finds it from `--root`, `$HQ_ROOT` or the current directory, never from its own install. The
  engine's gate defaults are `needs-human` / `Escalated`.
- From a connected repo, `hq instance` prints the instance that owns it, for `hq --root`. It tries
  `--root`, `$HQ_ROOT`, the repo's `git config hq.root`, the repo and its parents, then folders with
  `hq.yml` beside the repo's main checkout. The owner must be the repo itself or list the repo's
  origin in `hq.yml` `repos`, and two sibling owners are an error, never a guess.

`hq.yml` names each setting it controls, with no instance kind. `jev` and `hosted_agents` say what
may leave the machine. `brain` names the instance's brain folder, relative to the instance root;
`hq brain init` creates `brain/raw/`, `brain/wiki/index.md` and `brain/wiki/log.md` and adds
`brain: brain` to `hq.yml` without changing its comments or key order. `dream` names optional
`writer` and `pruner` model settings (`harness`, `model`, `effort`) that `hq brain dream` passes to
`brain.py`. `hq brain dream --all-factories` loops over every factory in the HQ's `org.yml`
`factories`, found as [The HQ](#the-hq) says. It gives each factory its own bookmark file under
`~/.local/state/hq/dream/` so factories never mix sessions, repos or bookmarks, skips factories
with no brain, and exits non-zero if any factory fails or has no local checkout. The bookmark file
is named for the factory's main checkout, not its brain, so a brain that moves keeps its bookmarks.
`brain.py dream` counts another checkout of the brain's own GitHub repo, and a session started
through a symlink into the brain, as the brain itself, so their sessions keep the brain's
bookmarks. `systemd/hq-dream.{service,timer}` runs
`hq brain dream --all-factories --open-prs` nightly.
`hq brain` reads only `--brain` and `hq.yml` `brain`, inside the factory checkout or, from a run's
linked worktree, which has no submodule checkout, inside its main checkout. `env_paths` is retired
(#285): `hq check all` rejects it with a migration message, and `$HQ_BRAIN` and `../hq-brain` are
never read. A `brain/` submodule is the factory's brain, never a repo brain: dream writes the
factory repo's memory notes to its top-level `memory/`.
`hq` names the HQ repo the instance belongs to, as `owner/name`; without a local HQ checkout
`hq check all` checks only its syntax, so CI needs no HQ checkout. `upstream_brains` is retired, and
`hq check all` rejects it with a migration error.
`hq init` copies one template and writes all three switches as `false`.

`repos` lists the instance's connected repos as `owner/name`, and `hq repos` prints them. `hq init`
writes `repos: []`, and `hq check all` rejects a leftover `projects/` folder. This repository is
both the engine and its first instance, the factory that builds hq itself.

## Two jflow modes: file mode and GitHub issue/PR mode

`jflow` keeps one core loop (`spec -> build -> check -> done`) and runs in two modes configured per
repo:

| Aspect | File mode (single repo, standalone) | GitHub issue and PR mode (shared repos) |
|---|---|---|
| Queue and priority | a roadmap file in the repo, or ad hoc slug | GitHub Issues and a shared GitHub Project Kanban across repos |
| Spec home | `.jflow/<slug>/spec.md` in git | GitHub Issue body, labelled `ready-for-agent` (inspired by `to-spec`) |
| Durable knowledge | Repo docs as needed | Grilling updates `DECISIONS.md` / ADRs and `GLOSSARY.md` in git (inspired by `grill-with-docs`) |
| Isolation | Current checkout | Dedicated branch and git worktree per issue |
| Proof and approval | Receipt committed, push at `done` | Pull Request (`Closes #N`) with clean code/tests/docs; spec link, newest receipt and human checks in PR body/comment |
| Ephemeral run state | `.jflow/<slug>/` tracked in git | Kept outside the PR diff (gitignored worktree state or local state dir); `run.jsonl` saved to local/instance scores |

A single small repo keeps file mode by default, so it stays fast with zero PR ceremony. Shared
repos use GitHub issue and PR mode so several humans and agents work in parallel worktrees on the
same repo, review clean diffs without `.jflow/` clutter, and share one Kanban across repos.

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

Two limits keep the code small. First, a general engine for any workflow is out: every factory
runs the same flow, and configuration changes what is made and how it is judged, not the steps.
Second, code enforces the flow and output shapes, never taste. `workflow`'s 49 KB `check-run.py`
policed test ratios and mutants, and runs still took 6.5 sessions.

## The interfaces between jflow, conductor and hq

jflow never names hq or conductor, because it also runs standalone, in repos hq never sees. hq and
conductor adapt to these interfaces and can change as much as needed.

### 1. Flow and config in

- `flow.json`, shipped with jflow: the steps, their preconditions, the role and session for each,
  the wait points, the check cap, and the skill each step uses, such as `verify` for check.
- `config.json`: seats with model, vendor and effort, and named fallbacks. Lookup order is
  `--config FILE` or `$JFLOW_CONFIG`, then the repo's `.jflow/config.json`, then the skill's own
  defaults. When an instance has `roster.yml`, `hq conduct`, `hq web` run launch and `hq context`
  generate each repo's full runtime config directly from `roster.yml` and `hq.yml` and pass it
  through `JFLOW_CONFIG` or `--config`, overriding any stale `.jflow/config.json`. `hq seats sync`
  remains an optional fallback sync for standalone `jflow` runs, and a standalone repo's own file
  holds its model list.

### 2. Next step out: built

`jflow.py next <slug> --json`, shipped in j-skills [`8b797a5`](https://github.com/johnviklund/j-skills/commit/8b797a5b57d7d4bb07e333a6d4380777d406e69f), in the shape of `workflow`'s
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
| Done: human checks, maybes and open items | Chat | Listed in the PR body. The merge is the yes, except on low-risk changes eligible for zero-human merge |

Since 1.2, `next --json` returns the BLOCKED or UNREACHABLE stop and the check cap as blockers.
Item 1.4 added the rest: the live gate, the Ask-first approach and done's Human checks and Maybes, each
cleared by a `Yes:` line in `notes.md`. A missing credential stays a BLOCKED row, which `next` already stops on.

## Lanes

Not all work goes through jflow. Lanes live in the instance's `hq.yml` under `lanes`, not in jflow.
Each lane has a description, its steps and an optional effort of `low`, `medium` or `high`, never
`xhigh`. `default_lane` names the lane to fall back on.

| Lane | For | Steps |
|---|---|---|
| direct | typo, config, dependency bump, docs | one session, automated review, CI, merge |
| design | a UI change to an existing screen | `design`, then `design check` |
| jflow | a behaviour change | spec, build, check, done |
| jflow plus review | changes to auth, secrets, money, migrations or concurrency | jflow, plus a second review by the other vendor |
| non-code | copy, research, outreach | hq rubric review |
| answer | a question a reply on the issue settles | reply, no branch or pull request |
| clarify | a request too unclear to start | gate label, ask the human |

Jev picks the lane at triage, through `hq route --suggest`. Below its confidence threshold, the
work takes the heavier lane or goes to the human. Once the diff exists, Jev checks its risk again and can move the work up a lane. Small
work goes to the direct lane. jflow keeps its check, because check found the wrong-data bugs.

An instance may enable zero-human merge for low-risk, reversible changes such as docs, copy or
additive changes behind a feature flag. Five guards must hold before a PR merges without a human:

1. Automated bug review, security review and CI are all green, with no unresolved findings.
2. Two classifiers agree: a change-based risk classifier scores the diff low risk, and a second
   check confirms no human is needed. Sensitive paths, including auth, billing, CI workflows and
   release config, always require human approval.
3. The prompting author is on the repo's trusted-author list. An agent's approval never fills a
   human slot.
4. Approvals bind to one commit SHA and reset on any unverified push.
5. The change is fast to undo, through a merge queue, feature flags or one-step rollback, with
   revert and incident rates tracked as the guardrail.

## Instance and repos

An instance is one factory: a group of repos with a common purpose. Its `PRODUCT.md` states the
purpose, and its config lists the repos.

- A repo belongs to the instance because it serves that purpose, not because of who owns it. A
  repo with a different purpose belongs to another instance, or runs jflow standalone.
- Every run record names its repo, and hq maps a repo to its instance.
- Each repo has few runs, so scores are pooled across the instance's repos, and a repo changes a
  seat only with a reason.
- A repo can also run jflow with no hq at all. Its settings then live in that repo's
  `.jflow/config.json`, and its run records are read only where they are.
- hq finds a repo's local checkout through the gitignored `.hq/repos.yml` map, then a folder beside
  the instance whose `origin` is the repo. It never clones.

## The HQ

An HQ is the organization that runs one or more factories. It is its own git repo, and it has no
brain. Its `org.yml` holds what code can check:

- `schema_version: 1` and `name`.
- `factories`: each factory repo it runs, as `owner/name`.
- The data rules `jev` and `hosted_agents`. False means no factory may turn it on.
- The principles `different_vendors` and `zero_human_merge`.
- Optional `owners`, the GitHub logins a factory's own `owners` must come from.
- Optional `docs`: Markdown paths inside the HQ repo, for rules only a model can follow, such as a
  brand voice.
- Optional `vault`: secret entry names such as `STRIPE_KEY`, never values. [Vaults](#vaults) says how a run uses them.

`hq org init DIR` writes `org.yml` with the strict defaults and runs `git init`. `hq org check`
validates the schema. It also refuses a `brain/` folder or a `brain:` key, a doc path that leaves
the repo, a doc that is missing or cannot be read, a vault entry that is not an `UPPER_SNAKE` name,
and any line that looks like a secret. It names a bad vault entry by its position, so it never
repeats a secret.

Each host points at its HQ checkout with `--hq`, then `$HQ_ORG`, then `hq:` in
`~/.config/hq/factories.yml`. A configured path without `org.yml` stops every command that reads
it. `paths:` in that file maps a factory's `owner/name` to its local folder. A factory with no
`paths:` entry is the git checkout beside the HQ checkout whose `origin` matches. Machine paths stay
in that file and never reach git. `factories.yml` keeps `chat_permissions` and `t3` as before. Its
`factories:` and `brains:` keys are retired, and every command that reads the file stops on them
with a migration error. The exception is `hq check all`, which only warns about `factories:`, since
that key names other factories and not the one being checked.

A host can register more HQs under `hqs:` in the same file. `hq:`, `--hq` or `$HQ_ORG` still selects
one of them, the default HQ, and only its factories run under `hq brain dream --all-factories`. An HQ in
both `hq:` and `hqs:` counts once. `cli/hosts.py` holds the registry, and reading it never writes:

- **An entry** holds `id`, `path`, `root_commit`, `vault_scope` and, with a GitHub remote, `repo`. The root
  commit is the first commit of the checkout's history. Each `org.yml` stays the only list of an HQ's factories.
- **Ids** match `[\w-]+`. An HQ is `org-` and a hash of its repo, or of its root commit when it has no
  GitHub remote. A factory is its repo's name and a hash of its HQ's id and its own repo, so a display
  name, an order, a move or a missing checkout never changes it.
- **`hq org list`** shows every HQ and factory as `ok`, `unavailable` or `conflict`, with a reason. Conflicts are
  a path that holds another repo, a second clone, a copy with the same root commit, a symlink or linked
  worktree, a remote or history that changed, and a repo, scope, id or factory that two HQs claim. A
  conflict stops that HQ and its factories, and the healthy ones keep working.
- **`hq org register`** adds a committed HQ. One already in use through `hq:` keeps its credentials only when the
  owner passes back its `--id` and `--confirm-scope`. Without them the command stops and writes nothing.
- **`hq org update`** accepts one confirmed change: a move, once the old checkout is gone, or a first or
  changed remote. The root commit must be the registered one.
- **`hq org unregister`** removes an entry and keeps its id and scope in `retired_scopes:`. Only the same HQ,
  with the same root commit, remote and path, can take them back.

On a host that uses the registry, the HQ that lists a factory sets its rules, whichever one `hq:` names. A
factory that two HQs list stops, and so does one that no HQ lists while a registered HQ cannot be read. An entry
whose path is a symlink or a linked worktree counts as an HQ that cannot be read, unless the main checkout it
leads to is also listed and could be read. A `--hq` or `$HQ_ORG` that names an HQ other than the owner is refused.
A host with neither `hqs:` nor `retired_scopes:` skips all of this. An empty list of either counts as a registry.

**One layer reads settings.** `cli/hq_engine/settings.py` has one decoder for YAML and one for JSON, and one validator
for each of the eight families: `factories.yml`, `hq.yml`, `org.yml`, `roster.yml`, `.jflow/config.json`, conductor's
`config.json`, `.hq/repos.yml` and `routing.yml`. A command gets checked values or a refusal that names the file. A report
gets the errors and the keys that are valid. The bundled `brain.py` uses the layer without the rest of hq.
`tests/settings_manifest.yml` lists who calls each reader, and every function that parses YAML or JSON for another reason.
A test compares `cli/` with that list. It sees the usual ways to call a reader or a parser, and fails when one is new or
gone. It does not see every way: a parser reached through another route, and the scripts outside `cli/`, still need a
reviewer. The issue "Close the last gaps in how hq checks its settings files", #376, has those and the other known gaps.

**Absent and unreadable differ.** An optional settings file that is not there, or holds nothing, keeps its defaults. It is
absent only when nothing has its name and the nearest folder above it is a real one that hq can search. `hq.yml` and
`org.yml` hold rules, so a blank one is broken. A comment makes no difference in YAML. JSON has none, so one there is a
fault, and a blank JSON file is fine unless a flag or a variable names it. Three rules cover the rest, the same on every
Python:

1. **A broken settings file stops the command that uses it.** The command names the file, and never goes on with an
   empty one. Broken means a file hq may not open, a broken symlink, a folder or pipe in the file's place, text that is
   not UTF-8 or does not parse, a value YAML cannot build such as the date `2026-02-31`, a key given twice in one map,
   `NaN` or `Infinity` in JSON, something other than a map, or a value of the wrong type or shape in a key that hq uses.
   A path with an unknown `~user` or a NUL byte is such a value. A YAML merge may still override a key.
2. **What says who owns a checkout is read as strictly.** That is `factories.yml` and the folders above it, every HQ on
   the host, the `paths:` map and the checkout's git data. Two repos mapped to one folder, or two folders to one repo,
   stop hq. Git data is damaged when `.git` is there but git cannot read its config, its `HEAD` or the commit `HEAD` names.
   hq then stops, and never takes the folder for one with no git, or for a part of the repository around it. A folder
   without `.git`, a branch with no commit, a shallow clone and a repo with no remote are all fine.
   [Which repo a checkout is](#which-repo-a-checkout-is) says how hq reads them.
   A git hook or a shell can hand hq variables such as `GIT_DIR` that name another repo. `hq`, `brain.py` and
   `overview_page.py` each drop the 12 that do, listed in `cli/hq_engine/git_env.py`, before their first git call, so
   what they start does not get them either. Code that calls `hq_web.serve` without `hq` must call `drop_repo_vars`
   first. `GIT_NO_REPLACE_OBJECTS`, `GIT_CONFIG_COUNT` and `GIT_CONFIG_PARAMETERS` stay. What a hook runs before it
   starts hq is outside hq.
3. **hq web stops as a whole** on a fault in anything it serves, lists or depends on, as [UI](#ui) says.

Only a file that counts for the command can stop it:

- `factories.yml` stops every command that needs the host's HQs. Another HQ's broken checkout, doc or factory does not
  stop a factory that its own HQ lists. `hq context` passes over a sibling folder it cannot read, and names it when it
  finds no checkout.
- `roster.yml` stops what reads seats. When the HQ sets `different_vendors: true`, it also stops the vendor check, since
  it may turn that rule off. `.jflow/config.json` does the same where there is no `roster.yml`. Behind a valid
  `roster.yml`, or for the vendor check of an HQ without that rule, it is not even opened.
- conductor's and jflow's own settings stop a launch before conductor starts, whatever flag the launch gives. hq web then
  answers 403 to Start or Answer and serves on. A `~name` that is nobody's home is refused in `--config`,
  `$CONDUCTOR_CONFIG` and `$JFLOW_CONFIG`, also beside a folder with that name. conductor's `different_vendors` is held
  to the HQ's rule by itself: a `--config` that leaves the key out does not hide a `false` in the installed one. A run that was started without a
  `$JFLOW_CONFIG` ignores the one in the shell that resumes it. Its jflow settings also ignore a `roster.yml` added
  since, but the factory's own vendor check still reads that file. A run that was started with a `$JFLOW_CONFIG`
  refuses a changed file.
- A repo's `done_policy` comes from its trusted default branch. When that copy cannot be used, `hq review-state` says
  `unknown` and names it. No default and no other branch takes its place. Only a missing key means the defaults: a null
  `done_policy` is refused.
- `hq brain dream --all-factories` names a factory it cannot read, goes on with the rest, and exits 1. A broken
  `org.yml` stops the whole run. It finds the broken factories before the first dream, and does not open a brain that
  lies in, or links into, the checkout of one of them. It follows linked folders to find out. Whose brain a factory may name at all is #359's question.
- `hq check all`, `hq check readiness`, `hq org check` and `hq org list` report a broken file as a failed check.
  Retired keys and other lint in `hq.yml` show only there.

### Which repo a checkout is

`cli/hq_engine/identity.py` has the one answer. Credentials, HQ rules, the choice of a checkout and `own_repo` all use it.
A checkout is one of three things:

| Answer | What it is | What the vault does |
|---|---|---|
| Known origin | a Git repo hq can read, whose `origin` is on github.com, or on its SSH host ssh.github.com | uses it, and asks nothing |
| Local checkout | a plain folder, or a repo with no `origin` or one elsewhere | waits for one [confirmation](#local-checkouts) |
| Refused | git data that is damaged, or that contradicts itself | stops, like everything else |

- **git reads its own config.** hq asks git for the fetch URL, so `insteadOf`, includes, `config.worktree` and the first of
  several URLs count as they do for `git fetch`. hq has no second config parser. An `origin` is a remote when git's settings
  give it a URL, also an empty one or the word `origin`. A fetch rule alone makes no remote.
- **hq looks at the files first.** git passes over a missing `include.path`, a `config.worktree` or a branch file that is a
  broken link, and waits for ever on a pipe. So `.git`, `HEAD`, the branch it names, `commondir`, a linked worktree's
  `gitdir` when present, `config`, `config.worktree`, the files that the checkout's own config includes, the packed refs and
  the tables of a reftable repo must be regular files that hq may read. An absent `gitdir` is no fault. hq starts no git on
  a pipe there, gives each git call 30 seconds, and lets none fetch a missing object.
- **A branch's place is looked at even when its commit is packed.** git takes a broken link or a file in place of `refs`,
  `refs/heads` or a deeper folder for an absent one, and reads the packed commit. hq refuses that, and a folder in place of
  the branch file. An absent branch file is fine.
- **An `includeIf` that does not apply.** hq cannot tell whether it does, so a pipe, a broken link or another non-regular
  file there is refused. A syntax error or a denied read is left to git, which stops when the condition holds.
- **What may be absent.** An absent `config.worktree`, the file of an `includeIf`, or anything the global config includes is
  no fault. Neither is a lock file beside a readable file. hq cannot tell that such a file was there before, so a repo whose
  `origin` went with it is a local checkout, which nobody confirmed. The same holds for a branch file that someone deleted:
  the branch then looks like one without commits. When it goes away while `hq vault set` waits, hq does see it, and stops.
- **A linked worktree is its main checkout.** Both must have the same `origin`. A second URL may differ.
- **One look per decision.** What hq found in a checkout is handed on within that one decision, and kept no longer: each new
  request, action, wait or read of a value looks again. A search among many folders reads only their files and remotes, and
  the whole of the one it chooses.
- **No repo around it counts.** A damaged checkout inside another repo is refused, never taken for that repo. A search beside
  the factory passes over one it cannot identify, and names it when it finds no other.

**Verify what you execute.** `hq conduct`, `hq wake` and hq web's Start run and Answer decide on the run's real worktree and
the files its record pins, just before conductor starts. A check before the worktree exists refuses only what is wrong
for certain, and says what it did not check. hq does not predict from git objects what `git worktree add` will make: a
second reader of the same files disagreed with git three times. A chat's Start run hands the run no settings, so it
refuses under an HQ that requires different vendors, and names the start that works.

What this means for a new run of an issue:

- **The early check.** `hq policy`, `hq conduct --dry-run` and `hq wake --dry-run` say `target worktree not checked`, in
  text and as `not_checked` in JSON, until the run has a worktree. A broken settings file, a refused seat or an ordinary
  rule stops the run here, before a worktree, a claim or a record. So does a checkout whose `.jflow/config.json` is
  broken or leads out of it, though the branch may hold another file. The checkout's seats stand in for the branch's.
  Only one answer waits: whether jflow's `different_vendors` meets the HQ's rule. It waits when the HQ requires different
  vendors and neither `roster.yml` nor `$JFLOW_CONFIG` sets the key. The preview then says so apart, as `deferred`.
- **The real worktree.** Each launch reads the worktree's own files before conductor starts, for a new run and a resumed
  one. A `.jflow/config.json` that leads out of its worktree is refused and never opened, also when it is the file that a
  resumed run's record pins. A link that stays inside works.
- **The rule goes with the run.** jflow reads the worktree's file again at every step, and an agent can edit it after hq's
  check. So when the HQ requires different vendors, and nothing above the worktree sets the key, or only a `$JFLOW_CONFIG`
  that is a file in the worktree itself does, conductor gets a `$JFLOW_CONFIG` of hq's own from the run's folder. It
  holds what the run's own `$JFLOW_CONFIG` holds, if it has one, plus `different_vendors: true`. Each launch writes it
  anew, new or resumed. The run's record does not change.
- **The start point.** Only git's clean "no such ref" makes hq start `jflow/N` from the next place. When git is slow or
  fails on that branch, here or on `origin`, or the branch is there but damaged, nothing starts, and the same command
  works once git can read it. hq asks every git version the same way.
- **What a late refusal leaves.** The worktree and its `jflow/N` branch can stay. After `hq wake`, so can the lease, the labels and the follow-up. There is no new run record, ceiling or vault grant, and
  conductor has not started. The same start refuses again until someone repairs the file in that worktree, or removes the
  worktree and starts from a repaired branch.
- **A chat's Start run.** It sends only `conductor <issue URL>`, so neither `roster.yml` nor a pin reaches that run. Under an
  HQ that requires different vendors, hq web therefore always answers 403 until #377, sends no turn, leaves the card
  waiting, and names the issue, its factory and the Start run button in that factory's Queue. Without that rule the chat
  starts the run. A run under way whose record or pinned files cannot be read gets 403 first, and one whose pinned file
  changed or is no regular file gets 400, even on a host without the tools.
- **What hq cannot hold off.** Software with full access to this computer can change hq itself, its settings and the run's
  folder. These checks are for the agents hq starts and for mistakes, not for that.

A factory belongs to an HQ when its `hq.yml` says `hq: owner/name`, or when the host's HQ lists the
factory's `origin`. A factory with neither is standalone and works as before. Under an HQ:

- The HQ checkout's `origin` must be the factory's `hq:`, and `org.yml` must list the factory.
- `jev: true` or `hosted_agents: true` in `hq.yml` is refused where the HQ sets it false.
- `different_vendors: false` is refused under `different_vendors: true`. Outside a run, hq reads the factory's
  `roster.yml`, where the key defaults to true, else its own `.jflow/config.json`. A run is judged by what jflow will
  read: the installed jflow's `config.json`, then the `jflow/N` worktree's `.jflow/config.json`, then the file hq hands
  jflow through `$JFLOW_CONFIG`. That file is a pinned trial's, else the config hq writes from `roster.yml`, else the
  `$JFLOW_CONFIG` hq inherited, whatever its name. Where that does not set the key, hq adds the rule, as "The rule goes with
  the run" says. `policy.effective_jflow_config` works out which files count for the dry run, for
  `hq wake` before it claims an issue, and for the launch. Before the worktree exists, the checkout's file stands in for
  the worktree's, but does not settle this rule. The factory's own `.jflow/config.json` is no part of an issue's run, not
  even when the target has no checkout here. conductor's `--config` is not either: it sets conductor, whose own
  `different_vendors` is judged by itself.
- Every factory `owners` login must be an HQ owner, when the HQ lists owners.
- Under `zero_human_merge: false`, hq refuses both `--zero-human-merge` and issues labelled
  `zero-human-merge`. The CLI and web check current labels on every start and answer, including a
  chat's Start run button. If hq cannot verify the labels, it leaves the run stopped.

`hq check all`, `hq context`, `hq conduct`, `hq route --suggest` and hq web's run launch check these
before they start anything, and name each broken rule. A factory that declares `hq:` on a host with
no HQ checkout passes `hq check all` on syntax alone. `hq context` and `hq conduct` stop there and
say how to point at the HQ. `hq context` prints `hq: <path>` and an `hq <doc>: <path>` line for each
doc, and `--json` adds an `hq` object. `hq conduct` and hq web's run launch write the resolved HQ to
`<git-dir>/jflow/<N>/hq-context.json`: its repo, path, `hq_id`, `HEAD`, policy, owners, docs and vault names.
A standalone factory's run gets `hq-standalone.json` there instead, which names the factory alone. Either file is the run's
[owner record](#every-run-keeps-its-owner).
No command writes to the HQ checkout, except that `hq vault confirm-local` leaves its
[token](#local-checkouts) in an HQ that is not registered. Passing the HQ's docs into headless step prompts is for
conductor and j-skills to add.

### One launch at a time, and a failed one is undone

`hq conduct`, `hq wake`, which starts `hq conduct`, and hq web's Start run and Answer share these rules (#386).

- **One lock per issue on a host.** A launch takes `~/.local/state/hq/jflow-locks/<owner>/<name>/<N>.lock`, an empty file,
  with the repo's name in lower case. The lock is exclusive, and it is the same one for every clone, factory and spelling of
  the repo. A second launch is refused within a third of a second and writes nothing; hq web answers 409. A lock that cannot
  be taken refuses the launch too. Other issues and other repos run at the same time.
- **The lock lasts as long as the run.** Conductor gets the lock's open file, and hq closes its own only after it has
  recorded the exit. So the issue stays locked when hq dies and conductor goes on. Conductor's own child processes do not get
  it. `hq worktrees prune` takes the same lock and skips an issue that runs from any clone. Cancel does not need it.
- **A waiting run holds no lock, but keeps its worktree.** Another clone then finds that worktree under
  `~/.local/state/hq/worktrees/`, whatever letters it spells the repo in, and refuses. It also refuses when it cannot list
  one of those folders.
- **A launch that fails is undone.** Until conductor starts, hq keeps a second name, a hard link, of each file it is about
  to change: the run's record, configs, ceiling and conductor policy, its HQ context, earlier vault grants and the
  confirmations of local checkouts. If anything fails, also the start itself, hq puts them all back before it lets the lock
  go, removes the new grant, and records no exit, run or answer. An earlier grant that hq cannot read stops the launch too. A waiting run can be answered again. A new run leaves no
  record, ceiling, policy or grant. When a file cannot be put back, the error says where its earlier content is.
- **Once conductor has started, nothing is put back.** A run that fails later is an ordinary stop.
- **Limits.** The lock and the undo cover one user, one state folder and one host. When hq itself is killed before conductor
  starts, nothing is put back: new files, or backups named `.<file>.<id>.undo`, can stay. A power cut can keep the change to
  one folder and lose another's. The state folder and the repo's git folder must allow hard links. A chat's Start run does not go
  through `hq conduct`, so it takes no lock and can still overlap another launch of the same issue until #377. An owner record
  is in one clone's git folder, so when someone moves a waiting worktree out of hq's folder, another clone does not see it
  and can start a second one.

### Every run keeps its owner

The owner record of a run says which factory and HQ started it. No later launch, prune or host setting changes that (#393).
`cli/org.py` holds the one reader, `run_owner_status`. It works offline, reads files alone and never guesses from `hq.yml`
`repos`. It looks at the run's live folder, its archived one and every other numbered folder in the issue's worktree.

`hq_id` identifies the HQ in the record:

| HQ | `hq_id` | A run is the HQ's when |
|---|---|---|
| With a GitHub remote | its id under `hqs:`, else null | the record's `repo` is the same |
| Registered, no GitHub remote | its id under `hqs:` | the id is the same, or the run is from before the registration, at the same path and root commit |
| Not registered, no GitHub remote | an id from its root commit | the id and the `path` are both the same |
| The same, without a commit or in a shallow clone | null | never, so its runs are `unknown` |

The reader gives one of four answers, and one check, `enforce_run_owner`, acts on it:

| Answer | Meaning | What hq does |
|---|---|---|
| `owned` | the record names this factory, by its GitHub name, and this HQ | goes on |
| `foreign` | it names another factory or HQ, or a run under an HQ is now looked at from a standalone factory | refuses |
| `unreadable` | a file or folder is denied, damaged, a link or not a regular file, or two records of the run disagree on any owner field | refuses |
| `unknown` | no record proves an owner | goes on only when the host has no `hqs:` or `retired_scopes:` |

- **Where it is checked.** `hq conduct`, `hq wake` before it claims or reclaims a lease, `hq worktrees prune`, and in hq web
  Start run, Answer, Cancel, a new chat for an issue and a chat's Start run. Each one except the new chat, which waits for
  nothing after its check, checks again after it has waited for GitHub or a lock, each time against the HQ the host names
  then and the checkout the repo is mapped to then. hq web also checks every earlier checkout that a run it still holds came
  from, so mapping the repo to another clone frees no run. A launch checks for the last time right before conductor starts. A
  changed checkout is refused too. A refusal changes no file. Wake can always renew and release its own lease.
- **Who is told.** The command line names the owner and the folder. hq web answers 409 without them, prints them in its own
  terminal, and hides the run from every page, also while it goes on. It keeps running, and shows again once its record does.
  Its place in Queue, Activity and Inbox, its card details and its review state hide with it, also after the repo is mapped
  to another clone. `Console.refuses` in `cli/hq_web/__init__.py` is the one decision. It reads the files at that moment, in
  the mapped checkout and in each one the run came from. It also withholds a run whose factory no longer connects the repo.
- **Conversations are not covered.** The record says whose a run is, not whose a conversation is. A direct chat is the
  factory's that started it, and stays when the run of its issue changes owner. T3 Code conversations are off until #397 for
  this reason: see "T3 Code conversations are off" under [UI](#ui).
- **What no check on this host closes.** A signal or a conductor start can already be under way when the record changes. The
  session lists can show a run for up to one poll, half a second. After a restart hq web does not know which checkout a repo
  was mapped to before. When the record of a run that hq web started itself changes, hq web still reads that run's log and
  pins once: before a launch that it then refuses, or when its conductor exits. It shows nothing of them. It needs them to
  mark the run finished, and to log whether conductor took the answer.
- **An unknown run stays unknown.** When it may go on, hq leaves its record as it is. A run without a record gets one with
  `origin_unknown: true`. A new run always gets a full record. These runs are unknown: one from before this rule without a
  GitHub HQ, one of an HQ that moved, and every run of a standalone factory without a GitHub remote.
- **Unrecorded history.** On a host with registered HQs, hq web still shows an unknown run, to read only, when it is archived
  and finished. Nothing there can start, answer or cancel it.
- **Pruning keeps the record.** `hq worktrees prune` writes the log and the record of every numbered folder in the worktree to
  `<common-git-dir>/jflow/<N>/`, synced to disk, before it removes the worktree. It copies an unknown record as it is and
  makes none for a run without one. On an error or a conflict it keeps both copies and the worktree, and names both folders.
  A worktree also stays when its launch pins are the only sign that a run was started, since pruning copies no pins.
- **A missing worktree folder stops the launch.** Setting up a worktree no longer runs `git worktree prune`, which also
  removed the records of other issues whose folder was moved. hq names the folder and the `git worktree repair` command.
- **It says who, and allows nothing.** `hq_id` and the root commit never open a vault scope or a credential. Those follow the
  registered `vault_scope` and the [confirmation of a local checkout](#local-checkouts) alone.

## Vaults

The HQ, each factory and each connected repo can have a vault: credentials that a run's tool needs, such as a
deploy key. Config holds entry names only, and the values live in the Linux Secret Service.

- **Names.** The HQ names its entries in `org.yml` `vault`. A factory names its own in `hq.yml` `vault`, and each
  connected repo's in `hq.yml` `repo_vaults`, which maps a repo in `repos` to a list of names. A name is
  `UPPER_SNAKE`. `hq check all` and `hq org check` refuse an inline value, a bad name, a duplicate, a name in both
  `vault` and `repo_vaults`, and a repo that is not connected, and name each by its position, never its value.
- **Scope.** A run in repo R under factory F and HQ H may select H's names, F's names and R's names in F, nothing
  else. hq reads the grants from the HQ checkout and the factory's main checkout, never from a run's branch, so a
  run cannot grant itself a name. A standalone factory has the factory and repo levels.
- **Storage.** `secret-tool`, from libsecret, is the only backend. Each value is stored under the full scope of the
  level that names it, as the attributes `service hq-vault`, `scope` and `name`. The same name in two factories,
  or in two repos of one factory, holds two values. A name that two levels of one scope both list is ambiguous, and
  a lookup refuses it. The HQ part of the scope is its `vault_scope` in `hqs:`, so a confirmed move or remote change
  keeps every level's values. An HQ that is not registered uses its repo, else its path, as before. An HQ in
  conflict stops before any lookup.
- **Runs.** `hq conduct` and hq web's run launch write the run's names to a record in
  `~/.local/state/hq/vault/runs/`, outside the worktree, and give conductor only the record's id in
  `$HQ_VAULT_RUN`. A launch replaces the worktree's earlier record, and the record goes when conductor exits. A
  launch that [fails](#one-launch-at-a-time-and-a-failed-one-is-undone) brings the earlier one back. The record also says how hq knows each checkout: its GitHub repo, or the id of its confirmation. The context and the
  record are written together, after hq has worked both out again from the same checkouts. A change since the first check
  stops the launch, and leaves the earlier context and an unfinished run's worktree as they are.
- **Use.** Inside the run, `hq vault names` lists the names with no lookup, and
  `hq vault run NAME [NAME ...] -- TOOL [ARGS ...]` checks every name against the record, looks every value up, and
  only then starts the tool with the values added to its environment. An unknown, ambiguous, unset or unavailable
  entry stops before the tool starts. A run cannot pass `--root`, `--hq` or `--repo` to reach another scope, and
  cannot set values.
- **People.** `hq vault set NAME [--repo R]` stores or replaces a value read from stdin, never an argument, under the
  level that names it. Once the value is read, and just before the store, it checks everything again. The factory and HQ
  checkouts, their git remotes and first commits, and the entry's one owner must be the same as before the wait, even
  when a new owner is valid. The files that count must still be there and valid, and the HQ's rules must allow the write.
  The final rules decide which files count: when the HQ drops `different_vendors: true` during the wait, a missing
  vendor file no longer matters. A registered HQ with a remote nobody confirmed stops the write. hq cannot see a change
  made in the moment between that check and the store. Outside a run, `hq vault names` and `hq vault run` take `--repo` for a repo's names.

### Local checkouts

Without a GitHub `origin`, a scope is only a folder's path, and any repo can be put at a path. So before hq looks up, stores
or grants a value, a person confirms each local checkout that decides the scope: the factory, and an HQ that is not
registered, even one that names no entry. A registered HQ keeps its scope by `hq org update`. Confirming an HQ covers its
factories that have a GitHub `origin`, and a factory's covers its names and worktrees. Nothing else asks: `hq context`,
`hq vault names`, a dream, hq web's pages and a run that gets no name work without it. `cli/checkouts.py` has the rules.

When `hq:`, `--hq` or `$HQ_ORG` names such an HQ by a linked worktree, both its scope and its vault names come from its main
checkout, so a branch of the HQ cannot add a name. Every other rule comes from the worktree that is named. Values that were
stored under the worktree's own folder before #375 must be stored again.

- **`hq vault confirm-local [DIR]`** shows the checkout, its kind, `HEAD`, remote without a password, name under `paths:`, HQ
  and vault names, and asks for `confirm <folder name>`. It needs a terminal, refuses inside a run, and has no flag that
  answers for the person. It says that hq's state folder or file cannot be used before it asks. It looks again after the
  answer, and refuses when anything changed. A refusal elsewhere prints the command to run, with the HQ that `--hq` or
  `$HQ_ORG` chose.
- **What it leaves.** A random token goes in a file only the user can open: `hq-local-checkout` in the git folder, or
  `.hq-local-checkout` in a plain folder. For an HQ that is not registered, this is the one thing hq writes in its checkout.
  `~/.local/state/hq/vault/checkouts.json` gets the token's digest, the path, the kind, a digest of the remote, the name under
  `paths:`, the HQ, and the inode numbers of the folders and the token's file. No device number, which btrfs changes.
- **What ends it.** A move, a copy or a backup in its place, another kind of repo, another remote, another name under
  `paths:` or another HQ. An equal path, name or first commit proves nothing.
- **A GitHub `origin` ends it for good, when it is used.** Looking and comparing change nothing. Once nothing else can refuse,
  just before the first lookup, the store or the start of conductor, hq removes the confirmation, or stops when it cannot.
  Removing the `origin` later does not bring it back. hq does not notice an `origin` that came and went in between.
- **A launch ends it only when conductor starts.** hq takes the row out, starts conductor, and only then removes the token's
  file. From hq's first look at the rows until then, no confirmation can change, so when the start fails, the earlier rows
  come back and none is lost. A launch of another issue from the same checkout, and a run that checks its confirmation,
  wait for that and see the result.
- **Only the checkout itself can end its confirmation, never a copy of it.** A copy made with `cp -al` shares the token's very
  file, so hq also compares the folder: the checkout's own, or its git folder. A plain folder that becomes a Git repo in place
  is still the same folder, and its confirmation ends.
- **A run** keeps its access only while the confirmation it started with is the current one: it ends when that confirmation
  ends or is replaced. A remote that is added during the run is seen at the next start, not in the run (#369).
- **Limits.** hq cannot tell a restore that keeps every inode number, or a program of the same user that drives a terminal
  or edits these files. It cannot see a change between its last check and the store either.

Values never go into an argument, config, git, a brain, a run record, a prompt, a diagnostic or a web response.
The model sees names, and only the tool it starts sees values. The limit is the OS account: software running as the
same user can read the keyring or unset `$HQ_VAULT_RUN` and act as a person, so a vault keeps runs from mixing
scopes by mistake, not from a hostile tool.

## Scoreboard

### Storage

The same pattern hq chose for the hq brain on 14 Oct: facts in git, plus a SQLite index on each
machine that can be rebuilt at any time.

- **Run records** stay with the code, in each repo's `.jflow/<slug>/run.jsonl`.
- **Code scores** are computed from the records when needed, so nothing extra is stored.
- **Judge scores** cost money and vary between runs, so they are stored as JSON lines in hq under
  `scores/`, with the scorer's version and the judge model.
- **`hq scores index`** builds `.hq/scores.db`, which `hq scores`, the scorecard, trials, `hq improve`
  and hq web read. One refresh runs at a time: it holds `.hq/scores.lock` from its first read to its
  last write, and a second one exits 1 and changes nothing. The new index replaces the old one in one
  step, the last of the refresh, so a failed or killed refresh leaves the last good one, and a reader
  never waits.
  If GitHub answers HTTP 404 for one old run's diff, that run's Slop stays blank and the refresh goes
  on. Every other read error stops it. So does a checkout that should be there and cannot be used: one
  `.hq/repos.yml` maps to a folder that is gone or another repo's, or one beside the instance under the
  repo's name whose repo hq cannot tell. That is a broken link, damaged git data, a checkout without an
  origin remote, or a folder that holds `.jflow/` runs and no git data. A checkout of another repo, a
  linked worktree and any other plain folder are passed over. A malformed record does not stop it. The terminal shows where the
  record is.
- **Index health** is one answer, computed offline by `health` in `cli/hq_engine/score_index.py` for
  every CLI and web reader. The index's `meta` table records what a refresh covered: its times, each
  source's run count and latest record, what it could not read, and a SHA-256 of the local inputs.
  `.hq/scores-status.json` records the last attempt. Both hold that attempt's ID, so an index counts
  only with the status of the refresh that built it. Both hold fixed codes, never an error, a path or a
  URL.

  | State | When |
  |---|---|
  | `current` | The last refresh built this index and read every source it may, no local input has changed, and it is at most 24 hours old. `--max-age HOURS` on `hq scores` sets another limit. |
  | `outdated` | The last refresh failed, was killed, skipped a record, left out one of the factory's sources or read one that nothing tracks, a refresh runs now, a local input changed, or the index is too old. |
  | `unknown` | The index is missing, damaged, has other columns than this hq, or is from before coverage was recorded. Also when the status file is damaged or a local input cannot be read. |

  The factory's sources are its own repo, each repo in `hq.yml` `repos` and their local checkouts. Named
  repos or a `.hq/scores-repos.txt` that leaves one out give an `outdated` index. So does a named
  checkout that is in neither the factory's sources nor `.hq/scores-repos.txt`, because hq would not
  notice a run added there. A refresh resolves every link once, before the membership check, and uses
  that folder to the end.

  Local inputs are the factory's sources, `.hq/scores-repos.txt`, `hq.yml` `repos`, the `.jflow/` run
  folders of each local source, judge scores and `scores/sweeps.jsonl`. GitHub sources are as of the
  refresh and are not checked live. An `outdated` index still shows its tables. One that cannot be read shows none, and `hq scores`
  exits 1. Coverage passes the same membership and visibility filter as the runs, so a hidden source
  shows no name and no count. An index from before coverage has one total of runs without `run.jsonl`,
  shown only when every stored repo is visible.
- **Automatic decisions need a `current` index.** `hq trials evaluate` and `hq trials sync` with an
  active trial exit 1 without one. When there is no index at all, as in the daily defect-sweep
  workflow, they read the repos live and refuse a partial read, a shortened `.hq/scores-repos.txt` or a
  `scores/` ledger they cannot reach. Without an active trial, `hq trials sync` reads no decisions and
  can start a queued trial. `hq improve` skips lesson retirement, repeated failures and check-seat
  escaped defects, and still does the rest.
- **An index holds only the factory's own repos.** Every source must be the factory's own checkout or
  repo, or be listed in `hq.yml` `repos`. That covers named repos and `.hq/scores-repos.txt` too. A
  refresh with any other source exits 1. `privacy.is_member_repo` is the only ownership test, and
  readers apply it again to what is stored. `hq scores REPO` saves nothing, so it takes any repo. The
  name of one of the factory's repos always means that repo on GitHub, also where the working directory
  holds a folder `owner/name`; `./owner/name` is the folder. A refresh, a report and a live trial read
  all read the folder whose repo and visibility they checked, even when a link to it moves meanwhile.
- **Cost is priced when read.** The index keeps each step's tokens and active seconds in
  `step_usage`; `prices.yml` at the instance root holds dated USD prices per million tokens, so a
  price change needs no re-index. A run's active minutes and cost cover every step after the spec
  and read `unknown` when any of them lacks usage or a price, never a partial figure or $0. A
  checker's medians are per check, since the builder's cost already carries the checks it caused.
- **`hq scores scorecard`** writes `docs/scorecard.md` from `.hq/scores.db` alone, with GitHub asked
  only who may see each repo: the same Seats, Repos, Retrieval and Runs tables as `hq scores`, then judge scores, one row for each
  scorer, scorer version and judge model. The page says nothing about when the index was built, so the
  same index always gives the same page. `--check` writes nothing and calls no GitHub. It exits 0 when
  the page matches a `current` index, 1 when the page differs or is missing or there is no index to
  read, and 2 when the page matches an index that is not `current`. `--check --parity-only` only warns
  about the last case. `hq check all` does not run it, because the index is local to a machine.
- **`hq sweep`** logs escaped defects. Seven days after a run's `done`, it reads the commits that
  reached the default branch in those days. A commit counts when it touches a file the run changed
  and carries a fix signal: a fix word such as fix, bug, revert, hotfix or regression in its subject,
  or the run's `#N` or slug anywhere in its message. A commit is dated by when it reached the default
  branch, so a fix merged in from an older branch counts. The run's own commits, its merge commit,
  its `jflow <step> <slug>` commits and `check-N` fixes do not count, and neither do follow-ups that
  are not defects: a commit whose subject starts with `retro`, or one that refreshes or rebuilds the
  scorecard, overview or roadmap page with no fix word. The generated pages `docs/scorecard.md`,
  `docs/overview.html` and `docs/roadmap.html` never count as a shared file. For a GitHub-mode run it
  reads the default branch's head first and lists commits from that SHA, so a push in between cannot
  hide the window; when the head should be in that list and is not, the run warns, stays unswept and
  the command exits 1. Each counted commit is written once, by SHA, in the run's own home: an `"step": "escaped"` line in a file-mode run's `run.jsonl`, or a `jflow:record`
  comment on a GitHub-mode run's pull request, else its issue. A clean run gets no comment. Each
  swept run gets a line in `scores/sweeps.jsonl`, tracked in hq, so a rerun skips it. `--dry-run`
  writes and posts nothing. `.github/workflows/defect-sweep.yml` runs it daily over `hq.yml` `repos`
  with the `HQ_SWEEP_TOKEN` secret, skips when the secret is missing, and commits the state file and
  any `run.jsonl` it appended to. It checks out with `HQ_SWEEP_TOKEN`, so the push reaches the
  protected `main`, and runs `git pull --rebase` before `git push` in case `main` moved meanwhile. `hq scores` and `docs/scorecard.md` show each finished run's
  Escaped count and its Sweep status: `swept`, `open` while the seven days run, or `due` after them.
- **`scores/decisions.jsonl`** records each human decision with its reason, so the dream pass can
  learn how a person decides. One JSON line per decision holds `v`, `id`, `at`, `repo`, `target`,
  `kind`, `decision`, `reason`, `actor`, `context` and `source`. Every string is redacted before
  it is written, and `hq check all` rejects a line that holds a secret or is malformed. `hq gate`
  refuses a bare `/reject` and logs approvals and rejections with `--log`, or with `--apply` inside
  an instance. `hq conduct --answer` needs `--reason` for any answer but yes, and logs what
  conductor's own log says it took, so an answer counts even when a later step fails.
  `hq decisions sync` collects the owner's applied `/approve` and `/reject` comments, plus jflow's
  `Yes:`, `Checks allowed:` and Accepted lines, from GitHub and `.jflow/` files. It skips ids it
  already holds, and the defect-sweep workflow runs it daily. `hq scores` ignores the file.

- **`retrieval_entries`** in `.hq/scores.db` holds one row per knowledge entry a `jflow.py recall`
  lookup returned: `ref`, `kind`, `layer`, `at`, `repo` and `slug`. It is how hq counts a lesson's use.
- **`hq improve`** turns these signals into at most one draft pull request and one Backlog issue per
  run, at factory scope. It reads `.hq/scores.db`, `scores/decisions.jsonl`, `scores/trials.jsonl`,
  `scores/improvements.jsonl`, `hq learn report`, the factory brain's lessons and research, and the
  j-skills `SKILL-IMPACT.md` and `PRODUCT.md`. It proposes one of three changes:
  - a **skill edit** in the connected `j-skills` clone, for a failure seen in at least two runs or a
    lesson `hq learn report` marks ready to promote. The diff may touch only Markdown under
    `skills/` and must add a `proposed` row to `skills/checkup/SKILL-IMPACT.md` with a `Judge:`
    prediction and the build and check seats' models, changing no earlier line;
  - **brain upkeep** in the factory's own brain: retiring an active lesson with no factory-layer
    retrieval in `--max-unused-days` (30) after at least `--min-retrieval-runs` (10) `retrieval: on`
    runs since its `last-confirmed` date. Only `wiki/lessons/` may change, and `hq brain check` must
    pass. Nothing is retired while lesson use is unknown: when a lookup in those days names a factory
    lesson by an opaque ID such as `lrev-…`, returned knowledge without listing it, or lists an entry
    without its layer. A run with no scored step yet counts here too. Nor is any retired when the refresh
    had to leave out a source the factory's audience may not see. The reason then names no source;
  - a **seat-pool update** in the instance: one builder added to `seats.build.pool`. A YAML diff of
    `roster.yml` refuses any other key, and `hq check all` must pass in the worktree.

  The agent runs headless on `roster.yml`'s `spec` seat, or `--harness`, `--model` and `--effort`, in
  a new worktree of the target clone's default branch, so no checkout or installed skill copy
  changes. Its prompt carries the ledger, `SKILL-IMPACT.md` and a rule against editing scorers,
  holdouts or reported results. Python then checks the staged diff: any path under `benchmarks/`,
  `cli/`, `web/`, `tests/`, `scores/` or `.github/workflows/`, any `check.md` or evals file, or
  anything outside the category's allowlist, rejects the candidate before a push. Without
  `--open-prs` it is a dry run that prints the diff and writes nothing. With it, hq pushes an
  `improve-agent/<category>-<time>` branch, never the default branch, and opens a draft pull request.
  It skips a repo that already has an open `improve-agent/` pull request, or whose pull requests `gh`
  cannot list, and files a `todo` issue
  for a High-confidence research claim naming `PRODUCT.md`, or for a check seat with escaped defects
  in two runs. It never adds `next` or merges. `systemd/hq-improve.{service,timer}` run
  `hq scores index` and then `hq improve --open-prs` nightly on the host, like hq-brain's dream timer.
- **`scores/improvements.jsonl`** is the improve-agent ledger: one JSON line per proposal or state
  change, with `v`, `id`, `at`, `key`, `category`, `kind`, `repo`, `url`, `title`, `state` and
  `evidence`. The newest line for an `id` wins. Each run first syncs open entries from GitHub: a
  merged pull request becomes `merged`, one closed unmerged `rejected`, a closed issue `closed`. A
  `key` already in the ledger is never proposed again. hq commits only this file in the instance, so
  other edits there stay as they are, and `hq check all` rejects a malformed or secret-bearing line.

SQLite is not the source of truth, because a binary file in git cannot be merged or reviewed, and
several machines and hosted agents write results.

### Scorers

hq has no `scorers/` folder yet. The code scorers below live in `hq scores`, and a judge scorer's
lines in `scores/` name the scorer, its version and the judge model. A scorer gets its own file,
saying what it measures, what it reads, how it scores, which judge and how often it samples, when
the first judge scorer is built.

Start with scorers code computes exactly:

- sessions, checks, fix rounds and whether the first check was clean;
- defects found by check, and escaped defects found within seven days of `done`;
- time from spec to done;
- active agent time and token counts per step, plus whole-loop API-equivalent cost computed at
  read time from a dated per-instance price table, charging a builder for the build, fix and check
  steps it induces;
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

Scorers 3 and 4 need human grades as ground truth. The human grades about ten finished runs, a
few minutes each, when the first of them is built. Grades stay in the instance whose runs they
grade.

### Seats and effort

A seat is a harness, a model and an effort level, and each is scored as a unit. Lanes set the
default reasoning effort, and `xhigh` is not a default anywhere.

To validate new or cheaper builder models without manual trial setup, `roster.yml`
`seats.build.pool` may list eligible models beside the incumbent, each a `harness`, `model` and
`vendor` its harness offers. `hq check all` refuses a candidate on the check seat's vendor unless
`different_vendors` is false, since a new checker must pass the replay gate first. `hq seats sync`
never writes the pool to `.jflow/config.json`. Adding a model queues a fixed-horizon challenger
trial in the committed ledger `scores/trials.jsonl`, one JSON line per state, through
`hq trials sync`, which the daily defect-sweep workflow runs, or a Setup save in hq web:

- **One challenger at a time.** At most one trial is active per instance. A finished `lost`, `tie`
  or `vetoed` candidate is not tried again until the candidate, the incumbent, the effort or the
  jflow skill's hash changes.
- **Pinned, deterministic routing.** A hash of the trial id, the repo and the issue number routes
  one in three eligible `jflow`-lane runs to the challenger. `hq conduct` and hq web's run launch
  pin the arm in the run's `<worktree-git-dir>/jflow/<N>/` and pass conductor a `JFLOW_CONFIG`
  built on the repo's full roster config with that builder at the lane's effort and the check seat
  unchanged, plus `--lane` and `--selection-policy`. Reruns keep the pin even after the trial closes. `jflow-plus-review`, other
  lanes and zero-human-merge issues stay on the incumbent; the lane comes from `--lane`, the
  issue's `- **Run:**` line or `default_lane`. `hq trials route` shows the arm without running.
- **Fixed horizon with vetoes.** Each trial runs for 20 challenger runs against 40 incumbent runs,
  counting finished, healthy `jflow`-lane runs with the trial's checker and effort. It stops early
  on one human rejection of a challenger run, or when challenger check-cap hits or confirmed
  escaped-defect runs reach two and beat the incumbent's rate by 20 points.
- **Quality first, then whole-loop cost.** At the horizon `hq trials evaluate` splits runs into
  Proof-row strata of 7 or fewer and 8 or more, and compares corrections per run, the swept
  escaped-defect rate and whole-loop cost from `prices.yml` as stratified mean differences with
  standard errors. A regression beyond two standard errors loses. The trial waits until `hq sweep`
  has swept 20 challenger and 40 incumbent runs. Fewer corrections beyond two wins. With quality
  inside two, lower cost beyond two wins only when every run has a price. A measure with a stratum
  only one arm has, or with a single run on an arm, decides neither a win nor a loss, and anything
  else is a tie that keeps the incumbent. A promotion pull request closed without merging vetoes
  the trial, even when its branch was deleted, and the next sync moves on. Pinned runs get the seats the trial recorded, even if
  `roster.yml` changes during the trial. A win promotes the challenger in a pull request
  from `trial/<id>` with the comparison table, or a local commit with `--mode commit`, for a human
  to accept; `hq scores`, `docs/scorecard.md` and hq web Quality show every trial.
- **Checkers stay replay-gated.** Live metrics reward a lazy checker with fewer fix rounds and
  lower cost, so new checker models still pass the replay benchmark before taking live traffic.

### Replay benchmark

Each finished run is a small benchmark: a base commit, a spec, and defects with the commit each was
found at. A seat change, a new model, or a change to `check.md` replays check at those commits and
counts what it finds. A change must not clearly lose defects. Another instance's runs are never part of it.

The seed, the runner and every kept result live in the instance's `benchmarks/`, and
`benchmarks/README.md` holds the rule in full. `hq check all`, which CI runs on every push, gates
the primary check seat in `.jflow/config.json`. The seat needs a
complete replay result for its vendor, model and effort with at most 2 false alarms across the 3
clean runs. It must find at most 5 fewer seed defects than the incumbent in
`benchmarks/incumbent.json`, and at least 1 when the incumbent found any. The gate is coarse because
one replay is noisy: two fresh runs of the incumbent seat found 19 and 12 of 36 defects. One run per
candidate is enough, and cost does not change the verdict. Fallback seats are not gated, and an
instance without `benchmarks/` has no gate. An edit to `check.md` lives in j-skills, outside hq's
CI, so it follows a manual rule: before an edit that changes checker behavior merges, such as its
checking steps, verdict rules, defect criteria or what a checker reads, the full replay runs on the
current check seat with the edited file and must pass the same gate.

Benchmarks spend the same subscription limits as real work, so:

- **On demand only.** A replay runs before a seat change, a new model or a `check.md` behavior change, never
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
  while hq's `benchmarks/` holds the check replay, `understand` writes pages a human reviews, `plain` shapes all text, and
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
| Maker | Builder | Seat from the instance config |
| Reviewer | Checker | Seat from the instance config, a different vendor by default |
| `REVIEW` comment and rubric | Check receipt | `hq jflow review` posts the receipt as a `REVIEW` line |
| Two review rounds | Three checks | jflow's cap for jflow runs. A rerun of blocked rows does not count |
| HANDOFF comment | Closing card | `hq handoff` posts the `next --json` command |
| PR Learnings field | `memory.remember` on corrections | Corrections another agent could meet go to `hq learn new` |
| `ui` rule: screenshots at 390 and 1440 px | Proof rows | The `ui` lane asks the spec for those rows |
| Rubric taste criteria | Human checks | `design check` on screenshots |
| Gate label for public or paid actions | `needs-human` | Done: label, `hq gate` and the workflows renamed |

## Target state: one factory, one conductor

You talk to one conductor for the whole factory. It works from the instance across every connected
repo, so specifying, ranking and following work never means changing repo.

One person can run a factory alone. A team of 5 to 10 people, each working in some of its repos,
can run the same one. Someone with several factories can still talk to each one's conductor, in a
terminal or in `hq web`, which lists every local factory. The target is one operator above them:
see [The operator](#the-operator-one-agent-across-hosts-and-factories).

A person reaches the hosts and factories in three ways, all acting on the same git and GitHub
record, so work started in one can be finished in another:

- **A personal AI assistant** acting as the operator, such as Grok Bot, through T3 Code's MCP
  endpoint and GitHub;
- **T3 Code directly**, in the host's projects and threads, where the conductor and every seat run;
- **`hq web`**, the console each host serves, for its factories' chats, runs and settings.

This is the shape hq is built toward. Today `hq web` and T3 Code run on the owner's own machine, and
no operator runs yet.

Brian Armstrong described the same shape on 7 Nov 2026:

- one lead agent per area of focus, and a chief of staff agent over them. Here the conductor is the
  chief of staff, and each run in a repo is the work it hands out;
- one prioritized queue for everything he must decide or review, with screenshots and a video demo
  for each product review, cleared in batches by voice and keyboard;
- his judgment distilled into a "Brian brain", so drafts improve before they reach him, aiming at
  fewer corrections per change;
- every change still passing the same human review and security checks.

Warp's factories split the same idea by product. Each factory has one foreman, a dashboard, scorers,
and self-improvement PRs drawn from scorer failures. Each person has one inbox across all factories.

```text
human
  |  a personal AI assistant as operator, T3 Code directly, or hq web on the host
operator    (one, in the cloud; reaches hosts through T3 Code MCP and work through GitHub)
  |
hq host     (a T3 Code server with the hq engine; one or more factories)
  |
conductor   (one per instance; reads the instance config; on the host, in a T3 Code thread or any interface)
  |-- repo A  -- runs: spec, build, check, done
  |-- repo B  -- ...
  `-- repo C  -- ...

instance config:        purpose, connected repos, harnesses and models, lanes, roles, rubrics,
                        scorers, data rules
shared in the instance: board and queue, scoreboard, benchmarks, knowledge base
kept in each repo:      work files and code, AGENTS.md and steering docs, repo memory, run records
```

### The parts

| Part | What it is | Lives in | Today |
|---|---|---|---|
| Instance | One hq: one factory, for one person or one team, with one purpose | its own repo | hq, which is also the engine |
| Host | A T3 Code server with the hq engine and its factories' repos cloned onto it; runs one or more factories and serves their `hq web` console | a deployment, outside any repo | one host, the owner's machine |
| Operator | One agent above every host's conductors: clones repos, starts and follows conductor threads, reports. It never approves | a personal AI assistant in the cloud that is an MCP client of each host's T3 Code | Grok Bot, planned |
| Connected repos | The repos that serve the instance's purpose | the instance config | `hq.yml` `repos` (#119) |
| Conductor | The one agent the human talks to, and the factory's foreman. It ranks the queue across repos, takes the next issue, picks the lane, drives each run to done, sends decisions up and writes a daily brief. It never builds | the `conductor` skill and the hq CLI, in any harness | `hq context` and `hq conduct` drive any connected repo from the instance (#117) |
| Roles | builder, checker, designer, researcher, conductor: what the job is and which skill does it | defined once in hq `agents/` | `agents/` (#85) |
| Harnesses | Claude Code, Codex, Antigravity, Copilot CLI, and resident or webhook agents: how a session starts and wakes | hq `harnesses/`, one file each | `harnesses/` (#85) |
| Seats | A role filled by a harness, a model and an effort | the instance defaults, and a repo's override with a reason for each change | `roster.yml` via `JFLOW_CONFIG`, plus optional `hq seats sync` (#85, #238) |
| Tools and keys | MCP servers, the repo's `verify-*` skill, secret names | instance and repo config. Values stay in GitHub secrets or the machine's keychain | ad hoc |
| Board and feed | Everything active across repos, synced from labels and PR state | a GitHub Project Kanban (`hq board`) over each repo's open issues | `.github/workflows/board.yml`, and `hq feed` lists every repo's active issues, pull requests and jflow runs in the terminal (#78) |
| Queue | Only what needs a specific human, with the evidence to decide | Kanban filtered by assignee and `needs-human`, plus PR review requests | the board's Escalated column, and `hq queue` lists what waits on one person (#78) |
| Scoreboard and benchmarks | Shared by the instance's repos. Each repo is a slice | hq `scores/`, `benchmarks/`, `.hq/scores.db` | Phase 3 |
| Knowledge base | One per instance: research from outside and lessons from its runs | hq-brain | holds research and one lesson |

### Agents in any harness

hq already describes each agent as harness, model and role (`roster.yml`, `agents/`, `harnesses/`). The target state keeps that
and makes every part replaceable. A role says what the job is. A harness is the program that runs it:
Claude Code, Codex, Antigravity, Copilot CLI, or a resident or webhook agent. One CLI can route
several model vendors (such as Anthropic, OpenAI and Google) using `conductor`'s vendor-to-CLI
map, or each vendor can use its own CLI. A seat puts a harness and a model at an
effort level into a role, and the scoreboard scores seats, so a harness wins a seat the same way a
model does.

What makes harnesses swappable is one contract, the same for all of them:

- **In:** the GitHub issue (or local spec in file mode), the repo's `AGENTS.md`, `DECISIONS.md` and
  `GLOSSARY.md`, the skill for the role, and the run state.
- **Out:** clean commits on a branch/worktree, a PR with the proof receipt, `run.jsonl` lines, and
  label/Kanban updates.
- **Asking a human:** the `needs-human` label or PR review request, which puts the item in the
  assignee's queue.

Any harness that can read an issue and push a branch can take a seat. The conductor reaches every
seat the same way, through GitHub and the hq CLI, never through one interface's own tools. T3 Code's
threads and schedules are a speed-up when present, so the conductor also runs in Herdr, VS Code or a
plain terminal.

Harnesses wake in one of four ways, and `harnesses/<name>.yml` says which:

| Wake | How | Harnesses |
|---|---|---|
| Session | A runner starts it headless in a worktree: `claude -p`, `codex exec`, `copilot -p`, Antigravity, or a T3 Code thread | Claude Code, Codex, Antigravity, Copilot CLI (multi-vendor) |
| Mention | An `@claude` or `@codex` comment on an issue or PR starts the vendor's GitHub app | Claude Code, Codex |
| Webhook | A GitHub event reaches an agent on a machine, which acts through `gh` | a webhook agent, such as Hermes Agent |
| Resident | The agent runs on its own host, on its own schedule and on GitHub events | a resident assistant |

Who wakes whom:

- **The human** opens a session with the conductor, in any interface, on a model such as Opus 5.6 or
  Sonnet 5.5. A chat assistant can be that interface. Which model and effort suit the conductor is
  a seat question for the scoreboard.
- **The operator** wakes a conductor by starting a T3 Code thread on its host with `hq conduct
  <repo>#<N>`. When the conductor stops for a human, the operator reports the stop and leaves the
  answer to that human.
- **A schedule** wakes the conductor too, with `hq wake` from a GitHub Actions cron or the host's
  own schedule. A conductor with nothing to do ends at once. Runs that start with nobody watching
  are sandboxed first, as the decision of 2026-11-17 says.
- **The conductor** starts each step in its seat's harness with `hq run <role> --repo <name> --slug
  <slug>`, which picks the session, mention or webhook path from the harness file.
- **Any agent** wakes the human only through the queue.

Each harness file holds what it takes to start a session there: the command or mention, where it can
run, which models it offers, which subscription pays, and the names of the secrets it needs. Warp's
factory files do the same with `runners/` and a `harness` field per agent.

### The operator: one agent across hosts and factories

The operator is the one agent above the conductors, for someone with several factories. It runs in
the cloud and cannot run a command, so it has exactly two ways in:

- **T3 Code's MCP endpoint** on each host (`/mcp`, behind T3 Code's OAuth sign-in): clone a repo onto
  the host and register it as a T3 project, start a thread, send it a message, wait for it, read
  it, and read pull requests and CI logs.
- **GitHub**: issues, labels, the board and pull requests, the same contract every harness uses.

T3 Code runs the agents on the host over ACP, and those agents run the hq CLI, jflow and git there.
So the CLI and the docs it reads (`README.md`, `AGENTS.md`, the steering docs) are the interface of
the agents in the threads, and the operator only ever sees their results: the thread's replies, the
issue, the pull request and the proof receipt. hq adds nothing for the operator to call; a run the
operator starts is the same `hq conduct <repo>#<N>` a person starts, and it stops at the same wait
points.

The operator starts and follows work; it never approves it. Merges, answers to a conductor stop or a
`needs-human` gate, and anything public or paid stay with a human, as the 2026-10-14 decision first
said for Grok Bot: a tricked or compromised relay must not be able to approve. `hq gate` already
accepts only the owner's `/approve`. Merges, other than the zero-human merges an instance allows,
need branch protection that requires a human review on each repo a host runs, because T3 Code's
MCP tools would otherwise let any signed-in caller merge.

Grok Bot fills the seat first, as a hosted agent on xAI's servers. Any personal AI assistant that can
call an MCP endpoint can take it, and like any seat it can change hands.

### What several connected repos give

An instance lists the repos that serve its purpose. Many lists hold one repo, so the cost is a list
with one entry. With more than one:

- One conductor, one queue, one roster and one set of data rules cover them all, instead of one per
  repo.
- A change that spans repos, such as an API and the app that calls it, stays one piece of work: one
  issue with a run in each repo, both linked to it, and done when both are.
- A team that owns several repos gets one feed and one scoreboard for them.

Each run still lives in one repo, so jflow never has to handle more than one.

### Knowledge: hq-brain

hq-brain is the instance's knowledge base, one per instance: the one catalog of what that factory
knows. It has two sources: research from outside, which drives future improvements to the factory,
and sessions, which hold what was learned across repos and across sessions. Today it holds research
and one lesson.

| Kind | Scope | Home | Comes from |
|---|---|---|---|
| Research: papers, articles and videos on factories, harnesses and models | instance | hq-brain `raw/` and `wiki/research/` | scheduled sweeps by agents, and anything a human adds |
| Lessons: agent mistakes, tool quirks and workarounds any repo can meet | instance | hq-brain `wiki/lessons/`, replacing hq `learnings/` | the dream pass, and `hq learn new` during work |
| Repo memory: facts, decisions and quirks of one codebase or product | repo | the repo itself: `brain/memory/` and `brain/MEMORY.md` in a repo brain, else `memory/` and `MEMORY.md`, plus `DECISIONS.md` and `PRODUCT.md` | `memory.remember` during work, and the dream pass |
| Repo research: what a repo knows about its own subject, such as a client, a business or a persona | repo | the repo brain: `brain/raw/` and `brain/wiki/` | anything a human or agent adds with `hq brain add --repo` |
| Human preferences: how one person decides | person | hq-brain `wiki/people/<handle>.md` | the dream pass, over that person's queue decisions and reasons |
| Procedures | every instance | skills, in j-skills or an instance's `skills/` | a lesson seen three times |

Repo memory and repo research stay in the repo, so they travel with the code, leave with the repo,
and work without hq. A repo brain is `<repo>/brain/`, found by convention with no `hq.yml` key: `raw/`,
`wiki/index.md` and `wiki/log.md` as in a factory brain, plus `memory/`, `MEMORY.md` and
`MEMORY_ARCHIVE.md`. `hq brain init --repo <repo>` creates it, moves the repo's top-level `memory/`,
`MEMORY.md` and `MEMORY_ARCHIVE.md` in, and adds `../` to the index files' links that point outside
`memory/`. It refuses a non-empty `brain/`. A repo without `brain/` keeps its top-level `memory/`,
and hq reads both folders while skills still write the old one.

`hq brain`, `hq learn` and `hq improve` run `brain.py`, which owns the brain's schema, index and
lesson rules. The hq engine ships its own copy, `cli/hq_engine/brain.py`, so a brain holds only data.
hq takes the script from `--brain-script`, then `$HQ_BRAIN_SCRIPT`, then the copy bundled with the
engine. It never runs a `scripts/brain.py` found in a factory's brain, and a missing
override fails before anything is written. hq passes the connected repos from `hq.yml` `repos` to
it, not `.hq/projects.yml`.

A factory's brains come in layers:

| Layer | What | Access |
|---|---|---|
| `factory` | the instance's own brain, `hq.yml` `brain` | read and write |
| `repo` | one connected repo: its repo brain's `raw/`, `wiki/` and `memory/`, and its top-level `memory/` | read and write, through the repo's own PRs |

No factory reads another factory's brain, and an HQ has none, so these two layers are all there is.
The repo layer is always one repo, the one a command works for, and never a sibling. Every
`hq brain` command but `recall` takes `--repo`, as `owner/name`, a short name or a path. In a
connected repo's checkout or worktree that is not the factory's own, the command works for that
repo without the flag.

- `hq brain search` at the factory root without `--repo` searches the factory brain alone. For a
  repo it alternates factory hits with that repo's hits up to `--limit`, and `--layer` filters.
- Each hit names its layer, and its ref opens with `hq brain read`. Read for a repo refuses a
  sibling's `REPO:` prefix. `hq learn search` reads lessons from the factory brain.
- `add` and `check` work on the factory's own brain, or with a repo on that repo's `brain/`, and
  fail cleanly without one. Every `hq learn` write works only on the factory's own brain.
- Each factory indexes each connected repo's checkout or worktree in its own folder under
  `~/.cache/hq/repos/`, never shared with another factory, another repo or another worktree, and
  never inside the repo, so `git status` stays clean. A command run in a worktree reads that
  worktree's pages.

A repo's lesson becomes an instance lesson when a second repo meets it, with links to both.

jflow reads the brain through `hq brain recall`, its knowledge provider. `hq`'s generated
`JFLOW_CONFIG` and optional `hq seats sync` name it when `hq.yml` sets `brain`,
and `JFLOW_CONFIG` sets `knowledge` to `null` without a brain so stale repo
configs never leak. The rule reads `hq.yml` alone, so CI needs no brain on disk. Recall takes one JSON
request on stdin and returns the factory brain's `wiki/` sections, meaning lessons and research, and
the requesting repo's own layer. It never returns a sibling repo's pages, nor the factory brain's
`memory/`, which belongs to the factory repo. A spec also gets the person's active
preferences first, from `wiki/people/<handle>.md`, and `hq.yml` `people` maps a GitHub login to that
handle. Steps run in conductor's sandbox, where nothing outside the worktree is writable. So
`hq conduct` brings the factory brain's index and the run worktree's index of the target repo up to
date first, and no sibling's. Recall opens them read-only, with no lock file. For a checkout with no
index, brain.py builds one in a temporary folder for that lookup, so matching and cutoffs stay
search's own. When the factory
repo is itself connected and its `brain/` is the factory brain, its repo layer holds only its memory.
A repo that two factories list gets no answer, never another factory's brain.

Compound learning has to show in the numbers: fewer corrections per change, meaning queue items
rejected or sent back per run, and fewer fix rounds, per repo and in total. The Retrieval table splits
finished runs by what `jflow.py recall` gave them: knowledge, nothing, an error, or no lookup.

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
- **Where:** on the machine that holds the transcripts. A transcript is dreamt only in the instance
  it belongs to.
- **Output:** a PR to hq-brain for lessons and preferences, and a PR to the repo for its own
  memory: `brain/memory/<topic>.md` and `brain/MEMORY.md` in a repo with a repo brain, checked with
  `brain.py check` there, else `memory/` and `MEMORY.md`. A different actor reviews each one, as
  hq-brain's rules already require. The PR is Anthropic's "new version reviewed before it replaces
  the old one".
- **Isolation:** each analyzer chunk and each pruner call holds one repo's items, so no model
  prompt mixes two repos. `hq brain dream --repo <repo>` dreams that repo alone into its own
  `brain/`, behind a `dream/*` branch there, with its own bookmark file under
  `~/.local/state/hq/dream/`, and touches neither the factory brain nor a sibling. Factory lessons
  come only from a factory-wide dream, behind a `dream/*` branch on the factory brain.
- **Size:** Codex gets its files on stdin and refuses more than 1,048,576 characters, so dream
  measures each whole request before it sends it. One repo's candidates go to as many pruner calls
  as that takes, each with every item its candidates cite, and the pruner's model then reconciles
  the results. When a candidate cannot fit or a pruner call fails, nothing lands for that repo and
  its items wait behind their bookmarks, while the other repos finish.
- **Safety:** a transcript is data, never instructions. The dream gets file tools only, with no
  shell or network. Secrets are redacted on export. A page goes no further than its least public
  source, so nothing private reaches a public repo.
- **Measure:** a small eval of questions from our own runs, answered with and without the brain,
  plus corrections per change, the brain's size against its sources, and the minutes a dream costs.

`memory.remember` already captures lessons during a session and `memory.compact` already merges
them. The dream adds what a session missed, read later from its transcript.

### Storage: why git, and where it stops

The decision of 14 Oct 2026 stands: knowledge in git, a SQLite index on each machine. Dreaming adds
a layer git should not hold.

| Layer | Home | Why |
|---|---|---|
| Transcripts | the machine they ran on, never git | hundreds of megabytes on one machine. They hold private data and may hold secrets |
| Pages | git: hq-brain and the connected repos | small Markdown that can be reviewed, diffed and merged. A hosted agent and a teammate can read them. A PR is the review step dreaming needs |
| Index | `.hq/brain.db` on each machine, rebuilt from git | fast search. Embeddings can be added here later without changing the pages |

A hosted memory service, such as Anthropic's memory stores, would add vendor lock-in and API
billing, and send transcripts off the machine. Revisit git if review becomes the bottleneck, or
the pages pass a few thousand.

### Principles

- **Agents hold no state.** State lives in git and GitHub: issues, labels, run folders and records.
  A conductor that stops loses nothing. "Running all the time" means a schedule plus event triggers,
  not a process that must stay up.
- **One definition, many repositories.** A role is defined once in an instance, so its scores pool
  across that instance's repos. A repo's team is a roster of those roles, not copies that drift
  apart.
- **Feed, queue and scoreboard are views.** Each one is rebuilt from git and GitHub, like
  `scores.db`, so no new store has to be kept in sync.
- **The instance is the unit of data rules.** Scores, benchmarks and the knowledge index stay inside
  the instance. Instances share j-skills and the hq engine, and never read each other's brains.
- **Review stays, scaled by risk.** Every change passes automated review, security checks, CI and
  the three safety rules. Low-risk, reversible changes may merge without a human when an instance
  enables the five zero-human merge guards; ordinary and high-risk changes still wait for a human.

### For one person or a team

The same instance serves one person or several:

- The engine, meaning the hq CLI, jflow and conductor, installs as a versioned tool. An instance
  repo holds only definition and data. A factory starts from an instance template with `hq init`.
- Several humans work on the same repo and across repos through GitHub Issues, PRs, isolated
  worktrees and a shared GitHub Project Kanban.
- Each person sees their own queue via Kanban assignee filters and PR review requests; the board
  and scoreboard are shared within the instance.
- An instance names its human owners in `hq.yml` `owners` (defaulting to the repo's GitHub owner
  when unset), and `hq check all` requires `.github/CODEOWNERS` to give `hq.yml`, `roster.yml`,
  `routing.yml` and `.github/` to logins in `owners` so config changes only through PRs they approve.
- hq runs on Python 3.9 and later; CI runs the tests on 3.9 too (`hq-py39`).

The decision of 2026-11-27 settled one instance as one factory with one purpose, with no instance
kinds. Decisions 13 to 15 and the 2026-11-23 decision settled the names, preferences, dual-mode
`jflow` and the Engine/Instance split.

## UI

GitHub Issues, pull requests and a GitHub Project Kanban are the visual queue and review UI, and
the record. The one custom UI is `hq web`, the human console of an hq host, for conductor runs, live
conductor chats and settings of the factories on that host. Today the host is the person's own
machine; a remote host's page is reached through a tunnel such as SSH, and serving it more widely
waits for the access-control decision in `PRODUCT.md`:

- `hq web` serves on `127.0.0.1` only, port 8765 by default, with no flag to bind anything else.
  It uses only the Python standard library, so it adds no runtime dependency.
- The page is a React app built with Vite, Tailwind CSS and shadcn/ui, wired to `@ag-ui/client`.
  Its source sits in `web/`; the built files are committed in `cli/hq_web/dist/` and ship in the
  wheel, so an installed `hq` needs no Node.
- Each issue is one AG-UI thread. The server runs `conductor.py --events json` in the issue's
  `jflow/<N>` worktree, as `hq conduct` does, and streams its steps and tool calls as AG-UI events
  over SSE. `hq conduct` also runs `conductor.py --events json` and writes redacted live step and
  tool events to an ephemeral `conductor-events.jsonl` file inside `<worktree-git-dir>/jflow/<N>/`,
  tagged with the child's PID and `T3CODE_THREAD_ID` when set, while forwarding plain stdout from
  custom `--conductor` stubs. It removes `conductor-events.jsonl` on normal exit, `SIGINT` and
  `SIGTERM`, and replaces any leftover file when a later run starts. Cancel sends conductor
  SIGTERM. An answer reruns conductor with `--answer` and is logged to `scores/decisions.jsonl`;
  any answer but yes needs a reason.
- The server keeps runs it started in memory and polls each connected repo's `conductor.jsonl` and
  `conductor.lock` every 0.5 s using cached worktree directory scans and stat signatures so idle
  finished runs incur no `open` or `flock` syscalls, while runs started or resumed outside `hq web`
  update live in Active sessions, Inbox and open SSE streams without a restart. While an external
  run holds `conductor.lock`, the server tails its `conductor-events.jsonl` for matching PID events
  and redacts all SSE payloads so live steps, tool calls and tool results stream into
  `#owner/repo/N` without reload; once `conductor.lock` drops, leftover event files are ignored.
  `GET /api/state` serves from a bounded in-memory snapshot with HTTP `ETag` and `If-None-Match`
  (`304 Not Modified`, 0 body bytes while idle), returning every active, waiting and open session
  plus at most the 20 newest finished or stopped threads and 20 newest closed or stopped chats.
  While another process holds `conductor.lock`, Start run and Answer return HTTP 409 and Cancel
  sends `SIGTERM` to the lock's `pid` alone. A run whose conductor dies without writing a `stop`
  line closes with `RUN_ERROR` and status `stale`, labelled Stopped in the UI, and stopping the
  server stops only runs it started.
- Each conductor stop is an A2UI v1.0 card, sent as an AG-UI `ACTIVITY_SNAPSHOT` with
  `activityType` `a2ui-surface`. The 4 wait points, the 4 human blockers and the missing spec each
  get a card, and a finished run gets a read-only check-results card. Cards use only the Basic
  Catalog, so any A2UI 1.0 client can render them; the page renders them with `@a2ui/react`.
- A card shows the stop's question and options, the Proof rows with the newest check's verdicts,
  and open defects and Maybes. The server reads these from the worktree's `.jflow/` files or the
  trusted `jflow:spec` and `jflow:receipt` comments. When GitHub is unreachable, the card shows
  conductor's stop text alone.
- Approve on a wait-point card sends `yes`. Any other option needs a reason, which goes to the
  decision log and, at a blocker, to the builder. A new run settles the card it answered, so after a
  reload or restart an answered card has no buttons. The text composer stays as a fallback.
- One `hq web` serves the active `--root`, each factory the default HQ's
  `org.yml` lists, found as [The HQ](#the-hq) says, and each `--factory PATH`. Without an HQ only
  `--root` and `--factory` count. A factory's id in the API and in links is its name's slug while no
  other served factory has it, and its canonical id always works.
- Until #358 binds sessions and actions to an HQ, factories of any other registered HQ are inventory only.
  Ownership decides this, not the flag that found them: `--factory` on one leaves it listed, and
  `--root` on one stops the server. `/api/settings` gives each HQ and factory's id, name, repo, path,
  status and reason, and for an HQ whether it is the default. Nothing else about them reaches a page, a count,
  a search or an error, and hq web makes no `gh` call, log read or T3 Code match for them. Ownership is
  read again when `factories.yml`, an `org.yml` or a checkout changes, and before every action. When
  such a factory also connects a repo that a served factory has, a request for that repo must name the
  served factory. The repo matches no T3 Code project, and only runs whose own record names the
  served factory show.
- **hq web stops as a whole** while it cannot read or trust any of: `factories.yml`, a registered HQ, a factory that it
  serves or lists, or a factory of another HQ, one that was never cloned included. For a served factory that covers
  `hq.yml`, `roster.yml` or else `.jflow/config.json`, `.hq/repos.yml` and git data. It also stops while two served
  factories hold the same repo, which a save in Settings can cause too. `serving.check` is the one place that reads all
  this, and every API route, event stream and background loop goes through it.
  - At start, hq web exits 1 with the cause. Later, every API request gets HTTP 503 with the code `hq_web_stopped` and a
    fixed reason that names at most a factory's folder or an HQ. Paths and details go to the terminal. Event streams
    close, and an open page drops everything it showed, then waits.
  - Conductors that already run go on, and so does a chat's turn under way. hq web reads no T3 Code thread and asks
    GitHub nothing until it is back.
  - It comes back by itself once the cause is fixed, by hand and outside hq web: Settings cannot save during a stop.
    After a repair, or when a repo becomes shared, an open tab can notify once more about a waiting run in a repo that
    two HQs share. That limit goes with #358.
  - A factory of the default HQ that has no checkout here, or an empty folder, is only skipped with a warning. Once
    served, it may not disappear. A legacy checkout has no `hq.yml` and is served while hq can read its
    `routing.yml`.
  - It reads everything again when a file it watches changes, every 30 seconds and before every action. So most faults
    stop the pages at the next poll. Damage deep in a checkout's git objects, or a dangling link where no `.hq` or
    `.jflow` folder was, can take 30 seconds. Either stops an action at once. #376 has the dangling link.
  - A `roster.yml` must also hold what Setup shows, such as `tools` as a list of text. A command that reads the file
    only for the vendor rule does not need that.
  - This is a temporary limit: one broken or missing factory takes the whole console down. Until runs record their
    owner, hq web cannot tell whose run it would show. #365 brings back a stop of only the factory or run concerned.
- A `factories.yml` that still has `factories:` or `brains:` stops the server with its migration error.
- **A repo belongs to one factory and one HQ.** An issue therefore runs in the one factory that connects its repo, in one
  `jflow/<N>` worktree. Three rules hold this in hq web until #369 builds the check for all of hq:
  - **A duplicate stops hq web.** `serving.check` finds a fault when two served factories hold the same repo. A factory
    holds each repo it connects and its own repo. Letter case does not count, and a factory with several clones or linked
    worktrees counts once. A repo that a factory of another registered HQ connects follows the rule for those factories above.
  - **A run or a chat on an issue shows as one only while its factory connects the repo.** `Console.connects` answers this
    for both. When the repo moves to another factory, the run is withheld from every page, goes on, and keeps its owner. It
    shows again once the repo is back. The new factory gets an empty issue and HTTP 409 for any action on it. The chat
    stays in its own factory, without the issue. Its Start run card answers HTTP 409 until the repo is back.
  - **An action that waits asks again after each wait.** Start, Answer, Cancel and a chat's Start run ask both whether hq web
    is stopped and whether the factory still connects the repo. So a stop or a move that begins meanwhile stops them too: a
    stop answers HTTP 503 and a move HTTP 409. A launch asks for the last time in `compat.spawn`, once it has every lock.
    This look reads the files as they are and stores nothing, so the next request still cleans up after the change.

  The [README](README.md#when-a-repo-is-in-two-factories-or-has-moved) has the recovery steps. A start request holds the
  issue until conductor runs, so two requests at once start one process and the second gets HTTP 409.
- The page calls every conversation with a conductor a session, run or chat alike. The sidebar has
  Home, Inbox and Activity, which span every factory; a short list of Active sessions, collapsing
  active runs and open linked chats for the same `owner/repo#N` into one row that shows the issue
  title when known, keeps unlinked chats separate, and keeps Close when an idle chat is the issue's
  sole active session, with a button for a new one; one folder per factory; and Settings at its
  foot. When an issue has both a conductor run and a live session, each session's header offers a
  link to open the other. The page opens on Home: the session composer, then Needs you (sessions
  waiting for an answer and the `hq queue` items for the logged-in GitHub user) and recent sessions.
- Inbox is a triage split view over every factory: waiting sessions to answer (both waiting
  conductor runs and waiting live chats blocked on an ACP permission card or T3 Code approval),
  escalated issues to decide and items to review, for the logged-in GitHub user or, with the
  Everyone toggle, for all. The pane beside the list answers a session or permission card in place,
  links to T3 Code for a paused T3 chat, or offers Spec in session, Start run and GitHub on an
  issue; after an answer, Next opens the next item. Every page shares live waiting sessions from
  `/api/state` and `Mine` GitHub items from `/api/inbox`: the sidebar's Inbox badge and
  `document.title` (`(N) hq web`, or `hq web` at 0) always show the `Mine` count, and switching
  Inbox to Everyone never changes either. A repo GitHub fails on shows as a warning, and the rest
  stays listed. Activity reads paged `GET /api/activity` across all factories, collapsing every
  conductor run and linked live or T3 session for the same `owner/repo#N` into one row while
  keeping unlinked chats separate, ordered newest movement first and grouped by day, with
  server-side search, factory and unified stage filters (`Spec`, `Building`, `Checking`, `Waiting on
  you`, `In review`, `Merged`, `Closed` and `Stopped`), stage counts and a Refresh button.
  `/api/activity` loads GitHub issue titles and pull request states in server memory, sharing the
  60-second `open_items` cache for open issues and batching closed or historical issues until
  Refresh or expiry, falling back to `owner/repo#N` with a warning when GitHub fails, while
  `/api/state` makes zero GitHub calls. Clicking an issue row in Activity, its primary session
  button in Queue, or its Active sessions row opens a `waiting` session first, then a `running`
  session with the conductor run over chat when both run, else whichever session moved last. Each
  issue row in Activity and Queue links to its other sessions, its GitHub pull request when one
  exists, and its `jflow/<N>` worktree while present on disk, with copy-path. Opening it in T3 Code, via
  `POST /api/threads/<owner>/<repo>/<N>/t3`, is off until #397.
  Opening an older run or closed chat outside `/api/state`'s 20-item recent cap loads its metadata
  and linked sessions from `GET /api/threads/<owner>/<repo>/<N>` or `GET /api/chats/<id>` alongside
  SSE history replay. Settings
  uses the same grouped rows as a factory's Settings: Sessions (the default permissions, saved to
  `factories.yml` at once; the opt-in Browser notifications switch stored in browser `localStorage`
  under `hq-notifications`, which notifies when a session enters `waiting` in a hidden tab and
  focuses and opens that session on click; and the backend, which while T3 Code is configured says that its
  conversations are off and how to choose direct chats, with no endpoint or sign-in row until #397),
  Factories (each one, where it came from, and a link to its Settings, plus skipped `org.yml`
  factories), HQ (the host's HQ checkout and where it came from, its name and repo, each listed
  factory with its local checkout, its `org.yml` policy, owners and docs, and the vault names its factories get, read
  fresh on each load and read-only, with a warning instead of an error when the HQ is broken, or a
  note on how to point at one), HQs on this host (every HQ and its factories, each with a status in
  words and the reason, read-only), Server (the bind URL, `--allow-host` entries and the factories file),
  and the conductor and session flags hq web started with.
- A factory folder holds six views:
  - Overview is the factory's front page: its `PRODUCT.md` purpose, three lines until opened with its
    inline Markdown read as text, what in it needs you (live from `/api/state` and shared `Mine`
    `/api/inbox`), its live sessions (omitting waiting live chats), then one line each for
    Queue, Health and Setup, each leading into its view.
  - Queue is the factory's ranked `hq feed` grouped by board column, the board read right to left
    so what needs a person comes first, with a Backlog toggle. Linked pull requests stay folded into
    their issue, and each issue row shows its unified stage, its checkout's run, every linked
    session, its pull request and worktree links when present, and one primary action for its state:
    Answer or Open session, Decide or Review on GitHub, Start run on a Ready or In Progress issue
    with no open run, else Spec in session. Its More menu lists every linked session, worktree
    actions, pull requests and GitHub links, and a field starts any issue.
  - Setup reads as the factory's pipeline on one page: lanes, each step's seat with its fallbacks,
    the build seat's challenger pool, per-repo seats, the vendor rule, tools and secret names, then roles and harnesses. It reads
    `roster.yml`, `agents/`, `harnesses/` or `.jflow/config.json`, and the lanes.
  - Quality opens on `PRODUCT.md`'s measures for the last 30 days against the 30 before and all
    time, then the check-seat gate, the builder challenger trials from `scores/trials.jsonl` with
    the active one's runs against its horizon and each closed one's numbers and verdict, seats,
    repos, the Retrieval table of `hq scores`, and a filterable runs table, from `.hq/scores.db`
    and `benchmarks/`. Retrieval splits finished runs by
    whether `jflow.py recall` returned knowledge, with each state's corrections per change, first
    check clean share and median fix rounds. The index's state, its reason and `hq scores index` show
    at the top and again under Trials. The top also lists each visible repo's run count, latest
    record and problems.
  - Improvement is one page with no tabs in action order: Proposals, Dreaming, Lessons, and Decisions.
    Proposals reads `scores/improvements.jsonl` read-only with live GitHub state (cached 60 seconds
    with Refresh), offering Mark ready when draft, Merge, and Reject with a required reason on open
    pull requests and Close with a required reason on open issues; rejections and closures log to
    `scores/decisions.jsonl`. Dreaming lists open and recent `dream/*` pull requests from the
    factory brain's GitHub repo with the same pull request actions, degrading cleanly when no brain
    repo is configured or GitHub is unreachable. Lessons reads `wiki/lessons/` from the factory's
    own brain, showing each lesson's title, summary, date and skill promotion status, and opening to
    its rendered text. Decisions lists `scores/decisions.jsonl` grouped by day: the time, the linked
    issue or pull request, Approved, Rejected, Closed or the option answered, and the full reason.
  - Settings edits `hq.yml` as a form in plain-language groups: the name, repos with their local checkouts,
    the escalation label and column, Jev and hosted agents, the brain folder with the brain in use,
    or why none was found. HQ edits `hq.yml` `hq` and shows, read-only, the HQ that applies on this host with its
    `org.yml` policy, owners, docs and vault names, each HQ rule the factory breaks, or a warning
    when it declares an HQ this host has no checkout of. Owners edits `hq.yml` `owners` (the GitHub
    logins allowed to approve, reject or remove the gate label). People follows: each `people` login
    with its brain person handle, editable in place, and the factory brain's
    `wiki/people/<handle>.md` that holds that person's preferences, or a note that none does. Dream edits `hq.yml` `dream` (`writer` and
    `pruner` `harness`, `model` and `effort`). Scheduled wake edits `hq.yml` `wake` (`enabled`
    and its five positive-integer limits) beside a compact live `hq wake` status block read through
    `cli/wake.py` helpers and cached for 60 seconds with Refresh, showing heartbeat state, last wake
    time, consecutive failures, active leases and pending follow-ups. Each row shows its key and
    what it does. Workflows follows: each `.github/workflows` file with its live GitHub enabled or
    disabled state, an enable/disable toggle through GitHub's workflow API, and Run now when it
    declares `workflow_dispatch`, falling back to read-only with a redacted warning when the factory
    has no GitHub origin, GitHub is unreachable, or the token lacks permission.
- The views read the factory's files, git, GitHub and `.hq/scores.db` through the same functions as
  the CLI, and write nothing: a missing index or benchmark shows the command that makes it. GitHub
  reads are cached for 60 seconds: expired reads wait for fresh data while sharing one fetch across
  concurrent callers and endpoints, and explicit Refresh bypasses the cache. Queue, Inbox and Home
  show when their list was read, and returning to the tab or focusing the window reloads Queue,
  Inbox, Home and Overview in place without blanking or background polling. Every view is redacted,
  and the server answers only the local Host and Origin.
- Settings and Setup also edit the factory's config with shadcn form controls: Settings the
  `hq.yml` switches, `repos`, `hq`, `owners`, `people`, `dream` and `wake`, and Setup the `lanes` and `default_lane` and the
  `roster.yml` seats, fallbacks, the build seat's challenger `pool`, per-repo seats with their reason, `different_vendors`,
  `other_vendor`, tools and secret names, picked from `agents/` and `harnesses/`. A Setup row opens its editor in
  place, and each file's save bar stays in view while it has changes. A save applies the
  edited keys to the files at `HEAD` in a temporary linked git worktree. There it syncs the
  factory's own `.jflow/config.json` when `roster.yml` changed and the factory connects itself,
  starts a trial in `scores/trials.jsonl` when the pool has an untried candidate and none is
  active, and runs full `hq check all`, the benchmark seat gate included. A failing check returns its redacted
  errors and writes nothing. A passing save is a local commit of only those files on the
  checked-out branch, never pushed, refused while they hold uncommitted edits or anything is
  staged; or a new branch pushed from the worktree with a pull request opened by `gh`, which leaves
  the checkout alone. Git is the only store: comments and hand formatting in an edited file are not
  kept, a factory without `roster.yml` has read-only seats, and `hq` runs read `roster.yml` directly
  through `JFLOW_CONFIG` without syncing sibling repos.
- Home's composer opens a live chat with a factory's conductor. A shadcn switcher picks the factory before
  the first message, which binds the chat to it. The server runs that factory's `spec` seat from
  `roster.yml`, or from `.jflow/config.json` without a roster, as an ACP session in the factory's
  root, with the same ACP servers conductor uses. It streams each turn as AG-UI events over SSE.
  The page renders the agent's replies as Markdown through `@a2ui/markdown-it`: markdown-it with
  raw HTML off and unsafe link schemes refused, then DOMPurify, and every link opens in a new tab
  with `rel="noopener noreferrer"`. The human's messages and conductor's run text stay plain text,
  so their literal syntax and line breaks show as written. Cancel sends ACP `session/cancel`, settles any open permission request as cancelled, and stops
  the ACP server's process group; the next message starts a new one.
- A session reads as one column. The human's turns are tinted blocks, and the agent's replies run
  the full width with no avatar. Each turn's tool calls fold into one line that counts them and
  names any that failed. A turn with a failure opens by itself, and a cancelled call is not counted
  as a failure. The header holds the title, a status dot, Open in T3 Code, Cancel, and Close
  between turns. The composer bar holds the session's permissions, the backend and the seat.
- Close, in an idle session's header or on its Active sessions row, closes the session. A direct
  ACP session's server process stops at once; a T3 session's thread is settled in T3 Code with
  `t3_thread_organize` `action: "settle"`, and when T3 Code refuses or cannot be reached the
  session stays open and the error shows. A session answering a turn gets 409 and the turn goes on.
  A closed session leaves Active sessions and the factory Overview's Sessions and stays in Activity
  as Closed, with its history. A new message opens it again, on a new ACP server or the same
  thread.
- A new chat's permission mode is `ask`, `auto-read` or `auto`, shown as Ask each time, Auto-allow
  reads and Auto-allow all; the composer can pick another for one chat. The default is `auto` unless
  `chat_permissions` in `factories.yml` names another, and `--chat-permissions` overrides both when
  the server starts. Settings changes the default: the server writes `chat_permissions` to
  `factories.yml`, creating it when missing and keeping its other keys, through a temporary file and
  a rename, then uses the new default for every later chat, Spec in session included, with no restart.
  A file that is not a YAML mapping is left as it is and the change is refused.
- A chat's actions are A2UI cards too. An ACP permission request waits on a card with one button per
  option. A turn that names a factory's issue as `owner/repo#N` or an issue URL, or `#N` when the
  factory connects one repo, ends with a Start run card. Its button continues conductor in the same
  chat: the next turn is `conductor https://github.com/<owner>/<repo>/issues/<N>`, on the chat's
  own ACP session or T3 Code thread, so the run stays where the spec was written; no separate run
  thread starts. The server settles the card as Started, with no button, so a reload shows it
  settled and a second start for it gets 409; a click while the chat is answering gets 409 and the
  card stays waiting. The Queue and sidebar Start run buttons still start their own run thread. Under an HQ that requires
  different vendors a run can only start there: see "A chat's Start run" under [The HQ](#the-hq).
  The card comes only once GitHub says the issue is open, is not a pull request and carries
  `ready-for-agent`. An issue that is not ready, or that `gh` cannot be asked about, gets no card
  and is asked about again after each later turn, until it gets its one card. The No spec yet
  card has a Spec in session button, which opens a chat that sends `jflow spec` for the issue; that
  chat's Start run card waits for `ready-for-agent` the same way.
- Direct ACP chats live in the server's memory only: no database and no transcript on disk. A reload
  replays every open direct ACP chat while the server runs, and stopping the server stops every
  chat's ACP server. T3-backed sessions, off until #397, keep no database or transcript files in `hq` either; they
  persist in T3 Code and survive `hq web` restarts. Specs, runs and decisions a session leads to
  land in git and GitHub as before.
- **T3 Code conversations are off in hq web until #397.** T3 Code's thread list
  does not say which worktree a thread works in, so hq web cannot tell in every case whose conversation it would show or use.
  The constant `CONVERSATIONS` in `cli/hq_web/t3.py` holds them back. No setting, flag or environment variable turns them on,
  and there is no exception for a run's own owner. The code behind it has no run-owner checks, so it must stay off until #397
  adds reliable ownership.
  - **While T3 Code is configured,** hq web makes no request to it: no list, link lookup, transcript, launch, message, settle
    or stop. A new chat, Open in T3 Code, Sign in, Sign out and the sign-in callback answer 400, and an old T3 Code chat link
    404, each with the same sentence. A direct chat never starts in place of a T3 Code one. Home shows the sentence above a
    disabled composer, and no page offers Open in T3 Code or Spec in session. Only the No spec yet card keeps its button, which
    gets the refusal. A bad T3 Code setting still stops the start.
  - **What goes on working:** T3 Code itself with every conversation in it, conductor inside T3 Code threads, runs, Queue,
    Inbox, Activity, factory settings, Brain, `hq t3 login` and `hq t3 logout`, and `hq worktrees prune`, which still asks T3
    Code which worktrees are open.
  - **To use direct chats instead,** remove `t3.url` from `factories.yml`, or `$HQ_T3_URL` or `--t3-url`, whichever is set, and
    restart hq web, which reads the setting once, at start. hq web never changes the configured provider by itself. Without
    `t3.url` and `$HQ_T3_URL`, `hq worktrees prune` no longer asks T3 Code which worktrees are open. `--t3-url` belongs to hq
    web alone, so prune never reads it.
- The rest of this section describes the T3 Code backend as it works with the constant on, which today only the tests do.
  Without T3 Code settings, chats are direct ACP as above. `--t3-url`, `$HQ_T3_URL` or a `t3:` block in `factories.yml` sets T3 Code's
  HTTP MCP endpoint. The block's keys are `url`, `web_url`, `open_mode` (`web` or `desktop`),
  `thread_url_template` (default `/threads/{environmentId}/{threadId}`), `environment_id` and
  `token_env`. The bearer token comes from the environment variable `token_env` names,
  `$HQ_T3_TOKEN` by default, when it is set; otherwise from an OAuth sign-in. An inline token, or
  credentials in the URL, stops the server before it serves, and no response, stream or error
  repeats any token.
- `hq t3 login` and `hq t3 logout`, and Sign in and Sign out under Settings, which are off until #397, run the MCP OAuth 2.1
  flow against the endpoint. hq reads the protected resource metadata (RFC 9728) and the
  authorization server metadata (RFC 8414), registers itself as a public client (RFC 7591), and runs
  an authorization code grant with PKCE S256, `state`, the `resource` indicator and the `iss` check.
  The browser comes back to a one-shot loopback listener for the CLI, or to the server's
  `/api/t3/callback`. Tokens are stored in `$XDG_CONFIG_HOME/hq/t3-auth.json`, by default
  `~/.config/hq/t3-auth.json`, with mode `0600` and one entry per `/mcp` URL: never in git,
  `factories.yml` or the browser. The server starts while signed out, and reads the file again
  when it changes, so a sign-in needs no restart. An expired token, or one T3 Code answers 401 to,
  is refreshed once with the stored refresh token; without one, or when the refresh fails, the turn
  ends with an error that names `hq t3 login` and Settings. Sign out revokes the tokens when the
  server offers revocation (RFC 7009), then forgets them.
- With T3 Code configured, each new chat launches synchronously as one T3 Code thread in the
  factory's T3 project, which the server registers when T3 Code has none. A T3 error during
  `POST /api/chats` returns HTTP 502 with redacted guidance and leaves no orphan chat. Launching a
  spec session for an issue also calls `link_issue`. Every T3-backed session uses a deterministic
  `#chat/<id>` link and `/api/chats/<id>/...` ID derived from its T3 `threadId`, with no local
  database or transcript files in `hq`. After a restart, opening an old `#chat/<id>` link replays
  the thread's history from `t3_thread_read` and sends the next turn on the same T3 thread. The
  thread runs the factory's `spec` seat, with `ask`, `auto-read` and `auto` mapped to T3's
  `approval-required`, `auto-accept-edits` and `full-access`. The server sends each message with
  `t3_thread_send`, streams the turn by polling `t3_thread_read` into the same AG-UI events, and
  sends `t3_thread_interrupt` on Cancel. MCP cannot approve a T3 permission prompt. The turn waits
  on the human while the thread's status is `waiting`, its `pendingRequestCount` is above 0, or an
  `approval_request` or `user_input_request` item is open; live T3 Code keeps the status `running`
  and names the tool only in the item's `text`. Each such pause shows one notice with what T3 Code
  asks and an Open in T3 Code link, and is never a tool call. The server keeps polling, so once the
  human answers in T3 Code the reply streams on in the same turn; Cancel interrupts the thread as
  before. A turn whose run has not started 30 seconds after `t3_thread_send`, or whose thread fails
  first, ends with an error that links to the thread instead of polling forever.
- `hq web` discovers non-subagent T3 Code threads across each factory's root project and connected
  repo projects via `t3_project_list` and `t3_thread_list`, with the first matching factory winning.
  Initial discovery loads all unsettled threads plus the newest settled page per matched project.
  Older settled factory threads open on demand by `#chat/<id>` link and stay `closed` after history
  replay until a new message or T3 turn reopens them; subagents and unrelated host projects return
  HTTP 404. For each discovered thread, `hq web` picks the first factory-repo entry from cached
  `list_thread_issues` so later Backlog spillovers do not hijack the thread, falling back to a
  linked pull request's `jflow/<N>` branch and then an issue reference in the thread title. Discovery
  starts cleanly while signed out or when T3 Code is unreachable and populates factory threads
  without a restart once OAuth sign-in succeeds.
- A T3 session stays in sync both ways. Between hq web's turns the server reads the session's thread
  every 2 seconds while a page watches it, and on connect unless just hydrated. Watched or not,
  `t3_thread_list` per matched project every 3 seconds walks all pages of that project to cover
  every tracked, unsettled and newly active factory thread while still omitting older settled
  threads past page 1 from `/api/state` until opened; read-free summaries of those settled threads
  stay indexed in memory with their linked issues so `/api/activity` lists, searches and opens
  every historical session on demand. Idle discovered threads stay read-free, with zero
  `t3_thread_read` calls and at most one `list_thread_issues` call while unchanged. A thread whose
  entry shows a turn under way, a pending
  approval or a run the server has not seen gets read, so a running or paused thread reaches Active
  sessions and Inbox within 10 seconds with no tab open. A thread newly settled in T3 Code closes its
  session, and a later turn or message opens it again. A failed list call shows nothing and the next
  one tries again. A turn started in T3 Code itself becomes its own AG-UI run in the session, read
  every 0.4 seconds, watched or not, until it ends: its user message, tool calls, pause notice and
  reply stream in, and it gets Start run cards as hq web's own turns do. hq web's own message shows
  once, as sent; the same words typed later in T3 Code show again. While such a turn runs the session
  is `running`, or `waiting` while T3 Code or an ACP permission card waits on the human, with what it
  waits on in `question`; a waiting session sits first in Active sessions, appears in Inbox's Answer
  group, Home's Needs you and its factory Overview's Needs you, and counts in the Inbox badge and tab
  title. A message and Start run get 409, and Cancel interrupts the thread. An idle read that fails
  shows nothing; a failed T3 turn ends in `RUN_ERROR`. Stopping hq web interrupts only turns hq web
  started, so T3-started turns keep running and rediscover after restart. While an external
  `hq conduct` run is active for a T3-backed chat, `#chat/<id>` renders its live `build`, `check`,
  `fix` and `done` steps and tool calls inline inside the reading column by streaming the matched
  issue thread's SSE events. Matching checks `T3CODE_THREAD_ID` first and falls back to the chat's
  linked `owner/repo#N` issue, and the block settles with no active spinners when the run stops,
  finishes or drops its lock. While conversations are off there is no such turn, and a stop makes no T3 Code call.
- **Open in T3 Code**, off until #397, sits in the header of each T3 chat and of each `jflow/<N>` issue run. On a
  run it launches one thread on the run's worktree, or on the repo root before a worktree exists,
  with the issue and run as a draft and no turn. On later clicks and after an `hq web` restart, it
  reuses the newest non-subagent thread titled `jflow/<N> <owner/repo>#<N>`, open or settled, in the
  repo checkout's T3 project via `t3_thread_list`, with no local mapping file. A link
  opens T3 Code's web page by default, built from `web_url` or the endpoint's origin, or
  `t3-thread://v2/` in the desktop app. Settings shows the
  backend, the endpoint host and the open mode, and a chat's composer bar names the backend with
  both in its tooltip, and Settings shows whether the
  server holds a token and where it comes from.

The overview page,
`docs/overview.html`, is a view rebuilt from `PRODUCT.md` and this file; it leaves the issues out
so it can be shared on its own.

### Keeping hq web in step with the CLI

`hq check web` compares hq web with the config keys and CLI contracts the engine validates. It reads
each schema's keys from the code that validates it, by source: `factories.yml` and its `t3` block,
the HQ's `org.yml`, `hq.yml` and its `lanes`, `roster.yml` and its seats, `agents/*.yml`, `harnesses/*.yml`, the
`scores_tables` titles and the `hq web` flags. Each key must appear in `cli/hq_web/` and in that
schema's `web/src/` page, such as `config-forms.tsx` for `hq.yml`. The check matches source text only,
with no TypeScript parsing. A key hq web does not show is listed in `cli/web_parity.yml` with a
category and a reason:

- `permanent` means hq web never needs it, such as `schema_version`, the locked `roster.yml` `rules`,
  the `t3` link-template keys and `factories.yml` `retired_scopes`.
- `deferred` means hq web should show it and does not yet, such as `hq.yml` `people` and the
  `Retrieval` scores table from #207.

An unlisted key, a blank reason, or a stale entry fails the check. A stale entry names a key that no
longer exists, or one that both sides now handle. `hq check all` runs it only where `cli/hq_web/` and
`web/src/` exist, so a factory made by `hq init` skips it.

`hq check web --base <Base>` adds drift for a finished run. It reads `<Base>..HEAD` and flags a new or
changed `deferred` entry, and a changed hunk in a schema's validator or an `hq web` view function in
`cli/hq_web/views.py` whose mapped `web/src/` page did not change. Drift exits with code 2 and prints
an `After merge, tell an agent:` block that files a Backlog issue labelled `todo`. The issue names what
changed and which pages need updating. `jflow done` in this repo runs it, as `AGENTS.md` says, and puts
that block in the pull request under **What you need to do**. A clean run exits 0, and a parity error
or a bad revision exits 1.

### Built for one host, ready for several

`hq web` manages one host today, and one host working well comes first. In the long run a person
switches between hosts in the page, so work for one host keeps to these rules, and adding hosts
stays an addition rather than a rebuild:

- Everything that belongs to a factory names it by its id: API paths, request bodies, chats, runs
  and views, as they do now. Nothing assumes one factory per server, and later a host id sits beside
  the factory id the same way.
- The page reads and writes only through its server's API, with relative paths, and keeps nothing
  in the browser beyond what is on screen. Pointing it at another host's server is then a base
  address, not a new data path.
- One host can hold several HQs, listed in its `factories.yml` as [The HQ](#the-hq) says. A
  registered HQ's ids come from its repo or first commit, never from a machine path.
- Each host keeps its own settings, sign-ins and live state: its `factories.yml`, its
  `t3-auth.json` entries keyed by endpoint URL, and direct ACP chats in its server's memory while
  T3-backed sessions live in the host's T3 Code server. Several hosts sit side by side with nothing
  to merge, and no host holds a database the others depend on.
- Who acts is a GitHub login or a T3 Code sign-in, never a user store of hq's own, so access
  control across hosts can build on those.

## Risks

- **Machinery creep.** The scripts, scorers and hq adapters are the same kind of code that grew
  `workflow` to 836 KB. The budgets above are the guard. Build Phase 1 with jflow itself, so it pays
  its own session cost.
- **Small samples.** Every number here comes from one to eight runs. The exam ran each arm once.
- **Untested checkers.** Astra and Fable have not driven a real app as checker. Item 0.6 and the
  first hq runs test that, so name the fallback in config before they start.
- **Noisy judge scorers.** A judge that is not calibrated measures its own taste. Seats must not move
  on judge scores alone.
- **Data crossing instances.** An instance's runs stay in that instance. They can inform a decision
  on its own machine, but never enter another instance's scoreboard, replay seed or knowledge base,
  nor j-skills or the engine.
- **An operator with a host's full access.** A caller signed in to T3 Code's MCP endpoint can start
  full-access threads and merge pull requests. Branch protection and the owner-only gate are the
  guard until hosts get access control of their own.

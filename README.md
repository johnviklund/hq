# hq

A code-defined factory for teams and solo builders working with AI agents across multiple repositories. People decide what to make and what ships. Agents specify, create, check independently, and learn across runs.

One `hq` instance is one factory. What a factory produces comes from its configuration: software and apps, research briefs, knowledge bases, reports, editorial writing, design systems, or media production. Every factory runs the same core loop: define what a pass looks like, produce the work, have a fresh agent from another model vendor check the real output, and stop for a human before anything ships or spends money.

An hq host, a T3 Code server with the `hq` engine and the factories' repos cloned onto it, runs one or more factories. A person works with them in three ways: through a personal AI assistant acting as the operator (Grok Bot first), through T3 Code directly, or through `hq web`, the host's console. The operator manages the factories on every host through T3 Code's MCP endpoint and GitHub: it starts each factory's conductor in a T3 Code thread and follows it, while the agents in those threads run the `hq` CLI. The operator never approves merges, gates or anything public or paid. This is the target; it does not work end to end yet. See [DESIGN.md](DESIGN.md#the-operator-one-agent-across-hosts-and-factories).

## How the three repos fit together

Three small repositories work together, and each can be used on its own:

```text
You (terminal, editor, or chat)
  |
  v
hq  <-- factory config, Kanban sync, seats, scores, shared knowledge
  |
  v
conductor  <-- runs build, check, fix, done unattended in each CLI's sandbox
  |
  v
j-skills (jflow)  <-- one change: spec, build, independent check, done
```

| Repo | What it does | Use it alone? |
|---|---|---|
| [j-skills](https://github.com/johnviklund/j-skills) | Thirteen agent skills led by `jflow`, the four-step loop for one change: `spec`, `build`, `check`, and `done`. | Yes. Run `jflow` standalone on any single repo. |
| [conductor](https://github.com/johnviklund/conductor) | Drives a `jflow` run from `build` through `done` headless across Claude Code, Codex, Copilot CLI, and Antigravity inside each CLI's sandbox. Stops whenever a human must decide. | Yes. Run `conductor` on any repo that uses `jflow`. |
| **hq** | The factory engine CLI and instance template. Connects multiple repos, syncs one GitHub Kanban board, assigns models to roles, tracks scores and escaped defects, and searches shared knowledge. | Yes. Manage one or many connected repos from one instance. |

## Why a code-defined factory

- **One loop for any kind of output.** Software, documentation, research, copy, and media all follow the same steps: spec, make, independent check, and ship. Configuration sets the repos, rubrics, lanes, and models.
- **Independent checking by default.** The agent that makes the work never checks it. A fresh session on a different model vendor proves every item in the spec's Proof table on the real output, then looks for problems the spec never asked about.
- **Agents hold no state.** Specs, decisions, proofs, scores, and lessons live in git and GitHub. If a session stops or a model changes tomorrow, nothing is lost.
- **Human gates stay in code.** Anything public to end users or paid requires human approval. Ordinary pull requests wait for a human to review the spec, the proof receipt, and the attached evidence.
- **Engine separate from your data.** The `hq` CLI installs as a versioned Python tool with zero personal or project data. Your own instance repo holds your connected repos, model roster, lanes, rubrics, and data rules.

## How one item moves through the factory

1. **Queue work.** Open a GitHub issue in any connected repository and assign it to the human owner. Add the `ready-for-agent` label when it is ready to start. The board workflow moves it from `Backlog` to `Ready`.
2. **Write the spec together.** Start a live session and send `jflow spec #42`, or from your instance repo run `hq context <repo>#42` first. The agent asks clarifying questions, writes a one-page spec with a Proof table, and posts it to the issue after you confirm.
3. **Run build, check, and fix unattended.** Hand the issue to `conductor` with `hq conduct <repo>#42`, or `conductor #42` inside the repo. Conductor creates an isolated git worktree on branch `jflow/42`, opens a draft pull request, runs the maker, runs a fresh checker on another vendor, and loops fixes until every Proof row passes.
4. **Answer stops when needed.** If a check is blocked, hits its check cap, or reaches a live or paid gate, conductor stops with exit code 2 and the board marks the card `Escalated`. Reply once, then rerun with `--answer "<reply>"`.
5. **Review and ship.** At `done`, the branch pushes, the proof receipt attaches to the pull request, and the card moves to `Review`. Read the spec, the proof receipt, and any screenshots or outputs, then merge.

## Quickstart for humans

Requires Python 3.9 or later, `git`, and the GitHub CLI `gh` for GitHub mode.

### 1. Install the three tools

```bash
# Install the hq CLI
pipx install git+https://github.com/johnviklund/hq

# Install j-skills and conductor for your agent CLIs
npx skills add johnviklund/j-skills -g -a claude-code codex github-copilot -s '*' -y
npx skills add johnviklund/conductor -g -a claude-code codex github-copilot -s conductor -y
```

To install `hq` from a local clone instead of `pipx`, run `pip install -e .` inside the clone.

### 2. Create your factory instance

```bash
hq init my-factory
hq --root my-factory check all
```

`hq init` creates a clean declarative repository with no Python code:

- `hq.yml`: your factory name, gate label and column, data privacy flags, connected `repos` list, and `lanes`.
- `routing.yml` and `rubrics/`: who makes and checks each kind of work, and how non-code or UI work is judged.
- `AGENTS.md` and `DECISIONS.md`: operating instructions and decision log for your factory.
- `.github/workflows/board.yml`: deterministic Kanban sync for GitHub Projects.

All opt-in external features start disabled in a new `hq.yml`: `jev` and `hosted_agents` are `false`. Add your connected repositories under `repos` in `hq.yml` as `owner/name` entries. Map non-sibling local checkouts in the gitignored `.hq/repos.yml` file as `owner/repo: /path/to/checkout`.

### 3. Connect a shared GitHub Kanban board

1. Create a GitHub Project under your user or organization with seven `Status` options: `Backlog`, `Next`, `Ready`, `In Progress`, `Review`, `Escalated`, and `Done`. If `hq.yml` sets another `gate_column`, name that option instead of `Escalated`. Optionally add single-select fields `Stage` and `Agent`, which `hq board` fills from `stage:` and `agent:` labels.
2. Set the layout to Board grouped by `Status`, and save a `My Queue` view filtered by `assignee:@me`.
3. Copy [.github/workflows/board.yml](cli/hq_templates/github/workflows/board.yml) into each connected repository.
4. In each connected repository, create the labels `next`, `ready-for-agent`, `in-progress`, and `needs-human`. Set repository variable `HQ_BOARD` to `OWNER/NUMBER` and add secret `PROJECT_TOKEN`, a classic personal access token with `project` and `repo` scopes.

`hq board` maps labels and pull request state to columns deterministically, first match wins:

| Column | Triggered by |
|---|---|
| `Done` | Closed issue, merged pull request, or closed pull request |
| `Escalated` | Gate label, `needs-human` by default, or `status:blocked` |
| `Review` | `status:review` or a ready non-draft pull request |
| `In Progress` | `in-progress`, `status:doing`, or a draft pull request |
| `Ready` | `ready-for-agent` or `status:todo` |
| `Next` | `next` or `status:next` |
| `Backlog` | Any other open issue |

To order the `Next` column, put a line `Order: N` in the issue body, a whole number from 1 up to the number of `Next` cards, or up to 5 when there are fewer. `hq feed` lists `Next` cards by it, unordered cards last. The order lives in the issue, not in a project field.

Do not drag cards by hand. Update labels or pull request state so GitHub stays the single source of truth.

## For AI agents: clone, install, and use

If a human asks you to install, set up, or run `hq`, follow these exact steps.

### Install and verify

```bash
# Option A: install globally with pipx
pipx install git+https://github.com/johnviklund/hq

# Option B: clone and install editable with uv or pip
git clone https://github.com/johnviklund/hq.git
cd hq
pip install -e '.[test]'

# Verify the CLI
hq --version
hq --help
```

Install the companion skills so `jflow` and `conductor` are available:

```bash
npx skills add johnviklund/j-skills -g -a claude-code codex github-copilot -s '*' -y
npx skills add johnviklund/conductor -g -a claude-code codex github-copilot -s conductor -y
```

### Initialize a new factory instance

```bash
hq init /path/to/new-factory
hq --root /path/to/new-factory check all
```

### Work across connected repos from an instance

When working inside an `hq` instance repo, do not change directory into a target repo to start work:

1. Run `hq repos` to list connected `owner/name` repositories.
2. Run `hq context <repo>#<N>` to resolve the repo's checkout, issue URL, `jflow.py --repo` path, generated `jflow_config` path when `roster.yml` exists, and both repos' steering docs.
3. Run `jflow spec <issue-url>` passing `--repo <checkout>` and, when `jflow_config` is present, `--config <jflow_config>` to every `jflow.py` call.
4. Run `hq conduct <repo>#<N> < /dev/null` in the background to execute build, check, fix, and done in an isolated `jflow/<N>` worktree.
5. If conductor exits with code 2, report its stop message to the human. After they reply, rerun `hq conduct <repo>#<N> --answer "<reply>" < /dev/null`.

### Operating rules for agents

- Validate changes before opening a pull request: run `hq check all`.
- Never remove `needs-human` or bypass a human gate.
- Never write API keys, tokens, private paths, or secrets into config files, specs, receipts, or commits.
- Changes to `PRODUCT.md` or `DESIGN.md` require explicit human approval.

## Core CLI reference

```bash
hq init <dir>                                        # scaffold a new factory instance repo
hq check all                                         # validate config, seats, routing, rubrics, benchmarks
hq repos                                             # list connected repos from hq.yml
hq instance [--repo PATH] [--json]                   # find the instance that owns a repo
hq context <repo>#<N>                                # print checkout, issue URL, and steering docs, the HQ's included
hq org init <dir> [--factory O/R]                    # scaffold an HQ repo: org.yml with strict defaults
hq org check [<dir>]                                 # validate an HQ repo's org.yml, docs and vault names
hq conduct <repo>#<N> [--answer TEXT]                # run conductor in an isolated jflow/<N> worktree
hq vault names [--repo R]                            # list the vault entry names a run or the factory may select
hq vault set NAME [--repo R] < value                 # store or replace an entry's value from stdin
hq vault run NAME [NAME ...] -- TOOL [ARGS ...]      # start TOOL with only those entries in its environment
hq worktrees prune [--dry-run] [--repo R] [--skip-t3] # archive logs and prune clean merged jflow/<N> worktrees
hq seats sync [--check]                              # optional fallback: write connected repos' .jflow/config.json from roster.yml
hq board --project OWNER/N --repo O/R --number 42    # sync one issue or pull request to the Kanban board
hq feed [--all] [--repo R] [--json]                  # active issues, pull requests and jflow runs, by column
hq queue [--person LOGIN | --all] [--json]           # what waits on you: escalated, Review and ready PRs
hq route <type>                                      # look up maker, reviewer, rubrics, and evidence
hq scores                                            # summarize finished jflow runs by seat and repo
hq scores index && hq scores scorecard               # rebuild SQLite index and docs/scorecard.md
hq sweep [--dry-run]                                 # log escaped defects 7 days after done
hq brain search <query> [--layer L]                  # search the factory brain and repo memory
hq brain read <ref>                                  # print the section a search hit points at
hq brain recall < request.json                       # jflow's knowledge provider: JSON request in, entries out
hq learn search <query>                              # search lessons in the factory brain
```

Run `hq <command> --help` for full flags on any subcommand.

## Vaults

A tool in a run sometimes needs a credential, such as a deploy key. hq keeps the names in config and the values in
the Linux Secret Service through `secret-tool` (Arch: `libsecret`, Debian and Ubuntu: `libsecret-tools`).

1. **Name the entry** at the level that owns it. The HQ uses `org.yml` `vault: [STRIPE_KEY]`. A factory uses
   `hq.yml` `vault: [DEPLOY_KEY]`, and a connected repo uses `hq.yml` `repo_vaults: {acme/app: [APP_TOKEN]}`.
   Config never holds a value, and `hq check all` refuses one.
2. **Provision or rotate** a value from the factory checkout with `hq vault set DEPLOY_KEY`, or
   `hq vault set APP_TOKEN --repo acme/app` for a repo entry. Use the hidden prompt or pipe the value into stdin.
   Never put a credential in an argument. Piped input loses one final LF or CRLF and keeps internal line endings.
   Empty input and NUL bytes are rejected before the existing entry changes.
3. **Inspect names** with `hq vault names` or `hq vault names --repo acme/app`. These commands read no values.
4. **Use an entry** in a run with `hq vault run DEPLOY_KEY -- ./deploy.sh`. Only the selected tool receives
   `DEPLOY_KEY` in its environment. A run started by `hq conduct` or hq web can select names from its HQ, its
   factory and its target repo. Choose a trusted tool. HQ masks exact values on stdout and stderr, but a tool
   can still write a value to a file or print it in another encoding.

A run's sandbox must reach the D-Bus session bus for `secret-tool` to answer. Where it cannot, `hq vault run` says
the backend is unavailable and starts nothing.

## Harnesses and models

Any harness that can read an issue or spec and push a branch can fill a seat. Built-in harness definitions cover:

- **Interactive and headless CLIs:** Claude Code, Codex, GitHub Copilot CLI, and Antigravity.
- **Resident and webhook agents:** optional scheduled or chat-triggered agents for continuous research, triage, or notifications.

Roles live in `agents/`, harnesses in `harnesses/`, and the instance's model assignments in `roster.yml`. When `roster.yml` exists, `hq conduct`, `hq web` and `hq context` generate each connected repo's runtime `JFLOW_CONFIG` directly from `roster.yml` and `hq.yml` without syncing sibling repos, adding `hq brain recall` as jflow's knowledge provider when `hq.yml` sets `brain`. `hq check seats` keeps the instance's own `.jflow/config.json` in sync, and `hq seats sync` stays available as an optional fallback for standalone `jflow` runs. `hq.yml` `people` maps a GitHub login to the brain handle whose preferences a spec reads. An optional `prices.yml` holds dated USD prices per million tokens for each model; `hq scores`, `docs/scorecard.md` and hq web Quality use it at read time to show each run's active agent minutes and API-equivalent cost, `unknown` where a step lacks usage or a model lacks a price, and `hq check all` validates it.

## Running tests

```bash
pip install -e '.[test]'
pytest -q
```

Or with `uv`:

```bash
uv run -q --isolated --no-project --with markdown==3.7 --with pytest --with pyyaml python -m pytest -q
uv run -q --no-project --with ruff==0.17.6 ruff check --no-cache .
```

## Documentation

| Document | What it covers |
|---|---|
| [PRODUCT.md](PRODUCT.md) | Vision, desired state, outcomes, and principles |
| [DESIGN.md](DESIGN.md) | Architecture: engine and instance split, dual-mode jflow, lanes, harnesses, scoreboard, and knowledge |
| [DECISIONS.md](DECISIONS.md) | Architectural decisions and their reasons |
| [AGENTS.md](AGENTS.md) | How AI agents work inside this repository |
| [benchmarks/README.md](benchmarks/README.md) | Replay benchmark that gates changes to the check seat |
| [docs/scorecard.md](docs/scorecard.md) | Generated seat, repo, and run score summary |
| [Open issues](https://github.com/johnviklund/hq/issues) | Live roadmap; the `next` label marks items to take first |

## License

MIT. See [LICENSE](LICENSE).

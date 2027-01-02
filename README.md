# HQ

HQ gives you one place to manage work that AI coding agents do across GitHub repositories. You can see which issues are ready, which changes need a decision, and what an independent reviewer tested before you merge.

Suppose a customer reports that a CSV export includes rows they filtered out. From HQ you can open the issue in the right project, agree on a test, and start the work in a separate copy of the code. A second agent checks the downloaded file. You get a pull request with the results, including anything the reviewer couldn't verify.

## What you can do

- **Find work that needs you.** Open the local web dashboard with `hq web`, or run `hq queue` for decisions and reviews across projects.
- **Keep the rules with the code.** Choose which repositories belong together, which models build and review changes, and when work must stop for approval. The settings live in Git, so you can review changes to them.
- **See how the process performs.** The [scorecard](docs/scorecard.md) tracks checks, time, estimated cost when available, and bugs found after a run finished.

This repository contains both the Python tools and the configuration used to build HQ itself. A **factory** is a group of repositories that share those settings. You can create your own with the commands below.

## How the tools fit together

| If you want to… | Start with |
|---|---|
| Guide one change from a written plan through testing | [J Skills](https://github.com/johnviklund/j-skills) provides the `jflow` instructions for your coding agent. |
| Let agents work through those steps until a decision is needed | [Conductor](https://github.com/johnviklund/conductor) runs the steps and sends failed checks back to the builder. |
| Manage that work across repositories | **HQ** connects the projects, starts isolated runs, and collects the results. |

[Try HQ](#quickstart-for-humans) · [Follow an issue](#how-one-item-moves-through-the-factory) · [Browse commands](#core-cli-reference) · [See the longer-term plans](PRODUCT.md)

## Quickstart for humans

### 1. Install HQ

You'll need Python 3.9 or later, Git, and [pipx](https://pipx.pypa.io/). You can create and validate a local configuration before connecting a GitHub account or installing any agent tools.

```bash
pipx install git+https://github.com/johnviklund/hq
hq --version
```

For an editable install, run `pip install -e .` inside a clone of this repository.

### 2. Create your factory instance

```bash
hq init my-factory
hq --root my-factory check all
```

`hq init` creates a folder with configuration files and instructions:

- `hq.yml`: your factory name, gate label and column, data privacy flags, connected `repos` list, and `lanes`.
- `routing.yml` and `rubrics/`: who makes and checks each kind of work, and how non-code or UI work is judged.
- `AGENTS.md` and `DECISIONS.md`: operating instructions and decision log for your factory.
- `.github/workflows/board.yml`: keeps board cards in sync with GitHub issues and pull requests.

All opt-in external features start disabled in a new `hq.yml`: `jev` and `hosted_agents` are `false`. Add your connected repositories under `repos` in `hq.yml` as `owner/name` entries. Map non-sibling local checkouts in the gitignored `.hq/repos.yml` file as `owner/repo: /path/to/checkout`.

A successful check prints `all check passed`. To explore the local dashboard, run `hq --root my-factory web`. A new factory starts with an empty list of projects.

#### When a repo is in two factories, or has moved

A repository belongs to one factory. Until [#369](https://github.com/johnviklund/hq/issues/369) adds a full check, two cases need a repair by hand:

- **hq web has stopped and names a repo in two factories.** Open the `hq.yml` of one of them and remove the repo from `repos`. Do this in an editor, because Settings cannot save while hq web is stopped. hq web then comes back by itself. A save in Settings can also cause this stop, when it adds a repo that another factory has.
- **A run disappeared after its repo moved to another factory.** Move the repo back to see, answer or cancel the run. The run keeps going and stays with its original factory. Until the repo is back, the new factory cannot start that issue. `hq conduct` refuses the run from both factories too.

### 3. Connect a shared GitHub Kanban board

For GitHub work, install the [GitHub CLI](https://cli.github.com/) and sign in with `gh auth login`.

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

## How one item moves through the factory

For automated runs, install [J Skills and Conductor](#install-and-verify) and follow [Conductor’s setup instructions](https://github.com/johnviklund/conductor#setup) for your chosen coding tools.

1. Open an issue in a connected repository. Add `ready-for-agent` when the work is ready to start.
2. From your factory directory, run `hq context app#42`, replacing `app#42` with your repository and issue number. Give your agent the issue URL with `jflow spec`. Agree on the expected behavior and how to test it.
3. Run `hq conduct app#42`. HQ creates or reuses a separate Git worktree. Conductor runs the build and independent check, then returns any defects to the builder.
4. If the run stops for a decision, read the question and resume with `hq conduct app#42 --answer "your reply"`.
5. Review the pull request and its test evidence. Check that the evidence covers the latest commit before merging.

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

For automated runs, install the companion skills for the coding tools you use. Then follow [Conductor’s setup guide](https://github.com/johnviklund/conductor#setup) to install the adapters and check your environment.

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
hq web                                               # open the local dashboard
hq init <dir>                                        # scaffold a new factory instance repo
hq check all                                         # validate config, seats, routing, rubrics, benchmarks
hq repos                                             # list connected repos from hq.yml
hq instance [--repo PATH] [--json]                   # find the instance that owns a repo
hq context <repo>#<N>                                # print checkout, issue URL, and steering docs, the HQ's included
hq org init <dir> [--factory O/R]                    # scaffold an HQ repo: org.yml with strict defaults
hq org check [<dir>]                                 # validate an HQ repo's org.yml, docs and vault names
hq org list [--json]                                 # every HQ on this host and its factories, with status and reason
hq org register [<dir>] [--id ID --confirm-scope S]  # add an HQ to this host's factories.yml `hqs:`
hq org update <id> [--path DIR] --confirm-scope S    # accept a registered HQ's new folder or GitHub remote
hq org unregister <id>                               # remove a registered HQ and retire its vault scope
hq conduct <repo>#<N> [--answer TEXT]                # run conductor in an isolated jflow/<N> worktree
hq vault names [--repo R]                            # list the vault entry names a run or the factory may select
hq vault set NAME [--repo R] < value                 # store or replace an entry's value from stdin
hq vault confirm-local [DIR]                         # confirm, once and in a terminal, a checkout without a GitHub origin
hq vault run NAME [NAME ...] -- TOOL [ARGS ...]      # start TOOL with only those entries in its environment
hq worktrees prune [--dry-run] [--repo R] [--skip-t3] # archive logs and owner records, then prune clean merged jflow/<N> worktrees
hq seats sync [--check]                              # optional fallback: write connected repos' .jflow/config.json from roster.yml
hq board --project OWNER/N --repo O/R --number 42    # sync one issue or pull request to the Kanban board
hq feed [--all] [--repo R] [--json]                  # active issues, pull requests and jflow runs, by column
hq queue [--person LOGIN | --all] [--json]           # what waits on you: escalated, Review and ready PRs
hq route <type>                                      # look up maker, reviewer, rubrics, and evidence
hq scores                                            # summarize finished jflow runs by seat and repo
hq scores index && hq scores scorecard               # rebuild SQLite index and docs/scorecard.md
hq scores scorecard --check [--parity-only]          # offline: 1 the page differs, 2 it matches an index that is not current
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
   A factory or unregistered HQ whose checkout has no GitHub `origin` is confirmed first: look at it, then run
   `hq vault confirm-local <checkout>` once in a terminal. Moving, copying or replacing the folder ends that.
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
| [docs/private-ledgers.md](docs/private-ledgers.md) | Visibility verification, owner-only local ledgers, and pause, review, and resumption checklists |
| [Open issues](https://github.com/johnviklund/hq/issues) | Live roadmap; the `next` label marks items to take first |

## License

MIT. See [LICENSE](LICENSE).

# hq

A code-defined, deterministic software factory for solo projects and multiplayer teams across multiple repositories. Humans decide what to build and what ships; agents spec, build, check and open pull requests with proof receipts.

## How it fits together

Three small parts work together, each replaceable on its own:

| Part | What it does |
|---|---|
| **jflow** | The change loop: `spec`, `build`, `check`, `done`. Runs in local file mode for solo repos, or GitHub issue, branch and PR mode for shared repos. |
| **conductor** | Drives a `jflow` run from `build` through `done` headless across each step's configured CLI, stopping only when a human must decide. |
| **hq** | The factory engine CLI and your instance config: Kanban board sync, project definitions, gates, checks, scores and shared knowledge search. |

## Quickstart

### 1. Install the engine and create an instance

```bash
pipx install git+https://github.com/<owner>/hq    # or: pip install -e . inside a clone
hq init my-hq --kind personal                     # or: --kind work
hq --root my-hq check all
```

`hq` is the engine; your instance repo holds your projects, seats and data rules, marked by `hq.yml`. Use `--kind work` for a team setup so `hq` enforces work data isolation automatically.

### 2. Set up the shared Kanban board

1. Create a GitHub Project under your user or organization with six `Status` options: `Backlog`, `Ready`, `In Progress`, `Review`, `Escalated` and `Done`.
2. Switch the project layout to **Board** grouped by `Status`, and save a `My Queue` view filtered by `assignee:@me`. Each teammate uses this view as their personal queue.
3. Copy [.github/workflows/board.yml](.github/workflows/board.yml) into every repository you want on the board.
4. In each repository, create the labels `ready-for-agent`, `in-progress` and `needs-human`, set repo variable `HQ_BOARD` to `OWNER/NUMBER`, and add secret `PROJECT_TOKEN` using a classic token with `project` and `repo` scopes. If your `hq` engine repository is private, also set `HQ_READ_TOKEN`.

## Day-to-day workflow

GitHub **Assignee** always names the human who owns the item. Models and harnesses are configured as seats in `project.yml` and `.jflow/config.json`, not as assignees.

### 1. Queue work: `Backlog` to `Ready`

Open a GitHub issue in any connected repository and assign it to the human owner. New issues land in **Backlog**. When an item is ready to be picked up next, add the `ready-for-agent` label; `board.yml` moves it to **Ready**.

### 2. Spec it live

Open a chat session in the repository and start the spec against the issue number:

```text
jflow spec #42
```

For a solo repo using local file mode instead of GitHub issues, pass a slug such as `jflow spec my-feature`. Answer the grilling questions and confirm the Proof table. `jflow` checks every row on the base commit and posts the spec to the issue.

### 3. Build, check and fix with `conductor`: `Ready` to `In Progress` to `Review`

In the same repository, hand the run to `conductor`:

```text
conductor #42
```

Or run the script directly from a terminal:

```bash
python3 <conductor-skill>/scripts/conductor.py #42
```

> Note: `conductor` currently drives local `.jflow/<slug>/` runs (`conductor my-feature`); GitHub
> issue mode (`conductor #42`) is tracked in `conductor-github-mode`. Until it lands, run
> `jflow build #42`, `jflow check #42` and `jflow done #42` directly in each step's session.

What `conductor` does automatically:

1. Creates branch `jflow/42` and opens a draft PR linked to `#42`. `board.yml` moves the PR card to **In Progress**.
2. Runs `build` headless on the builder seat's CLI.
3. Runs `check` in a fresh session on a different vendor's model to prove every row on the real app and attack edge cases outside the spec.
4. Loops `fix` back into the builder session and re-checks until all rows pass with zero defects.
5. Stops with exit code 2 whenever a human decision is required, such as a human check before `done` or proposed doc edits. Approve with `yes` in chat or rerun `conductor.py #42 --answer yes`.
6. At `done`, pushes the branch, attaches the proof receipt and marks the PR ready for review. `board.yml` moves the card to **Review**.

### 4. Handle escalations: `Escalated`

If an issue or PR is blocked or requires a human gate decision before work can continue, add `needs-human` or `status:blocked`. `board.yml` moves it to **Escalated** so it stands out from normal PR reviews. Remove `needs-human` or comment `/approve` once resolved.

### 5. Review and ship: `Review` to `Done`

Open your `My Queue` view, check the **Review** column, read the spec, proof receipt and screenshots on the PR, and merge. Closing or merging moves the card to **Done**.

## Kanban column rules

`hq board` maps labels and PR state to columns deterministically, first match wins:

| Column | Triggered by |
|---|---|
| `Done` | Closed issue, merged PR or closed PR |
| `Escalated` | Gate label (`needs-human` by default) or `status:blocked` |
| `Review` | `status:review` or a ready non-draft PR |
| `In Progress` | `in-progress`, `status:doing` or a draft PR |
| `Ready` | `ready-for-agent` or `status:todo` |
| `Backlog` | Any other open issue |

Do not drag cards by hand; update labels or PR state so the board stays in sync with GitHub. Optional repo variables `HQ_GATE_LABEL`, `HQ_GATE_COLUMN` and `HQ_ENGINE_REPO` override the defaults.

## Harnesses and agents

Any harness that can read an issue and push a branch can fill a seat:

- **Interactive and headless coding CLIs:** Claude Code, Codex, Antigravity and multi-vendor Copilot CLI.
- **Resident and webhook agents:** optional agents such as Grok Bot for chat notifications on the go and Hermes Agent for continuous research feeding a shared knowledge repo.

## CLI reference

```bash
hq --help
hq init <dir> --kind personal|work           # scaffold a new instance repo
hq board --labels "ready-for-agent"          # preview which column a card maps to
hq board --project OWNER/N --repo O/R --number 42  # sync one issue or PR to the board
hq projects                                  # list configured projects
hq check all                                 # validate instance config and projects
hq brain search <query>                      # search shared research, lessons and code
```

Requires Python 3.9 or later. Run the test suite with:

```bash
pip install -e '.[test]' && pytest
```

## Documentation

| Doc | What it covers |
|---|---|
| [PRODUCT.md](PRODUCT.md) | Desired state, outcomes and principles |
| [DESIGN.md](DESIGN.md) | Architecture: engine/instance split, dual-mode jflow, harnesses, Kanban, scores and knowledge |
| [ROADMAP.md](ROADMAP.md) | Ordered next steps |
| [DECISIONS.md](DECISIONS.md) | Architectural decisions and their reasons |
| [AGENTS.md](AGENTS.md) | How coding agents work in this repo |

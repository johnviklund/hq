# hq — the software factory

**Purpose:** a code-defined, deterministic software factory for solo personal projects and
multiplayer work teams across multiple repositories. Agents build, check and ship changes across
products; humans decide what to build and what ships. `jflow` runs standalone in local file mode for
solo repos, or in GitHub issue, worktree and PR mode for shared repos, with a GitHub Project Kanban
as the shared queue. A personal venture pipeline is one private instance use case on top of the same
factory, using [WORKFLOW.md](WORKFLOW.md).

| Doc | What it holds |
|---|---|
| [PRODUCT.md](PRODUCT.md) | The north star: where hq is going |
| [DESIGN.md](DESIGN.md) | How it is built: engine and instance split, dual-mode jflow, foremen, harnesses, Kanban, scores |
| [ROADMAP.md](ROADMAP.md) | What to build next, and why; the [page](https://claude.ai/artifact/Sjp4KL1k4cnncwdeq7QvHS) shows it |
| [DECISIONS.md](DECISIONS.md) | Decisions and their reasons, newest first |
| [AGENTS.md](AGENTS.md) | How agents work in this repo |

## How the software factory works

1. **Queue:** issues and PRs across software repos (`hq`, `my-volvo-cars`, `hq-brain`, `j-skills`)
   sync to the [Software Factory](https://github.com/users/johnviklund/projects/4) Kanban.
   GitHub **Assignee** names the human owner so each person works from a saved `My Queue` view
   filtered by `assignee:@me`.
2. **Spec:** open a live session in the target repo and run `jflow spec #N` to grill and approve
   the spec and Proof table on issue `#N`.
3. **Build, check and fix:** run `conductor #N` in that repo. `conductor` loops on `jflow.py next`,
   runs each step headless on its configured seat, checks every Proof row on a fresh different-vendor
   model, fixes defects, and stops only at human wait points.
4. **Review:** when `done` finishes, the PR is marked ready with the proof receipt and moves to the
   **Review** column for a human to review and merge.

## Boards and columns

The `board` workflow runs `hq board` on issue and PR events and skips until the repo variable
`HQ_BOARD` names the project. Labels and PR state set the column, first match wins:

| Column | Triggered by |
|---|---|
| `Done` | Closed issue, merged PR or closed PR |
| `Escalated` | Gate label (`needs-human` by default) or `status:blocked` |
| `Review` | `status:review` or a ready non-draft PR |
| `In Progress` | `in-progress`, `status:doing` or a draft PR |
| `Ready` | `ready-for-agent` or `status:todo` |
| `Backlog` | Any other open issue |

- **Software Factory:** [projects/4](https://github.com/users/johnviklund/projects/4) holds software
  repos (`hq`, `my-volvo-cars`, `hq-brain`, `j-skills`).
- **Business ideas factory:** [projects/3](https://github.com/users/johnviklund/projects/3) holds
  the personal venture pipeline ([WORKFLOW.md](WORKFLOW.md)).
- **Setup per repo:** set repo variable `HQ_BOARD = OWNER/NUMBER` and secret `PROJECT_TOKEN` (a
  classic token with `project` and `repo` scopes). When `hq` is private and the repo does not contain
  `cli/hq.py`, also set `HQ_READ_TOKEN`. Optional `HQ_GATE_LABEL`, `HQ_GATE_COLUMN` and
  `HQ_ENGINE_REPO` override the defaults. Each human saves a `My Queue` view filtered by
  `assignee:@me` once in the project UI.

## Harnesses and agents

Humans own final gates and PR approvals. Harnesses plug into the same Issue, PR and Kanban contract:

- **Coding harnesses:** Claude Code, Codex and Antigravity at home; Copilot CLI across multiple
  model vendors at work.
- **Resident and webhook agents:** Grok Bot for chat on the go and decision cards, and Hermes Agent
  for 24/7 research feeding [hq-brain](https://github.com/johnviklund/hq-brain).
- **Config:** [projects/](projects/) holds each project's repos, owners, allowed models, data rules,
  lanes and seat overrides. [TEAM.md](TEAM.md) holds the venture-pipeline roster and `routing.yml`
  tables until `seat-rules` and `project-seats` replace them.

## Structure

- [cli/hq.py](cli/hq.py): the `hq` engine CLI (routing, board sync, gates, checks, scores, brain).
- [projects/](projects/): per-project configuration (`project.yml`).
- [labels.yml](labels.yml), [rubrics/](rubrics/), [skills/](skills/), [evals/](evals/README.md):
  shared labels, scoring rubrics, pinned j-skills overlays and evals.
- [learnings/](learnings/) and [hq-brain](https://github.com/johnviklund/hq-brain): shared lessons,
  research and cross-project search.
- [templates/business-repo](templates/business-repo) and [WORKFLOW.md](WORKFLOW.md): the personal
  venture pipeline use case (idea panel, validate, MVP, marketing, onboarding, grow) on Project #3.

## The hq CLI

Rules that code can enforce live in [cli/hq.py](cli/hq.py), not in instructions.

```bash
pipx install git+https://github.com/<owner>/hq    # or: pip install -e . inside a clone
hq --help
hq init <dir> --kind work|personal                # create a new instance repo
hq board --labels "ready-for-agent"               # preview a card's Kanban column
hq brain search stripe webhook                    # search research, learnings, decisions and code
hq route ui                                       # venture routing lookup
hq check all                                      # validate instance config, projects and routing
```

The package is the engine; data lives in an instance repo marked by `hq.yml`. Commands find the
instance from `--root`, `$HQ_ROOT`, or the current directory and its parents. This repo is both the
engine source and a personal instance (`hq.yml` sets `gate_label: needs-john` and
`gate_column: Escalated`; engine defaults are `needs-human` and `Escalated`). Tests:
`pip install -e '.[test]' && pytest`.

`hq route --suggest` needs `TYPESAFE_API_KEY` in the environment. `hq brain` needs a checkout of
[hq-brain](https://github.com/johnviklund/hq-brain) next to this repo, or `$HQ_BRAIN`.

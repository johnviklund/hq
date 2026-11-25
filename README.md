# hq — the software factory

**Purpose:** a code-defined, deterministic software factory for both solo personal projects and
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

## Team
Humans own final gates and PR approvals. Harnesses plug into the same Issue/PR/Kanban contract:
Claude Code, Codex and Antigravity at home; Copilot CLI across multiple model vendors at work; and
Grok Bot or Hermes Agent as resident or webhook agents in a personal instance. See [TEAM.md](TEAM.md).

## Structure
- One GitHub org. This repo (`hq`) holds the factory definition, the venture process and the shared skills. Each business gets its own repo, made from [templates/business-repo](templates/business-repo).
- Each agent has its own GitHub account.
- [projects/](projects/) records each project's repos, owners, allowed models, data rules, lanes and seat overrides.
- **Pipeline board:** [hq pipeline](https://github.com/users/johnviklund/projects/3) shows every issue and PR in hq and the business repos, with columns Backlog, Ready, In Progress, Review, Escalated and Done. Labels and PR state set the column, first match wins: closed is Done; the gate label or `status:blocked` is Escalated; `status:review` or a ready PR is Review; `in-progress`, `status:doing` or a draft PR is In Progress; `ready-for-agent` or `status:todo` is Ready; anything else is Backlog. The `board` workflow runs `hq board` and skips until the repo variable `HQ_BOARD` names the project. A repo without `hq.yml` whose gate is not `needs-human`, such as a business repo with `needs-john.yml`, also sets `HQ_GATE_LABEL` to that label. `HQ_ENGINE_REPO` names the engine repo when it is not `OWNER/hq`. When the engine repo is private, the `HQ_READ_TOKEN` secret must hold a token that can read it, because the default `GITHUB_TOKEN` can't. Don't drag cards: comment on the issue, use `hq status`, or `/approve`. Each human saves a `My Queue` view in the project filtered by `assignee:@me`, once by hand, because GitHub's API can't create views.
- Labels: [labels.yml](labels.yml). Process: [WORKFLOW.md](WORKFLOW.md). Scoring: [rubrics/](rubrics/). Agent skills: [skills/](skills/).
- Shared knowledge: [learnings/](learnings/) (mistakes, fixes, workarounds), [DECISIONS.md](DECISIONS.md) (team-wide choices), skills (procedures).
- Team changes: [evals/](evals/README.md) test new models and members before they do real work. Tasks live in the private `hq-evals-private` repo.

## How a new business flows
```mermaid
flowchart LR
  A[Idea issue] --> B[Panel: 3 agents, 2+ model families]
  B --> C{John picks}
  C -- no --> X[Close / park]
  C -- yes --> D[Business repo from template]
  D --> V[Validate: cheapest test]
  V -- missed --> X
  V -- met --> E[MVP]
  E --> F[Marketing]
  F --> G[Onboarding]
  G --> R[Grow: weekly metrics, kill criteria]
  E & F & G --> H[Automated checks + evidence check]
  H --> I[Review: verify evidence, reproduce 1 item, max 2 rounds]
  I --> J{Public or paid?}
  J -- yes --> K[needs-john: John approves]
  J -- no --> L[Merge / done]
  K --> L
```

## Conventions
- Title: `[stage] business: task`, e.g. `[mvp] invoicebot: landing page`
- Body: Goal / Done-when / Inputs / Budget / Owner / Reviewer
- Done-when item: `- [ ] <checkable outcome> — evidence: <type>`
- Handoff: `HANDOFF @next: did / artifacts / evidence / next`
- Review: `REVIEW round:N rubric:X maker:Y reviewer:Z verdict:PASS|FAIL`
- Every PR has a Learnings field: `none` or a link.
- `needs-john` gates anything public or paid. Only John removes it.

## The hq CLI
Rules that code can enforce live in [cli/hq.py](cli/hq.py), not in instructions. Rubric verdicts, REVIEW/SCORE/HANDOFF comments, PR and issue checks, labels and WIP limits, learnings and routing all go through it. CI runs the same commands.

```bash
pipx install git+https://github.com/<owner>/hq    # or: pip install -e . inside a clone
hq --help
hq route ui                          # who makes, who reviews, which rubric
hq brain search stripe webhook       # before starting a task: research, learnings, decisions, code
hq route --suggest --title "…" --body-file issue.md   # Jev suggests the task type
hq check pr --body-file pr.md        # before asking for review
hq review --rubric ui --round 1 ...  # verdict computed from the rubric
```

The package is the engine; the data lives in an instance repo marked by `hq.yml`. `hq init <dir> --kind work|personal` starts one. Commands that read data find the instance from `--root`, `$HQ_ROOT`, or the current directory and its parents, and fail when there is none. This repo is itself a personal instance: its `hq.yml` sets the gate label `needs-john` and column `Escalated`; the engine default is `needs-human` and `Escalated`. Tests: `pip install -e '.[test]' && pytest`.

`hq route --suggest` needs `TYPESAFE_API_KEY` in the environment (a repo secret in CI). `hq brain` needs a checkout of [hq-brain](https://github.com/johnviklund/hq-brain) next to this repo, or `$HQ_BRAIN`.

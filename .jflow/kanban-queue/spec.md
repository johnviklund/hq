# kanban-queue
Status: ready
Base: 4cbbd62
Serves: One queue for what needs you

## Problem
`ROADMAP.md` keeps `Next up` and sections in one file per repo, which causes merge conflicts with multiple humans and cannot span multiple repos. Today `hq board` still maps labels to the six old venture columns (`Todo`, `Doing`, `Review`, `Blocked`, `Needs John`, `Done`), and `.github/workflows/board.yml` hardcodes `needs-john`, `Needs John` and `johnviklund/3`.

## Goals
1. `hq board` maps issues and pull requests across repos into six deterministic Kanban columns: `Backlog`, `Ready`, `In Progress`, `Review`, `Escalated` and `Done`.
2. Label and PR state precedence puts `Done` first, then `Escalated` (`needs-human` or `status:blocked`), `Review` (`status:review` or ready PR), `In Progress` (`in-progress`, `status:doing` or draft PR), `Ready` (`ready-for-agent` or `status:todo`), and `Backlog` last.
3. The engine default `gate_column` becomes `Escalated`, while `gate_label` stays `needs-human`, and `hq init` writes both into `hq.yml` plus a generic `board.yml` workflow template.
4. `.github/workflows/board.yml` and `templates/business-repo/.github/workflows/board.yml` carry no personal names or personal board IDs, read `vars.HQ_BOARD` and skip cleanly when unset, pass optional `vars.HQ_GATE_LABEL` and `vars.HQ_GATE_COLUMN`, and trigger on `assigned` and `unassigned` issue events.
5. `DESIGN.md` states `Escalated` as the default gate column, and board documentation explains the one-time GitHub Project `assignee:@me` view filter.

## Non-goals
- Building a custom web UI. GitHub Projects is the UI.
- Renaming `needs-john` across the other 22 files in this repo, which belongs to `needs-human-label`.
- Adding a terminal queue listing command, which belongs to `hq-feed` and `per-person-queues`.
- Creating GitHub Project views through the API, which GitHub GraphQL does not support.

## Constraints
- Must not break: `Stage` and `Agent` field extraction from `stage:*` and `agent:*` labels; `--gate-label`, `--gate-column` and `hq.yml` overrides; error handling when sync flags are missing; Python 3.9 compatibility; existing test suite.
- Ask first: changing `DESIGN.md` beyond the single default `gate_column` update, or exceeding the ~80-line budget significantly.
- Gate: none

## Proof
| # | Claim | Surface | Check | Pass signal | Kind | Base |
|---|---|---|---|---|---|---|
| 1 | `hq board` and its workflow sync issues and PRs across repos into deterministic Kanban columns (`Backlog`, `Ready`, `In Progress`, `Review`, `Escalated`, `Done`) driven by labels such as `ready-for-agent` and `needs-human`, with assignee views per human. | `hq board` CLI | Run `python3 cli/hq.py board --labels` from `/tmp` for unlabeled issue, `ready-for-agent`, `in-progress`, draft PR, ready PR, `needs-human`, and closed issue | Status is `Backlog`, `Ready`, `In Progress`, `In Progress`, `Review`, `Escalated`, `Done` | new | red |
| 2 | Legacy `status:*` labels map to the six columns and precedence prevents wrong placement when multiple labels are present. | `hq board` CLI | Run `python3 cli/hq.py board --labels` from `/tmp` for `status:todo`, `status:doing`, `status:review`, `status:blocked`, `needs-human,status:doing`, `status:blocked,ready-for-agent`, `status:review,in-progress`, and `needs-human --closed` | Status is `Ready`, `In Progress`, `Review`, `Escalated`, `Escalated`, `Escalated`, `Review`, `Done` | new | red |
| 3 | Both `board.yml` workflows are generic, skip when `HQ_BOARD` is unset, and trigger on assignment events. | Workflow YAML | Inspect `.github/workflows/board.yml` and `templates/business-repo/.github/workflows/board.yml` | Neither file contains `needs-john`, `Needs John` or `johnviklund`; both include `assigned` and `unassigned` in `on.issues.types` and exit 0 when `BOARD` is empty | new | red |
| 4 | `hq init` creates instances with `gate_column: Escalated`, `gate_label: needs-human` and a generic `board.yml` template. | `hq init` CLI | Run `python3 cli/hq.py init <tmp>/inst --kind work` and read `hq.yml` and the workflow files | `hq.yml` has `gate_label: needs-human` and `gate_column: Escalated`, and a generic `board.yml` exists in the initialized directory | new | red |
| 5 | Steering and board docs state `Escalated` as the default gate column and explain per-human assignee views. | Docs | Check `DESIGN.md` and board docs (`README.md`, `board.yml`) | `DESIGN.md` names `Escalated` as the default gate column and docs include the `assignee:@me` view filter | new | red |
| 6 | `hq board` keeps `Stage` and `Agent` extraction and explicit `--gate-label` and `--gate-column` overrides. | `hq board` CLI | Run `python3 cli/hq.py board --labels stage:mvp,agent:codex,custom-gate --gate-label custom-gate --gate-column "Custom Gate"` from `/tmp` | Output is `{"Status": "Custom Gate", "Stage": "mvp", "Agent": "codex"}` | keep | green |
| 7 | `hq board` rejects missing sync arguments without touching GitHub. | `hq board` CLI | Run `python3 cli/hq.py board` from `/tmp` | Non-zero exit and stderr explains missing `--labels` or `--project`/`--repo`/`--number` | keep | green |

## Human checks
- In each personal or work GitHub Project, configure the six Status options (`Backlog`, `Ready`, `In Progress`, `Review`, `Escalated`, `Done`), set the `HQ_BOARD` repo variable, and save a `My Queue` view filtered by `assignee:@me`.

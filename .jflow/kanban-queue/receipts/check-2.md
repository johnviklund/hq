# check-2 @ 1a45161 · gpt-6.2-sol high

| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 1 |
| 2 | PROVED | `python3 .jflow/kanban-queue/drive.py 2` → Ready / In Progress / Review / Escalated / Escalated / Escalated / Review / Done |
| 3 | PROVED | `python3 .jflow/kanban-queue/drive.py 3` → Both workflows are generic, trigger on assignment changes, and exit 0 with BOARD empty |
| 4 | PROVED | `python3 .jflow/kanban-queue/drive.py 4` → gate_label: needs-human, gate_column: Escalated, generic board.yml |
| 5 | PROVED | `rg -n -e Escalated -e assignee:@me DESIGN.md README.md .github/workflows/board.yml` → DESIGN.md names Escalated as the default and both board docs show assignee:@me |
| 6 | PROVED | `(cd /tmp && python3 "$OLDPWD/cli/hq.py" board --labels stage:mvp,agent:codex,custom-gate --gate-label custom-gate --gate-column "Custom Gate")` → Status: Custom Gate, Stage: mvp, Agent: codex |
| 7 | PROVED | `(cd /tmp && python3 "$OLDPWD/cli/hq.py" board)` → exit 1: hq: give --labels to preview, or --project, --repo and --number to sync |

## Defects

- 1. [use] Generated `board.yml`, Fetch the hq CLI. A teammate opens an issue after setting `HQ_BOARD`, `PROJECT_TOKEN` and a private `HQ_ENGINE_REPO` as documented. Checkout falls back to the instance-scoped token and fails before syncing. Setup should name `HQ_READ_TOKEN` and require read access to the private engine. Evidence: traced, `rg -n 'HQ_ENGINE_REPO|HQ_READ_TOKEN|PROJECT_TOKEN' cli/hq_templates/common/github/workflows/board.yml` → checkout uses `secrets.HQ_READ_TOKEN || github.token`.

## Maybes

- none

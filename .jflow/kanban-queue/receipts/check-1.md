# check-1 @ 2a6f18e · gpt-6.2-sol high

| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 2, 3, 4 |
| 2 | PROVED | `python3 .jflow/kanban-queue/drive.py 2` → Ready / In Progress / Review / Escalated / Escalated / Escalated / Review / Done |
| 3 | BROKEN | defect 1 |
| 4 | PROVED | `python3 .jflow/kanban-queue/drive.py 4` → gate_label: needs-human, gate_column: Escalated, generic board.yml |
| 5 | PROVED | `rg -n -e Escalated -e assignee:@me DESIGN.md README.md .github/workflows/board.yml` → DESIGN.md names Escalated as the default and both board docs show assignee:@me |
| 6 | PROVED | `(cd /tmp && python3 "$OLDPWD/cli/hq.py" board --labels stage:mvp,agent:codex,custom-gate --gate-label custom-gate --gate-column "Custom Gate")` → Status: Custom Gate, Stage: mvp, Agent: codex |
| 7 | PROVED | `(cd /tmp && python3 "$OLDPWD/cli/hq.py" board)` → exit 1: hq: give --labels to preview, or --project, --repo and --number to sync |

## Defects
- 1. [use] `board.yml`, Fetch the hq CLI. On an issue opened in a template repo with no `HQ_BOARD` and no accessible sibling `hq` repo, checkout fails before the empty-board guard. The workflow should skip without fetching the CLI. Evidence: traced, `rg -n 'Fetch the hq CLI|HQ_BOARD isn' templates/business-repo/.github/workflows/board.yml` → fetch at line 29, guard at line 45.
- 2. [use] `board.yml`, Sync to the board. In a business repo with `HQ_BOARD` set and the existing `needs-john` workflow, an open issue labeled `needs-john` lands in Backlog if the operator follows the board setup as written. The issue needs Escalated. The setup omits the required gate override for those repos. Evidence: ran `python3 .jflow/kanban-queue/drive.py business-gate` → Backlog.
- 3. [edge] `cli/hq.py`, `board_fields`. The documented draft preview flag `--draft` alone gives Backlog. It gave Doing at the base and should now give In Progress. Evidence: ran `python3 .jflow/kanban-queue/drive.py draft` → Backlog.
- 4. [use] Generated `board.yml`, Fetch the hq CLI. A work instance with `HQ_BOARD` and the token set cannot sync if its owner hosts the engine under a different repo name or owner. The workflow always fetches the sibling `hq` repo. It should let the instance use its engine. Evidence: traced, `rg -n 'repository:' cli/hq_templates/common/github/workflows/board.yml` → 33: repository: ${{ github.repository_owner }}/hq

## Maybes
- none

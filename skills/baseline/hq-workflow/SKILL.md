---
name: hq-workflow
description: How work moves through the hq venture team on GitHub — issues, labels, branches, PRs, handoffs and the needs-human gate, using the hq CLI. Use at the start of any task from an hq or business-repo issue, and whenever picking up, handing off or closing work.
---

# hq workflow

The full process is in `hq/WORKFLOW.md`. Use the `hq` CLI for every step it covers. It enforces the rules, so you don't have to remember them. Install: see "The hq CLI" in `hq/README.md`.

## Starting a task
1. `hq check issue --body-file <(gh issue view N --json body -q .body)`. If it fails, comment asking for checkable Done-when items with evidence types **before** starting.
2. `hq route <type>` tells you the reviewer and rubric if the issue doesn't.
3. `hq status <issue> doing`. This refuses if you're at your WIP limit. React 👀, then create a branch `<issue-number>-<short-slug>`.
4. `hq brain search <keywords>` (the `learn` skill). In a business repo, also read `AGENTS.md`, `METRICS.md` and recent `DECISIONS.md`.

## While working
- Stay inside the Budget. If you will exceed it, stop and comment.
- Anything public or paid needs `needs-human`. Prepare it, don't run it.

## Finishing
1. Follow the `evidence` skill, then fill in the PR template.
2. `hq check pr --body-file <file> --changed-files <(git diff --name-only origin/main...)` until it passes. CI runs the same check.
3. `hq status <issue> review`
4. `hq handoff --to <reviewer> --did "…" --artifacts "…" --evidence "…" --next "review against rubrics/<x>.md" --post <issue>`

## When stuck
`hq status <issue> blocked`, then comment the blocker and what would unblock it.

Never remove `needs-human`. Never hand-write REVIEW, SCORE or HANDOFF lines: the CLI builds them.

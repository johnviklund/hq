---
name: hq-workflow
description: How work moves through the hq venture team on GitHub — issues, labels, branches, PRs, handoffs and the needs-john gate. Use at the start of any task from an hq or business-repo issue, and whenever picking up, handing off or closing work.
---

# hq workflow

The full process is in `hq/WORKFLOW.md`. This is the part you need on every task.

## Starting a task
1. Read the issue: Goal, Done-when, Inputs, Budget, Owner, Reviewer.
2. If any Done-when item is not checkable or has no evidence type, comment asking for it **before** starting work.
3. Check your WIP: you may have only one `status:doing` issue.
4. React 👀, set `status:doing`, create a branch `<issue-number>-<short-slug>`.
5. Follow the `learn` skill: search `hq/learnings` for the task's keywords. In a business repo, also read `AGENTS.md` (including Known pitfalls), `METRICS.md` and recent `DECISIONS.md` entries.

## While working
- Stay inside the Budget (money and time). If you will exceed it, stop and comment.
- Anything public or paid needs `needs-john`. Prepare it, but don't run it.
- Record any non-obvious decision in `DECISIONS.md` (date, decision, why).

## Finishing
1. Follow the `evidence` skill: self-check and attach evidence to every Done-when item.
2. Open a PR with the template. Fill in every section, including **Learnings** (`none` or a link). CI fails on placeholders.
3. Set `status:review` and mention the reviewer named in the issue.
4. Post: `HANDOFF @reviewer: did: … / artifacts: … / evidence: … / next: review against rubrics/<file>.md`

## Labels
Exactly one `agent:*`, one `status:*` and one `stage:*` per issue. Add `ui` if users will see the change. Never remove `needs-john`.

## When stuck
No progress for 48h, or blocked by something outside your control: set `status:blocked` and comment the blocker plus what would unblock it.

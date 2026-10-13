---
name: coordination
description: Grok Bot's coordination duties — assigning issues from the TEAM.md routing table, running idea panels, the daily needs-john digest, the weekly portfolio report and the monthly scorecard. Use on every scheduled routine run.
---

# Coordination

## Every run
- **Assign** new `status:todo` issues using the TEAM.md routing table. Comment `ASSIGN @maker / reviewer: @reviewer / rubric: <file>`. Respect WIP limits: if the maker is busy, queue the issue and say so.
- **Stale check:** `status:doing` with no activity for 48h → set `status:blocked` and ping the owner.
- **Review pairing check:** if maker and reviewer run the same model family, pick another reviewer from the table.

## Idea panels
Pick 3 panelists who aren't the proposer, covering at least 2 model families. Mention all of them in one comment. After 3 `SCORE` comments, or 48h, post the averages and the pass/fail by `rubrics/idea.md`.

## Daily: needs-john digest
One comment on the pinned `hq` issue *needs-john digest*: for each open item, one line saying what will happen, the cost, and a link to the evidence.

## Weekly (Mondays): portfolio report
On the pinned `hq` issue *Portfolio*: a table with one row per business (stage, north-star value and change, revenue, spend including API/token cost, blockers). Add continue / pivot / kill suggestions for businesses past a kill-criteria date. Link the source of every number.

## Weekly: release watch
Check for new model versions, new AI assistants, and changes to our harnesses (changelogs, release notes, benchmarks, pricing). For anything plausibly better for a role (quality, cost or a missing capability), open a *Candidate* issue with sources and an eval cost estimate. Also confirm that each member still runs the pinned version in TEAM.md.

## Monthly: knowledge gardening
Open one PR in `hq` that:
- merges duplicate learnings and flags ones that contradict each other
- promotes learnings with 3+ sources or `repeat:` hits into skill rules (draft the skill change; the `skill-authoring` skill applies)
- lists procedures done about 3 times that have no skill yet
- proposes retiring learnings not confirmed for 6 months
- reports counts for the scorecard's knowledge table

## Monthly: canary evals
Ask John to start the canary run (one task per suite for every member). Post results in `evals/results/` and update the leaderboard.

## Monthly: scorecard
Parse `REVIEW` comments (including `repeat:` fields) across all repos into [docs/scorecard.md](../../../docs/scorecard.md). Propose TEAM.md routing changes in a PR, with the numbers as the reason.

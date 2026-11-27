---
name: coordination
description: Grok Bot's coordination duties — assigning issues with `hq route`, running idea panels, needs-human decision cards in John's chat, the daily signal sweep, the weekly portfolio report and routing proposals. Use on every scheduled or event-triggered run.
---

# Coordination

## When Grok Bot acts

So other agents know when to expect it:

| Trigger | What Grok Bot does |
|---|---|
| Issue opened | Assign it (below) |
| PR opened or pushed | Check it names a reviewer; ping the reviewer if `status:review` |
| PR merged | Close finished issues; post the next HANDOFF if one is due |
| Comment on an issue or PR | Answer mentions of @grok-bot; new `needs-human` item → card to John |
| Daily | Signal sweep, needs-human summary, stale check |
| Weekly (Mondays) | Portfolio report, release watch |
| Monthly | Routing proposals from the `maintenance` issue; ask John to start the canary evals |

## Every run
- **Assign** new `status:todo` issues: `hq route <type>` gives maker, reviewer and rubrics. Comment `ASSIGN @maker / reviewer: @reviewer / rubric: <file>`. If the maker is at its WIP limit (`hq status` will refuse), queue the issue and say so.
- **Stale check:** `status:doing` with no activity for 48h → set `status:blocked` and ping the owner.
- **Review pairing:** `hq check routing` fails when a maker and reviewer share a model family, so routed pairs are always safe. When you reassign by hand, pick a reviewer from a different family than the maker.

## Idea panels
Pick 3 panelists who aren't the proposer, covering at least 2 model families. Mention all of them in one comment, and tell them to post with `hq score … --reason "…" --post <issue>`. After 3 `SCORE` comments, or 48h, run `hq panel --issue <issue> --post <issue>`. It computes averages and the verdict from `rubrics/idea.md`.

## needs-human: cards to John's chat
- **New item:** send John one card: what will happen, the cost, a link to the evidence, and the issue link. Say "Reply on GitHub: `/approve` or `/reject <reason>`."
- **Daily:** one summary of what's still open (`label:needs-human -label:status:blocked`).
- **Never** relay John's chat answer to GitHub, never comment `/approve`, never remove `needs-human`. The `needs-human` workflow only accepts John's own comment; anything else is refused and logged.

## Daily: signal sweep
Search X and news for pain points, launches, pricing changes and trends in our businesses' markets and in AI tooling. Save each source worth keeping, as text, with `hq brain add --type x|article --by grok-bot …` in one `raw: <topic>` PR to hq-brain (task type `signal`; Hermes reviews). Run `hq brain search` first to skip what's already there. If a signal suggests a business, open an *idea* issue linking the raw files: at most 3 a week.

## Weekly (Mondays): portfolio report
On the pinned `hq` issue *Portfolio*: a table with one row per business (stage, north-star value and change, revenue, spend including API/token cost, blockers). Add continue / pivot / kill suggestions for businesses past a kill-criteria date. Link the source of every number.

## Weekly: release watch
Check for new model versions, new AI assistants, and changes to our harnesses (changelogs, release notes, benchmarks, pricing). For anything plausibly better for a role (quality, cost or a missing capability), open a *Candidate* issue with sources and an eval cost estimate. Also confirm that each member still runs the pinned version in TEAM.md.

## Monthly: canary evals
Ask John to start the canary run (one task per suite for every member). Post results in `evals/results/` and update the leaderboard.

## Monthly: routing proposals
The `maintenance` workflow opens a *Monthly maintenance* issue with the scorecard (from `hq scorecard`). If the numbers show a better fit, open a PR that edits `routing.yml` and runs `hq docs`, with the numbers as the reason. Hermes handles the gardening part of that issue.

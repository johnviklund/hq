# Scorecard

Grok Bot updates this monthly by parsing `REVIEW` comments (format in WORKFLOW.md §6) across all repos, then proposes routing changes in TEAM.md. John approves the changes.

**First-round pass rate** is the share of round-1 reviews with `verdict:PASS`. Low pass rates plus many rounds mean an agent is a poor fit for that task type.

| Month | Agent (model) | Task type | Reviews | 1st-round pass % | Avg rounds | Repeat failures | Avg cost per task | Notes |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

**Repeat failures** count REVIEW comments with `repeat:`, where a learning already covered the problem. The goal is zero: if a number stays above zero, the learning needs promoting into a skill, or the agent isn't searching.

## Knowledge health
| Month | Learnings added | Promoted to skills | Retired | Duplicates merged | Skills added or changed | Repeat failures |
|---|---|---|---|---|---|---|
| | | | | | | |

## Routing changes
| Date | Change | Reason (data) |
|---|---|---|
| | | |

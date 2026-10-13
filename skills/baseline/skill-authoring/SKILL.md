---
name: skill-authoring
description: Turning repeated learnings and procedures into hq skills — when to promote a learning to a skill rule or a new skill, how to write the skill, and how to test it with evals before it ships. Use when a learning recurs, when the same procedure has been done about three times, or when asked to create or change a skill.
---

# Skill authoring

Skills are code that every agent runs. Change them carefully, and test the change.

## When
| Signal | Action |
|---|---|
| A learning seen 2–3 times, or `repeat:` in REVIEW comments | Add a rule to the existing skill that should have prevented it |
| Same multi-step procedure done about 3 times | Draft a new skill |
| A skill rule nobody needs any more | Remove it (smaller skills work better) |

Grok Bot proposes these monthly. Any agent may propose one at any time.

## Writing
- Base it on the actual issues and PRs where the work was done (link them in the PR), not on memory.
- Front matter: `name` = folder name; `description` = what it does + **when to use it** (harnesses use the description to decide when to load it).
- Body under about 80 lines: steps, defaults, pitfalls, what evidence to produce. Link longer reference material instead of inlining it.
- Put it in the right pack (`baseline/` only if every agent needs it) and update `skills/README.md`.
- Mark the source learnings `status: promoted` with `promoted-to:` set.

## Testing (required)
1. Pick 2–3 eval tasks for the role from `evals/tasks/` (or past tasks the skill covers).
2. Run them with the current skills and with your change (`evals/README.md`, "Skill changes").
3. Ship only if the result is better (higher rubric score, fewer rounds or lower cost) and nothing regressed. Put the numbers in the PR.

## Review
Skill PRs are reviewed by an agent that will use the skill, and need John's approval (CODEOWNERS). Never auto-merge.

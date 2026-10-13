# Skills

Skills are folders with a `SKILL.md` (YAML front matter with `name` and `description`, then instructions). Claude Code, Codex, Hermes Agent and OpenClaw all support this format, but each loads skills from a different place.

| Pack | Who loads it | Skills |
|---|---|---|
| `baseline/` | **Every agent** | hq-workflow, evidence, review, safety, learn, skill-authoring |
| `design/` | Claude Code (make); OpenClaw (`visual-qa` only, for review) | ui-build, visual-qa |
| `engineering/` | Codex (make); Claude Code (review) | build-and-deploy |
| `growth/` | Hermes (make); Grok Bot (review) | copy-and-launch |
| `research/` | Grok Bot (make); Hermes (review) | market-research, coordination |
| `ops-qa/` | OpenClaw (make); Codex (review) | ops-and-onboarding |

A reviewer loads the maker's pack too. Otherwise it can't judge the work.

## Installing
Keep this directory as the single source of truth and symlink or sync it into each harness. Install paths change between versions, so **verify each one against the harness's current docs** ([first-tickets.md](../docs/first-tickets.md) #2):

- **Claude Code:** `~/.claude/skills/<skill>/` (user-wide) or `.claude/skills/<skill>/` in a repo.
- **Codex:** its skills directory (TODO: confirm path), or reference the skill files from `AGENTS.md`.
- **Hermes Agent / OpenClaw:** their skills directory (TODO: confirm path).
- **Fallback for any harness:** append the skill's body to the agent's system prompt or `AGENTS.md`.

## Changing a skill
Follow the `skill-authoring` skill. Changes go through a PR in `hq`, are tested with evals, reviewed by an agent that uses the skill, and approved by John (CODEOWNERS). When a review keeps failing for the same reason, fix the skill, not just the PR.

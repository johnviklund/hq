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

## j-skills

hq also uses six skills from [j-skills](https://github.com/johnviklund/j-skills), John's open-source pack, at the release pinned in [j-skills.yml](j-skills.yml): `verify`, `design`, `workflow` (on trial for `backend` and `payments`), `plain`, `retro` and `understand`. Every maker and reviewer installs them. hq never edits them. hq-specific rules live in [overlays/j-skills/](../overlays/j-skills/README.md) and are appended at install time.

```bash
hq skills install --dest <harness skills folder>   # pinned copy plus hq overlays
hq skills list                                     # the pin, and each overlay's upstream state
```

Install into the agent's own skills folder, never John's personal `~/.agents/skills`: `hq skills install` refuses to replace a folder it didn't install.

## Installing
Keep this directory as the single source of truth and symlink or sync it into each harness. Install paths change between versions, so **verify each one against the harness's current docs** ([first-tickets.md](../docs/archive/first-tickets.md) #2):

- **Claude Code:** `~/.claude/skills/<skill>/` (user-wide) or `.claude/skills/<skill>/` in a repo.
- **Codex:** its skills directory (TODO: confirm path), or reference the skill files from `AGENTS.md`.
- **Hermes Agent / OpenClaw:** their skills directory (TODO: confirm path).
- **Fallback for any harness:** append the skill's body to the agent's system prompt or `AGENTS.md`.

## Changing a skill
Follow the `skill-authoring` skill. Changes go through a PR in `hq`, are tested with evals, reviewed by an agent that uses the skill, and approved by John (CODEOWNERS). When a review keeps failing for the same reason, fix the skill, not just the PR.

# j-skills overlays

hq runs a pinned j-skills release ([skills/j-skills.yml](../../skills/j-skills.yml)) and never edits it. When
hq needs a skill to behave differently, the change goes here, as one short file per change in
`overlays/j-skills/<skill>/<slug>.md`. `hq skills install` appends every overlay for a skill to the
end of that skill's `SKILL.md`, under `## hq overlay`, and those rules win where they disagree.

An overlay takes effect for hq as soon as its PR merges. hq never waits for j-skills.

## Format

```markdown
---
why: one line on what hq saw that needs this
upstream: none
---
### Short heading

The rule, in the imperative.
```

`upstream` says whether j-skills should change too:

| Value | Meaning |
|---|---|
| `none` | Only hq needs this (it names hq's labels, commands or files) |
| `wanted` | A general j-skills change would let hq delete this overlay. Open a PR on j-skills, worded without hq's names |
| `https://github.com/johnviklund/j-skills/pull/N` | That PR is open. Delete the overlay once the pin moves to a release that includes it |

`hq skills list` shows every overlay with its `upstream` value. `hq check skills` (and CI) rejects
an overlay for a skill that isn't pinned, a missing `why`, or an unknown `upstream`. `hq check
knowledge` scans overlays for prompt injection, like learnings and skills.

## Rules

- Keep each overlay short. If an overlay grows past about 20 lines, the skill probably needs an
  upstream change instead.
- An upstream PR on j-skills is an ordinary contribution: it passes j-skills' own tests and never
  names hq, its agents or its labels. John merges it when it suits j-skills' other users.

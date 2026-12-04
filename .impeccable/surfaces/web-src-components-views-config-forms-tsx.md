---
version: 1
slug: "web-src-components-views-config-forms-tsx"
primary_target: "web/src/components/views/config-forms.tsx"
related_targets: []
---

# hq web factory Settings

Scope: the factory Settings view (`#f/<factory>/settings`): `hq.yml`'s switches and repos, each repo's local
checkout, and the factory's workflow files. Mode: Operate. Build path: code-led. Audience: the person running the
factory, changing what it connects and what may leave the machine. Job: change one setting knowing what it does,
and save it through git. Constraints: shadcn only (radix-nova, neutral, Geist); a save runs `hq check all`, then
lands as a commit or a pull request; hq turns `jev`, `hosted_agents` and `env_paths` on only for `true`.

## Direction contract

THESIS: Settings is a normal settings page in plain-language groups: each setting says what it does, with its
`hq.yml` key beside its name. It refuses the grid of raw keys with true/false/unset dropdowns, and a repo list
kept apart from where each repo is checked out.

OWN-WORLD: The established shadcn neutral world, matching Setup: groups with a heading and one line of help,
each a bordered list of rows; a row has the name, the key in small mono, a help line and its control on the
right (inputs for text, switches for on/off, with "On", "Off" or "Off, not set" beside them). Changed rows get the
amber Unsaved badge; one save bar for the file sticks while changes wait. Workflows follow, to read.

STORY: The visitor finds the group, reads what a setting does, changes it, sees it marked Unsaved, and saves as
a commit or a pull request; a failed check says nothing was saved and why.

FIRST VIEWPORT: Header, the intro with `hq check all`, Factory and Repos in a max-w-3xl column; on a phone each
row's control drops below its help.

FORM: Grouped form, option 1 of 3 put to the user. seed: none (pinned) "Grouped form".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance

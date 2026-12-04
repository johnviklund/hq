---
version: 1
slug: "web-src-components-views-factory-tsx"
primary_target: "web/src/components/views/factory.tsx"
related_targets: []
---

# hq web factory Setup

Scope: the factory Setup view (`#f/<factory>/setup`): lanes, seats, per-repo seats, rules, roles, harnesses.
Mode: Operate. Build path: code-led. Audience: the person running the factory, checking or changing who runs
each step. Job: read the pipeline at a glance and change one seat without a wall of dropdowns. Constraints:
shadcn only (radix-nova, neutral, Geist); a save runs `hq check all`, then lands as a commit or a pull request.

## Direction contract

THESIS: Setup reads as the factory's pipeline: lanes, then each step's seat as a sentence with its fallback
chain. It refuses the tabbed wall of always-open dropdowns.

OWN-WORLD: The established shadcn neutral world. Bordered row lists with a 7rem label column; the seat reads
"role · Harness model effort", then "then …" fallbacks muted. Edit opens the row in place with the existing
dropdowns; an amber "Unsaved" badge marks changed rows; one save bar per file (hq.yml lanes, roster.yml seats) whose button row sticks to the bottom while its
section has changes; a failed save says so in that row.

STORY: The visitor reads lanes and seats, opens one row, changes it, sees the row's sentence update and the
Unsaved badge, then saves as a commit or a pull request; a failed check says nothing was saved and why.

FIRST VIEWPORT: Header, the intro with `hq check all`, Lanes, then the Seats rows in a max-w-4xl column; on a
phone the label stacks above the sentence and Edit sits below it.

FORM: Read first, expand to edit, option 1 of 3 put to the user. seed: none (pinned) "Read first, expand to edit".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance

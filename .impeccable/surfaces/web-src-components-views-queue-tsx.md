---
version: 1
slug: "web-src-components-views-queue-tsx"
primary_target: "web/src/components/views/queue.tsx"
related_targets: []
---

# hq web factory Queue

Scope: the factory Queue view (`#f/<factory>/queue`): the ranked `hq feed` of the factory's repos, with Backlog
on request, and the open `.jflow` runs in local checkouts. Mode: Operate. Build path: code-led. Audience: the
person running the factory, deciding what moves next. Job: see what each item is waiting on and act on it in one
click. Constraints: shadcn only (radix-nova, neutral, Geist); no server change; the feed sends no labels, so
the Queue offers Start run on the Ready and In Progress columns as the board reads them (the session's card
checks `ready-for-agent` alone), never on the gate, never while an hq web run is live, and as "Continue run"
only from the menu when the checkout already holds an open run (conductor reuses its worktree).

## Direction contract

THESIS: The Queue is the board read right to left, so what needs a person comes first: sections from the gate
column through Review, In Progress, Ready and Next to Backlog (the board runs Backlog to Done, left to right), each with a count and one line on what it means. It refuses the flat table with
a Column badge and the same four buttons on every row.

OWN-WORLD: The established shadcn neutral world, matching Activity: compact Item rows with an icon (the hq web
session's status when there is one), the title, a muted line of facts (ref, linked PRs, assignees), the session
line and the checkout run's headline. One action per row, chosen by state: Answer or Open session for a live
session, Decide on GitHub for the gate, Review for Review, Start run for Ready and In Progress with no open run, Spec
in session for Next and Backlog; everything else in a More menu. Colour only for state.

STORY: The visitor scans from what waits on them down to what is next, answers or decides first, starts runs on
ready work, and specs what is not ready yet.

FIRST VIEWPORT: Header, a toolbar (Feed / With Backlog, Refresh, count, and a field to start any issue), then the
gate column and Review in a max-w-4xl column; on a phone the field wraps below and every row keeps its action.

FORM: Grouped by column, option 1 of 3 put to the user. seed: none (pinned) "Grouped by column".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance

---
version: 1
slug: "web-src-components-views-activity-tsx"
primary_target: "web/src/components/views/activity.tsx"
related_targets: []
---

# hq web Activity

Scope: the Activity view (`#activity`). Mode: Operate. Build path: code-led.
Audience: the person running the factories, looking back or checking what moved. Job: find any session, live or
past, by when it moved. Constraints: shadcn only (radix-nova, neutral, Geist); sessions, not chats; times come
from the server's `started_at`/`updated_at`.

## Direction contract

THESIS: Activity is a timeline of every session, newest movement first, grouped by day. It refuses the undated
flat list with Run/Chat badges.

OWN-WORLD: The established shadcn neutral world. A toolbar of search, factory and status filters with a count;
day headings; compact Item rows with a status icon, the session's name, one line of what it is doing, and its
time right-aligned in tabular figures. Colour only for state.

STORY: The visitor scans the day, spots what is running or waiting, narrows by factory, status or words, and
opens a session in one click.

FIRST VIEWPORT: Header, then the toolbar, then Today's sessions in a max-w-3xl column (the same as Home); on a phone the filters
wrap above the list and times stay on each row.

FORM: Timeline feed, option 1 of 3 put to the user. seed: none (pinned) "Timeline feed" and "Yes, add times".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance

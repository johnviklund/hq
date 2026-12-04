---
version: 1
slug: "web-src-components-views-overview-tsx"
primary_target: "web/src/components/views/overview.tsx"
related_targets: []
---

# hq web factory Overview

Scope: one factory's Overview view (`#f/<factory>/overview`). Mode: Operate. Build path: code-led.
Audience: the person who runs the factory, arriving from the sidebar. Job: learn in one look what this factory is
for, what in it waits on them, what is live, and how its Queue, health and Setup stand, then go into the view that
needs them. Constraints: shadcn only (radix-nova, neutral, Geist); sessions, not chats; read-only; reuses the
overview, queue and setup endpoints and /api/state, with no server change.

## Direction contract

THESIS: Overview is the factory's front page: its purpose, what needs you, its live sessions, and one line each
for Queue, Health and Setup that leads into that view. It refuses the grid of same-size number cards.

OWN-WORLD: The established shadcn neutral world, in Home's max-w-3xl column and Home's row language: the factory
name and purpose as the header; Needs you and Sessions as Item lists with a section head and a ghost link to the
full view; a single bordered facts box, one row per Queue, Health and Setup (label, the facts inline, the link).
Colour only for state: amber waiting, green or red gate.

STORY: The visitor reads the purpose, answers or opens what waits on them, sees which sessions are live, scans
the Queue's counts, health and seats, and opens the view that needs attention.

FIRST VIEWPORT: Header, Needs you, Sessions and the facts box all above the fold at 1440x900 for a normal
factory; on a phone the facts rows stack label, facts, link.

FORM: Factory brief, option 1 of 3 put to the user. seed: none (pinned) "Factory brief".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance

PURPOSE (polish, 2026-12-04): the purpose paragraph shows three lines with a Show more / Show less link
button, its inline Markdown (code, bold, emphasis, web links) rendered as React nodes, never HTML; a
repo-relative link reads as its label. Focus on a clamped link opens it. Reviewed: ship.

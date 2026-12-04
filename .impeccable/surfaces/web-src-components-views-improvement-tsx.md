---
version: 1
slug: "web-src-components-views-improvement-tsx"
primary_target: "web/src/components/views/improvement.tsx"
related_targets: []
---

# hq web factory Improvement

Scope: the factory Improvement view (`#f/<factory>/improvement`, `views/improvement.tsx`): the brain's `wiki/lessons/` pages and
`scores/decisions.jsonl`. Mode: Operate (reading-heavy). Build path: code-led. Audience: the person running the
factory, looking back at what runs taught it and what they decided at conductor's stops. Job: scan the lessons
and open one to read it; read the decision log by day with each reason in full and jump to its issue.
Constraints: shadcn only (radix-nova, neutral, Geist); read-only; the server adds only lesson front matter
(summary, created, status, promoted-to); lesson text renders through the same safe Markdown as chat replies.

## Direction contract

THESIS: Improvement is one page with two sections, Lessons then Decisions. Each lesson shows its title, summary,
date and whether it is now in a skill, and opens to its rendered text. Decisions read as a log grouped by day:
time, the linked issue, Approved or Answered A, and the full reason. It refuses tabs that hide half the page, raw
Markdown in a pre block, ISO timestamps, and an 8-column table that cuts every reason off and shows two columns
on a phone.

OWN-WORLD: The established shadcn neutral world of the other factory views: a max-w-3xl column, section headings
with one help line, bordered divide-y row lists, muted meta text, a secondary badge for "In a skill".

STORY: The visitor scans lesson titles and summaries, opens one, reads it and sees which skill it went into, then
reads the latest decisions by day and opens an issue on GitHub.

FIRST VIEWPORT: Header, the intro line, Lessons with the first rows; Decisions follows below.

FORM: One page, two sections, option 1 of 3 put to the user. seed: none (pinned) "One page, two sections" in the
established "shadcn only (radix-nova, neutral, Geist)" world.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance

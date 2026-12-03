---
version: 1
slug: "web-src-components-views-quality-tsx"
primary_target: "web/src/components/views/quality.tsx"
related_targets: []
---

# hq web factory Quality

Scope: one factory's Quality view (`#f/<factory>/quality`). Mode: Operate. Build path: code-led.
Audience: the person who runs the factory and decides its seats. Job: see whether the factory is getting better by
PRODUCT.md's own measures, whether the check-seat gate holds, and which seat, repo or run explains a number.
Constraints: shadcn only (radix-nova, neutral, Geist); read-only, from `.hq/scores.db` and `benchmarks/`; the
trend windows come from the server (`health`: the 30 days up to the index's date against the 30 before).

## Direction contract

THESIS: Quality answers "is it working?" first, with PRODUCT.md's "How we know it works" numbers and which way
they move, then shows the evidence. It refuses the tabbed dump of CLI tables and the hero-metric tile row.

OWN-WORLD: The established shadcn neutral world. A health readout table (measure, last 30 days with its change,
the 30 days before, all time); the check-seat gate as one status line with its replays in a table; seats split
into Builder and Checker; repos with a total; a searchable, filterable runs table, newest first. Figures
right-aligned in tabular numbers, rounded for reading; colour only for pass/fail and better/worse.

STORY: The visitor reads the health table, sees whether the gate passes, compares seats, finds the repo pulling
the corrections up, and drills into the runs behind it.

FIRST VIEWPORT: Header, the index's date and run count, the health table and the gate's status line in the
factory's max-w-6xl column; on a phone the tables scroll sideways inside their frames and the page never does.

FORM: Health first, option 1 of 3 put to the user. seed: none (pinned) "Health first" and "Yes, add trends".

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict,
DESIGN.md, and every shipping raster carrying its provenance

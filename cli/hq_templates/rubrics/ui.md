---
criteria: {hierarchy: Visual hierarchy, layout: Layout and responsive, states: States, a11y: Accessibility, consistency: Consistency, copy: Copy in the UI, evidence: Evidence}
pass: {min_all: 3, min: {evidence: 5, a11y: 4}}
---
<!-- Front matter is read by the hq CLI: `hq review` computes the verdict from it. Keep it in sync with the table. -->
# UI rubric (1–5 per criterion)
Use for anything with the `ui` label, together with [code.md](code.md) if it includes code. The reviewer checks the preview deploy themselves, not just the maker's screenshots.

| Criterion | 1 | 3 | 5 |
|---|---|---|---|
| Visual hierarchy | No clear focus; everything competes | Main action findable | One obvious primary action; scannable in 5 seconds |
| Layout and responsive | Broken or horizontal scroll at 390px | Works at 390px and 1440px with rough spots | Clean at 390, 768 and 1440px; nothing clipped or overlapping |
| States | Only the happy path exists | Loading and error exist | Loading, empty, error and success all designed |
| Accessibility | Unlabeled inputs, low contrast | Labels and alt text present | WCAG AA contrast, full keyboard use, visible focus, labels |
| Consistency | Ad-hoc colors, fonts and spacing | Mostly follows the design system | Uses design tokens and components throughout |
| Copy in the UI | Placeholder or confusing text | Clear | Clear, specific, matches the product voice |
| Evidence | No screenshots | Some screenshots, not all viewports | Before and after at every required viewport; reviewer's own screenshots match |

**Pass:** every criterion ≥ 3, Evidence = 5, Accessibility ≥ 4. Otherwise list fixes (max 2 rounds).

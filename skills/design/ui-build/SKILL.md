---
name: ui-build
description: Building user-facing UI for hq businesses — landing pages, app screens, components — to the standard in rubrics/ui.md. Use when making any change with the ui label.
---

# UI build

Target: pass [rubrics/ui.md](../../../rubrics/ui.md) on round 1.

## Before coding
- Read the business's design system section in `AGENTS.md` (tokens, components, fonts). If there is none, define one in the first UI task: color tokens, type scale, spacing scale, one button and one input style.
- Write down the one primary action of the screen. Everything else is secondary.

## Building
- Mobile first: design at 390px, then 768px, then 1440px. No horizontal scroll at any width.
- Design every state: loading, empty, error, success. If the Done-when doesn't mention them, add them anyway.
- Accessibility: semantic HTML, labels on every input, alt text, visible focus, WCAG AA contrast, works with the keyboard only.
- Use tokens and existing components. New colors or spacing values need a reason in `DECISIONS.md`.
- Copy: no lorem ipsum. If final copy isn't ready, write clear draft copy and flag it for Hermes.

## Landing pages (validation stage)
Above the fold: headline naming the pain, one-line how, one CTA (waitlist or pre-sale). Below: 3 benefits, how it works, proof (or an honest "early access"), FAQ, CTA again. Analytics event on CTA click and on signup.

## Evidence
Add new routes to `screenshots.config.json` so CI captures them. Check the posted before/after table yourself before asking for review.

<!-- TODO: add the stack's component library, the design reference sites you like, and lessons from failed reviews. -->

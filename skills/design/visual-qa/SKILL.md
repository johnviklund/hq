---
name: visual-qa
description: Reviewing user-facing UI changes visually — reproducing screenshots on the preview deploy, checking responsive layouts, states and accessibility against rubrics/ui.md. Use when you are the reviewer on a PR or issue with the ui label.
---

# Visual QA

Load the `review` skill too. This adds the UI-specific checks.

1. Open the PR's preview deploy. Take your own screenshots at 390×844 and 1440×900 (and dark mode if supported) of every route in the before/after table.
2. Compare with the maker's "after" screenshots. If they differ, the maker's evidence is stale. That's a FAIL on Evidence.
3. Resize slowly from 320px to 1600px. Note anything that clips, overlaps or scrolls horizontally.
4. Trigger each state: submit an empty form, a wrong value, a slow network (devtools throttling), an empty list.
5. Keyboard only: tab through the page. Is focus visible and the order sensible? Can you complete the main action?
6. Check contrast of body text and buttons (any contrast checker).
7. Score with [rubrics/ui.md](../../../rubrics/ui.md). Attach your screenshots to the REVIEW comment.

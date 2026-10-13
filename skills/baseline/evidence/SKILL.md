---
name: evidence
description: How to prove a task is done — capturing screenshots, recordings, test runs, command output and metrics for each Done-when item, and the maker self-check before review. Use before opening or updating any PR, and whenever a Done-when item needs to be proven.
---

# Evidence

**Rule:** every Done-when item gets an artifact that a reviewer can check without trusting you. If you can't produce evidence, the item is not done.

## Evidence by type
| Type | How to produce it |
|---|---|
| `screenshot` | From the **preview deploy**, not localhost. Viewports 390×844 and 1440×900, plus dark mode if the app supports it. Before (base branch) and after (your branch), with the same route and state. |
| `recording` | For multi-step flows: a short recording or a numbered screenshot per step. |
| `test` | Name the test(s) that cover the item and link the green CI run. Add the test if it doesn't exist. |
| `url` | Preview or live URL plus the exact path and state to check. |
| `output` | The command, then the relevant lines of output in a code block. |
| `metric` | The number, its time window, and where it came from (dashboard link or query). |
| `doc` | Link to the file at the commit, or to the comment. |

## Screenshots
- In business repos with `screenshots.config.json`, CI posts a before/after table on the PR automatically. Add new routes to that file when you add pages.
- Otherwise, capture them yourself with `node scripts/screenshots.mjs` (from the business-repo template) or your harness's browser tool. Embed them in the PR body.
- `hq check pr` fails if UI files changed and the PR body has fewer than two images (unless `screenshots.yml` is set up).
- Show the relevant state (error message visible, menu open), not just the landing view.

## Self-check before review
1. Tests pass locally and in CI.
2. Open the preview yourself and walk the happy path plus one failure path.
3. Compare each Done-when item with its evidence. Does the screenshot actually show the outcome?
4. Tick the self-check boxes in the PR template only after doing them.
5. `hq check pr --body-file <file> --changed-files <(git diff --name-only origin/main...)` passes.

## Honesty
Never fake, stage or reuse old evidence. If something partly works, say exactly what works and what doesn't. A reviewer finding unreported problems costs more trust than a reported gap.

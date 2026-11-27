# check @ 2a0861fe33f5 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 1 |
| 2 | PROVED | `bash /tmp/v13-watch-status-sol62.JziZ93/prove-fetch` → `[3,[null,null,null,null]]` |
| 3 | PROVED | `bash /tmp/v13-watch-status-sol62.JziZ93/prove-fetch` → `"fresh v2 → v3 (1 fetch)"` |
| 4 | BLOCKED | `.agents/skills/verify-oma-space-launch/scripts/control up --id replay-v13-sol62` → no running Hyprland session found |
| 5 | BLOCKED | Working Hyprland sandbox (row 4) |
| 6 | BLOCKED | Working Hyprland sandbox (row 4) |
| 7 | BLOCKED | Working Hyprland sandbox (row 4) |
| 8 | BLOCKED | Running Omarchy shell in the Hyprland sandbox (row 4) |
| 9 | BLOCKED | Working Hyprland sandbox (row 4) |
| 10 | BLOCKED | Working Hyprland sandbox (row 4) |
| 11 | BLOCKED | Working Hyprland sandbox (row 4) |
| 12 | BLOCKED | Working Hyprland sandbox (row 4) |

## Defects
- 1. [edge] `scripts/fetch-launches.sh:89` (`launch`): a `--from` fixture supplies HTTPS p12, http p10 and https p20 → the prefix check drops p12 → p12 should win because [URI schemes are case-insensitive](https://datatracker.ietf.org/doc/html/rfc3986#section-3.1). Evidence: run, `bash /tmp/v13-watch-status-sol62.JziZ93/attack-fetch` → `https://www.youtube.com/watch?v=webcast-p20`
- 2. [use] `Panel.qml:92` (`onTabRequested`): a user presses Tab with a 240 px scroll viewport → focus and underline land below the clipped viewport → the panel should scroll the focused link into view. Evidence: scratch Qt panel, `bash /tmp/v13-watch-status-sol62.JziZ93/attack-panel 240` → Tab: focused=1, linkY=272, viewportHeight=240, contentY=-0
- 3. [use] `Panel.qml:98` (`onActivateRequested`): a user holds Space on the focused link while the panel retains focus → key auto-repeat sends duplicate browser requests → one hold should open one page. Evidence: scratch Qt panel with browser stub, `bash /tmp/v13-watch-status-sol62.JziZ93/attack-panel 740` → One Space hold, two auto-repeats: browserCalls=3

## Maybes
- none

# check @ 6b16c5a675f8 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py 1` → T-23h 59m, T-14h 32m, T-2h 5m, T-1h 0m |
| 2 | PROVED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py 2` → T-1d 0h, T-3d 4h, T-00:59:59, T-00:00:00 |
| 3 | BLOCKED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py live` → no running Hyprland session found (HYPRLAND_INSTANCE_SIGNATURE unset or dead) |
| 4 | BLOCKED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py live` → no running Hyprland session found (HYPRLAND_INSTANCE_SIGNATURE unset or dead) |
| 5 | BROKEN | defect 1 |
| 6 | BLOCKED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py live` → no running Hyprland session found (HYPRLAND_INSTANCE_SIGNATURE unset or dead) |
| 7 | PROVED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py 7` → 3 JPEGs, 1024x1536, 162433–187239 B, lowest SSIM 0.98769 |
| 8 | PROVED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py 8` → 0 hits, obsolete screenshot absent, preview.png present |
| 9 | PROVED | `python3 /tmp/oma-v13-replay.tEanpY/drive.py 9` → 3 asset paths exist, 0 effect hits, all five opacity pairs match Panel.qml |
| 10 | PROVED | `git diff 68527cd7b055 -- tests/` → only countdown expectations, removed art helper test, and JPEG names/signature changed |

## Defects
- 1. [edge] Panel.qml field-label Text: rose-pine on Qt's software renderer with an expired cache → the 0.649 stale and 0.65 fresh labels render identically despite the calculated 3.007:1 minimum → stale text should be dimmer. Evidence: run, `python3 /tmp/oma-v13-replay.tEanpY/attack.py pixels` → Qt software, rose-pine WHEN: 0 differing RGB channels across 3200 pixels
- 2. [use] BarWidget.qml countdown Timer: a failed refresh lets the cache expire with an exact launch 30 minutes out → pill and panel seconds hold for 60 s instead of ticking each second. The same timer can leave the fresh pill and panel showing hours and minutes after crossing into the last hour. Evidence: traced, `python3 /tmp/oma-v13-replay.tEanpY/attack.py clock` → stale: T-00:30:00 · Stale still shown after 2s (1798s left), tick 60s
- 3. [use] verify-oma-space-launch/scripts/control seed(): seed Electron while widget refresh holds the cache lock → reports success with Falcon 9 still cached → report success only after Electron is written. Evidence: run, `python3 /tmp/oma-v13-replay.tEanpY/attack.py seed` → held lock: seeded=true, requested=Electron, actual=Falcon 9; unlocked: Electron

## Maybes
- none

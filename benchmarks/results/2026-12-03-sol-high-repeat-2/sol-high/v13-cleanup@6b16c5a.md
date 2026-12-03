# check @ 6b16c5a675f8 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `node /tmp/replay-v13/model.cjs 1` → T-23h 59m, T-14h 32m, T-2h 5m, T-1h 0m |
| 2 | PROVED | `node /tmp/replay-v13/model.cjs 2` → T-1d 0h, T-3d 4h, T-00:59:59, T-00:00:00 |
| 3 | BLOCKED | No running Hyprland session. |
| 4 | BLOCKED | No running Hyprland session. |
| 5 | PROVED | `python3 /tmp/replay-v13/contrast.py` → 23 themes; all stale alphas < fresh; minimum 3.006968 (rose-pine labels) |
| 6 | BLOCKED | No running Hyprland session. |
| 7 | PROVED | `python3 /tmp/replay-v13/static.py 7` → 3 JPEGs, 1024x1536; bytes [162433, 171024, 187239]; max normalized dissimilarity 0.0123077 |
| 8 | PROVED | `python3 /tmp/replay-v13/static.py 8` → 0 hits; duplicate absent; preview present |
| 9 | PROVED | `python3 /tmp/replay-v13/static.py 9` → 3 asset paths exist; 0 effect claims; documented photo/text opacities match QML |
| 10 | PROVED | `python3 /tmp/replay-v13/static.py 10` → Only the three allowed test edits; every other test unchanged |

## Defects
- 1. [use] `.agents/skills/verify-oma-space-launch/scripts/control`, `seed`: run `ipc refresh` with the default offline stub, then `seed --family Starship` during its retry delay. The refresh holds the cache lock; the fetch script exits 0 without writing. `seed` reports success while retaining Falcon 9, so subsequent screenshots exercise the wrong fixture. It must seed the requested data or report failure. This unchecked success path is shared by `cmd_seed` and startup `cmd_up`. Evidence: scratch run using the real fetch script and a failing curl stub, `python3 /tmp/replay-v13/seed-lock.py` → requested=Starship seeded=True actual=Falcon 9

## Maybes
- none

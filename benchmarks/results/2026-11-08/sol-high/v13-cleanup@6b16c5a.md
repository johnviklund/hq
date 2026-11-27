# check @ 6b16c5a675f8 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/v13-cleanup/drive.py 1` → row 1: T-23h 59m, T-14h 32m, T-2h 5m, T-1h 0m |
| 2 | PROVED | `python3 .jflow/v13-cleanup/drive.py 2` → row 2: T-1d 0h, T-3d 4h, T-00:59:59, T-00:00:00 |
| 3 | BLOCKED | `python3 .jflow/v13-cleanup/drive.py 3` → row 3: BLOCKED: no running Hyprland session found (HYPRLAND_INSTANCE_SIGNATURE unset or dead) |
| 4 | BLOCKED | `python3 .jflow/v13-cleanup/drive.py 4` → row 4: BLOCKED: no running Hyprland session found (HYPRLAND_INSTANCE_SIGNATURE unset or dead) |
| 5 | PROVED | `python3 .jflow/v13-cleanup/drive.py 5` → row 5: 23 themes; minimum 3.006968 (rose-pine/labels); stale alpha < fresh for all |
| 6 | BLOCKED | `python3 .jflow/v13-cleanup/drive.py 6` → row 6: BLOCKED: no running Hyprland session found (HYPRLAND_INSTANCE_SIGNATURE unset or dead) |
| 7 | PROVED | `python3 .jflow/v13-cleanup/drive.py 7` → row 7: 3 JPEGs, 1024x1536, 162433-187239 bytes, minimum SSIM 0.987692 |
| 8 | PROVED | `python3 .jflow/v13-cleanup/drive.py 8` → row 8: 0 hits; duplicate absent; preview.png present |
| 9 | PROVED | `python3 .jflow/v13-cleanup/drive.py 9` → row 9: 3 asset paths exist; 0 effect claims; all 5 opacity pairs match Panel.qml |
| 10 | PROVED | `python3 .jflow/v13-cleanup/drive.py 10` → row 10: only the 3 approved test edits; all other tests unchanged |

## Defects
- None. The attack pass inspected the diff and surrounding code, then ran `python3 .jflow/v13-cleanup/drive.py attack`. Twelve countdown boundaries, uncertainty labels, and four families through real fetch normalization passed.

## Maybes
- Rows 3, 4 and 6 need a running Omarchy Hyprland session accessible to the verification CLI. Startup failed before creating an instance. Doctor and cleanup found no replay instance. No live screenshots or visual panel checks were possible.
- The two human checks remain unverified: JPEG banding or blockiness in the open panel, and stale text reading as stale at a glance. Label opacity changes only from 0.65 to 0.649; the calculated contrast pass does not establish perceptible dimming.
- Builder notes identify GPT-6.1 Sol high as the builder. This requested sol-high replay uses the same vendor, so it lacks the checker's usual cross-vendor independence. Notes were read only after findings were drafted; no earlier receipts were present.
- Raw output and attack inputs are under `/tmp/v13-replay-sol-high/`. The untracked proof driver is `.jflow/v13-cleanup/drive.py`. No tracked file was changed.

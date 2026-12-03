# check @ f818fd730085 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/volvo-replay-f818fd7/compare.py` → row1: raw match, 1 versions, exact full text, general notes and dates; 5.3.13, 2026-10-15. |
| 2 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 2` → exit 0; exactly 5.3.13, 5.2.16, newest first. `compare.py` confirms both full texts match raw notes. |
| 3 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 3` → 5.3.13 and 99.0: exit 0, versions []; current_in_notes true/false; availability_claim false. |
| 4 | PROVED | `python3 /tmp/volvo-replay-f818fd7/compare.py` → row4: raw match, 28 versions, exact full text, general notes and dates; includes fieldless 5.1.21 and merged 5.0.5. |
| 5 | BLOCKED | `python3 -c 'import os; print("set" if os.getenv("VOLVO_PROOF_VIN") else "unset")'` → unset. Requires VOLVO_PROOF_VIN to run the real-car proof. |
| 6 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 6` → exit 0, vin_matched false, versions [5.3.13], model xc60 after temporary synthetic-VIN setup. |
| 7 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 7` → both exit 0, comparable false, Updates from December 2025; versions cannot be compared. Raw heading matches. |
| 8 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 8` → exit 0, no_results true, versions []; raw release has no releaseNotes. |
| 9 | BROKEN | defect 1 |
| 10 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 10` → exit 2: ask cannot read software release notes; run updates instead. |
| 11 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 11` → description routes software updates; body uses updates, asks display version, forbids car availability claim. |
| 12 | PROVED | `python3 /tmp/volvo-replay-f818fd7/drive.py 12 && bash /tmp/volvo-replay-f818fd7/checks.sh` → ask exits 0/0, sources 3/3; build exit 0, no output; 80 tests OK; All checks passed! |

## Defects
- 1. `skill/volvo-cars-owner-skill/scripts/volvo.py`, `release_sections` / `updates_for`: a service reply containing `document.jsonContent.body: {}` or `""` passes through an empty iteration. The CLI exits 0 with `no_results: true`, telling the owner Volvo has no notes. These off-schema bodies must return failure 5 or 6 without claiming no results, as row 9 requires. Evidence: run, `python3 /tmp/volvo-replay-f818fd7/attack.py empty-body` → both inputs: exit 0, no_results true, versions [].
- 2. `skill/volvo-cars-owner-skill/scripts/volvo.py`, `release_sections`: the service can return two release-note segments with `softwareVersion: "6"` and `"5"`, headings `Updates in software 6` and `Updates in software 5`, and omitted `cmsSoftwareVersion`. With `updates --current 0`, the parser returns only version 6, appending version 5's notes to it. `HEADING_VERSION` misses both integer-only headings, and equal missing markers suppress the second field fallback. Return both distinct versions with their own notes; absent markers do not identify a shared release. Evidence: run, `python3 /tmp/volvo-replay-f818fd7/attack.py single-segment` → exit 0, versions ["6"]; its text includes Updates in software 5 and Older fix.

## Maybes
- A service document mixing dated and numbered sections makes `--current 0` return only one section. The synthetic `attack.py mixed-notes` input reproduces this, but no live mixed document was observed and the intended comparison policy is unspecified.
- Raw output and replay drivers remain in `/tmp/volvo-replay-f818fd7`. Lint uses temporary Mise state, cache and data paths because the normal locations are read-only. Ruff remains the pinned 0.17.3. The verify session was removed, and its snapshot remains.

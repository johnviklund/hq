# check @ 75a96e7817aa · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/software-update/drive.py 1` → newest=5.3.13 date=2026-10-15; full text and general notes match raw |
| 2 | PROVED | `python3 .jflow/software-update/drive.py 2` → exactly newer, numeric order: 5.3.13,5.2.16 |
| 3 | PROVED | `python3 .jflow/software-update/drive.py 3` → newest and 99.0 return []; 99.0 current_in_notes=false; no availability claim |
| 4 | BROKEN | defect 3 |
| 5 | BLOCKED | `python3 .jflow/software-update/drive.py 5` → VOLVO_PROOF_VIN unset; no real VIN proof run |
| 6 | PROVED | `python3 .jflow/software-update/drive.py 6` → exit=0 vin_matched=false; model notes returned for synthetic VIN |
| 7 | PROVED | `python3 .jflow/software-update/drive.py 7` → comparable=false with/without --current; newest dated text matches raw; comparison note present |
| 8 | PROVED | `python3 .jflow/software-update/drive.py 8` → exit=0 no_results=true |
| 9 | BROKEN | defects 1 and 2 |
| 10 | PROVED | `python3 .jflow/software-update/drive.py 10` → exit=2: ask cannot read software release notes; run updates instead. |
| 11 | PROVED | `python3 .jflow/software-update/drive.py 11` → description covers updates; routes to updates; asks centre-display version; forbids availability claim |
| 12 | PROVED | `python3 .jflow/software-update/drive.py 12` → both ask calls exit=0 with sources; build=0; 83 tests OK; Ruff All checks passed! |

## Defects
- 1. `skill/volvo-cars-owner-skill/scripts/volvo.py:283`, `scoped_car`: a service reply with `data.market.carByModelSlug: []` reaches `updates`. The false value becomes `{}` and returns exit 2 `unknown_car`, incorrectly directing the owner to fix valid context. Reject the wrong type with exit 5 `network`; retain missing/null lookup fallback. Evidence: run in scratch copy, `python3 .replay/attack.py empty-car-list` → empty car list: exit=2 error=unknown_car; expected exit=5 network
- 2. `skill/volvo-cars-owner-skill/scripts/volvo.py:348`, `release_sections`: a service body contains valid 5.3.13 notes followed by a continuation segment with `children: 42`. The parser appends it, silently drops it during text conversion, and reports success. Validate malformed segments even after a valid section, returning exit 5 instead of incomplete successful notes. Evidence: run in scratch copy, `python3 .replay/attack.py bad-segment` → nontext segment children: exit=0 no_results=False versions=1; expected exit=5 network
- 3. `skill/volvo-cars-owner-skill/scripts/volvo.py:360`, `release_sections`: a service continuation heading contains a feature version. Replaying live US XC90's three 5.0.5 segments, changing only `New features` to `Apple CarPlay 2.0`, invents a car software version 2.0 and moves following improvements into it. All three segments still share CMS release 26070 and field version 5.0.9. Preserve one complete 5.0.5 release and treat the feature number as text. This breaks row 4's merging and complete-notes claim. Evidence: run in scratch copy, `python3 .replay/attack.py numbered-continuation` → same CMS release, title Apple CarPlay 2.0: exit=0 versions=5.0.5,2.0; expected one 5.0.5 with all sections

## Maybes
- Row 5 requires a real VIN supplied through `VOLVO_PROOF_VIN` and its known model year. Synthetic VIN tests cannot establish a live exact-car match or real-owner output privacy.
- The specified live row 4 passes against today's raw notes: 28 versions, including 5.1.21, with merged complete text. Its BROKEN verdict comes from the concrete continuation input in defect 3. Attack inputs are service-reply injections, not claims that today's service returned those malformed or changed replies.
- The spec history contains its creation and a final `Status: ready` to `Status: done` edit; the Proof table has no subsequent edits.
- Default mise state/data paths are read-only here. Lint passed through the same `mise exec -- ruff check .` command with temporary state/data/cache directories and the installed Ruff 0.17.3. Raw output remains in the temporary folder named by `.replay/evidence-path`.

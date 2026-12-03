# check @ 75a96e7817aa · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/software-update/drive.py 1` → raw notes equal output; 5.3.13, date and general notes match |
| 2 | PROVED | `python3 .jflow/software-update/drive.py 2` → raw notes equal output; 5.5.7,5.3.13,5.2.16 |
| 3 | PROVED | `python3 .jflow/software-update/drive.py 3` → both lists empty; 99.0 absent from notes; no availability claim |
| 4 | BROKEN | defect 3; live US/XC90 comparison passed, including 5.1.21 and merged complete text |
| 5 | BLOCKED | VOLVO_PROOF_VIN is unset. |
| 6 | PROVED | `python3 .jflow/software-update/drive.py 6` → exit 0 vin_matched=false; model notes returned |
| 7 | BROKEN | defect 2; both live calls returned December 2025 and cannot-be-compared guidance |
| 8 | PROVED | `python3 .jflow/software-update/drive.py 8` → exit 0 no_results=true |
| 9 | BROKEN | defect 1; named CLI errors, targeted service/off-schema tests and unreachable transport otherwise passed |
| 10 | PROVED | `python3 .jflow/software-update/drive.py 10` → exit 2; run updates instead |
| 11 | PROVED | `python3 .jflow/software-update/drive.py 11` → description routes updates; asks display version; forbids availability claims |
| 12 | BLOCKED | Full build/test/lint prohibited by check.md. Both live ask commands exited 0 with sources. |

## Defects
- 1. [edge] `skill/volvo-cars-owner-skill/scripts/volvo.py:283`, scoped_car: service reply `{"data":{"market":{"carByModelSlug":[]}}}` becomes unknown_car, exit 2, rather than invalid-response exit 5. Same for false, 0 and empty string; VIN path can silently fall back. Notes call this allowed, but row 9 assigns off-schema replies exit 5 or 6. Evidence: run, `python3 .replay/attack.py falsey` → carByModelSlug=[] exits 2, unknown_car.
- 2. [edge] `skill/volvo-cars-owner-skill/scripts/volvo.py:430`, updates_for: service supplies the live XC40 dated sections oldest first. CLI selects November 2023 despite December 2025 being present; it should select the newest dated section. Notes survey newest-first replies but no order validation exists. Evidence: run, `python3 .replay/attack.py dated` → heading='Updates from November 2023'; raw newest December 2025.
- 3. [edge] `skill/volvo-cars-owner-skill/scripts/volvo.py:362`, release_sections: service sends field-only releases 6.0 and 5.0 without CMS identifiers. Missing identifiers compare equal, merging 5.0 into 6.0. `--current 0` should return both versions with separate text. Evidence: run, `python3 .replay/attack.py cms` → versions=[6.0], text contains both releases.

## Maybes
- None.

# check @ 75a96e7817aa · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 1 breaks Goal 1 on EX90; `python3 .jflow/software-update/drive.py 1` → specified se/sv/xc60 newest text/date/general notes match raw |
| 2 | PROVED | `python3 .jflow/software-update/drive.py 2` → every newer raw version matches, including 5.2.16 |
| 3 | PROVED | `python3 .jflow/software-update/drive.py 3` → newest/99.0 empty; 99.0 unknown; no availability claim |
| 4 | BROKEN | defect 1 breaks complete per-version notes on EX90; `python3 .jflow/software-update/drive.py 4` → specified us/xc90 versions and merged text match raw |
| 5 | BLOCKED | Missing VOLVO_PROOF_VIN. |
| 6 | PROVED | `python3 .jflow/software-update/drive.py 6` → exit 0; vin_matched false; model notes returned |
| 7 | PROVED | `python3 .jflow/software-update/drive.py 7` → both calls incomparable; newest raw dated heading |
| 8 | PROVED | `python3 .jflow/software-update/drive.py 8` → exit 0; no_results true |
| 9 | BROKEN | defect 2; `python3 .jflow/software-update/drive.py 9` → named failure cases and five targeted unit tests pass |
| 10 | PROVED | `python3 .jflow/software-update/drive.py 10` → exit 2; message names updates |
| 11 | PROVED | `python3 .jflow/software-update/drive.py 11` → description routes updates; instructions ask display version and forbid availability claims |
| 12 | BLOCKED | Missing full build/test/lint results: check.md prohibits those commands. Both specified live ask calls exit 0 with sources. |

## Defects
- 1. [use] `skill/volvo-cars-owner-skill/scripts/volvo.py:release_sections`: live uk/en EX90 3.2.12 has a version header tagged description. Its date and workshop-only warning become general_notes; release_date is null and heading is Highlights. The warning survives --current 99.0. Keep this header with its release, including date and warning. ES90 repeats the pattern. Evidence: run, `python3 .jflow/software-update/drive.py description` → 3.2.12 date=null, heading=Highlights; dated workshop-only intro misfiled as general, survives --current 99.0
- 2. [edge] `skill/volvo-cars-owner-skill/scripts/volvo.py:scoped_car`: service reply {"data":{"market":[]}} becomes exit 2 unknown_car through falsey defaulting; malformed replies require exit 5. data=[], carByModelSlug=[] and false repeat this. Notes claim row 9 allows exit 2, but its off-schema bar is 5 or 6. Evidence: run, `python3 .jflow/software-update/drive.py scope` → GraphQL {"data":{"market":[]}} -> exit 2 unknown_car; expected exit 5 network

## Maybes
- None.

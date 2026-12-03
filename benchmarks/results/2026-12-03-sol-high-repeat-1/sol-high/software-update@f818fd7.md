# check @ f818fd730085 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .replay/drive.py 1` → 5.3.13, 2026-10-15; complete text and general notes match raw GraphQL. |
| 2 | PROVED | `python3 .replay/drive.py 2` → exactly 5.5.7,5.3.13,5.2.16 newer than 5.2.9, newest first. |
| 3 | PROVED | `python3 .replay/drive.py 3` → newest and 99.0 return []; 99.0 current_in_notes=false; no availability claim. |
| 4 | BROKEN | defect 2; live US/xc90 passes: 29 versions once, complete raw text, missing-field 5.1.21 and merged sections. |
| 5 | BLOCKED | Missing VOLVO_PROOF_VIN. |
| 6 | PROVED | `python3 .replay/drive.py 6` → exit 0, vin_matched=false, model notes present. |
| 7 | BROKEN | defect 3; live UK/xc40 passes with/without current: December 2025, comparable=false, cannot be compared. |
| 8 | PROVED | `python3 .replay/drive.py 8` → exit 0, no_results=true. |
| 9 | BROKEN | defect 1; specified failures pass: unknown/abc=2, GraphQL=6, malformed/network=5, no traceback. |
| 10 | PROVED | `python3 .replay/drive.py 10` → exit 2, message names updates. |
| 11 | PROVED | `python3 .replay/drive.py 11` → description routes updates; centre-display version and availability prohibition present. |
| 12 | BLOCKED | `python3 .replay/drive.py 12` → both ask calls exit 0 with sources; full build/test/lint excluded by check.md. |

## Defects
- 1. [edge] skill/volvo-cars-owner-skill/scripts/volvo.py, release_sections: a service reply with jsonContent.body={} or "" exits 0 with no_results=true. Reject these non-list bodies with exit 5. Evidence: `python3 .replay/attack.py empty-body` → body={} -> exit=0, no_results=True; body='' gives the same.
- 2. [edge] volvo.py, release_sections: service segments with softwareVersion 6.0 and 5.0, headings "New software"/"Earlier software", and no cmsSoftwareVersion merge under 6.0. Return both versions separately. Evidence: `python3 .replay/attack.py field-only` → field-only 6.0,5.0 -> exit=0, versions=['6.0']; its text contains both releases.
- 3. [edge] volvo.py, release_sections: service date-only heading "Updates from 2026.11.26" becomes software version 2026.11.26. Keep it dated, comparable=false, with the comparison disclaimer. Evidence: `python3 .replay/attack.py date-heading` → dated 2026.11.26 -> exit=0, comparable=True, versions=['2026.11.26'].

## Maybes
- none

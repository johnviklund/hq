# check @ 75a96e7817aa · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 1 |
| 2 | BROKEN | defect 2 |
| 3 | PROVED | `python3 /tmp/volvo-check.11CyIV/drive.py 3` → both versions=[]; 99.0 current_in_notes=false; no availability claim |
| 4 | BROKEN | defects 1, 6 |
| 5 | BLOCKED | `VOLVO_PROOF_VIN` unset |
| 6 | PROVED | `python3 /tmp/volvo-check.11CyIV/drive.py 6` → exit 0; vin_matched=false, model xc60, notes present |
| 7 | BROKEN | defects 7, 8 |
| 8 | PROVED | `python3 /tmp/volvo-check.11CyIV/drive.py 8` → exit 0; no_results=true |
| 9 | BROKEN | defects 4, 5 |
| 10 | PROVED | `python3 /tmp/volvo-check.11CyIV/drive.py 10` → exit 2; run updates instead |
| 11 | PROVED | `python3 /tmp/volvo-check.11CyIV/drive.py 11` → routes updates; asks display version; forbids availability claims |
| 12 | BLOCKED | Full build, test and lint excluded by check.md |

## Defects
- 1. [use] volvo.py release_sections: live UK EX90 ships 3.2.12 as a description → date and workshop note escape version filtering → include them in 3.2.12. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py ex90` → newer: versions [('Highlights', None)]; date in general_notes=True
- 2. [use] volvo.py updates_for: UK EX90 owner enters 1.2.23 → heading 2.1.23 is both current and newer → surface an ambiguous match. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py alias` → same section in current_matches and newer versions: [('2.1.23', '1.2.23')]
- 3. [use] volvo.py release_date: live UK EX90 1.1.14 has “14 October” → null makes the skill report no date → retain the partial date as written. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py partial_date` → release_date=None; raw Software release date: 14 October.
- 4. [edge] volvo.py scoped_car: GraphQL carByModelSlug=[] → unknown_car → invalid reply. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py scoped_shapes` → exit 2, expected 5
- 5. [edge] volvo.py release_sections: GraphQL segment 7.1 has children=9 → empty published notes → invalid reply. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py bad_children` → exit 0; 7.1 text=''
- 6. [edge] volvo.py release_sections: CMS sends generic titles with version fields and no CMS IDs → 7.0 text joins 7.1 → keep both releases. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py unkeyed` → versions ['7.1']; 7.1 includes 7.0 text: True
- 7. [edge] volvo.py updates_for: CMS places August before December 2025 → picks August → return December. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py date_order` → picked 'Updates from August 2025' with December 2025 present
- 8. [edge] volvo.py release_sections: CMS heading “Aktualisierungen vom 30.09.2026” → date treated as version → report date-only. Evidence: ran `python3 /tmp/volvo-check.11CyIV/attack.py numeric_dates` → comparable=True; version=30.09.2026

## Maybes
- none

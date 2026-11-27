# check @ f818fd730085 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 1` → Exit 0, 5.3.13 dated 2026-10-15, full text and general notes match raw. |
| 2 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 2` → Newer raw versions exactly 5.3.13, 5.2.16. |
| 3 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 3` → UK XC60 5.3.13 and 99.0 return empty lists, 99.0 flagged absent, no availability claim. |
| 4 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 4` → All 28 including 5.1.21, repeated sections merged, full text matches raw. |
| 5 | BLOCKED | `VOLVO_PROOF_VIN` unset. |
| 6 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 6` → Exit 0, vin_matched=false, document and 5.3.13 match model query. |
| 7 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 7` → Both calls give comparable=false, December 2025, cannot compare. |
| 8 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 8` → Exit 0, no_results=true. |
| 9 | BROKEN | defect 3 |
| 10 | PROVED | `python3 /tmp/jflow-f818fd730085/drive.py 10` → Exit 2, “run updates instead.” |
| 11 | PROVED | `sed -n '1,11p;77,98p' skill/volvo-cars-owner-skill/SKILL.md` → Description covers updates, directs updates and centre display, forbids availability claims. |
| 12 | BLOCKED | Full build, test and lint reserved for jflow done by check.md. |

## Defects
- 1. [use] volvo.py release_sections: live US EX90 tags the 3.2.12 heading/date as description → they go into general_notes → they belong in the 3.2.12 entry. Evidence: run, `python3 /tmp/jflow-f818fd730085/attack.py ex90` → 3.2.12 heading=Highlights release_date=None; raw title/date in general_notes=True.
- 2. [use] volvo.py updates_for: UK XC60 current 5.0.9 hides its 5.0.5 heading, and US EX90 current 1.2.23 includes its own 2.1.23 entry as newer → match and compare the same release and expose both numbers. Evidence: run, `python3 /tmp/jflow-f818fd730085/attack.py alias` → current_in_notes=true, returned as newer=2.1.23.
- 3. [edge] volvo.py scoped_car/release_sections/updates_for: GraphQL supplies an empty object as body, false as car or true as year → reports no notes, unknown car or success → exit 5. Evidence: run, `python3 /tmp/jflow-f818fd730085/attack.py shape` → body={}: 0/no_results=True; car=false: 2/unknown_car; year=true: 0/modelYear=True.
- 4. [edge] volvo.py updates_for: date-only service body places August before December 2025 → selects August → select the newest month. Evidence: run, `python3 /tmp/jflow-f818fd730085/attack.py dated` → selected Updates from August 2025.
- 5. [edge] volvo.py car_context: saved VIN plus explicit same model → skips VIN lookup → keep exact-car scope. Evidence: run, `python3 /tmp/jflow-f818fd730085/attack.py same-scope` → --model xc60: exit 0, sent VIN=False, vin_matched=False, year=2027.

## Maybes
- none

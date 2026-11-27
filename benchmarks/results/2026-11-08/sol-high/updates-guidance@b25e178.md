# check @ b25e1788696b · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/updates-guidance/drive.py fresh --row 1 --twice` → Both ran updates and ask; System → Systeminformation → Mjukvaruuppdatering; check page, no promise the number appears there. |
| 2 | PROVED | `python3 .jflow/updates-guidance/drive.py fresh --row 2 --twice` → Both give "System > Software update", without System details. |
| 3 | BROKEN | defect 1 |
| 4 | PROVED | `python3 .jflow/updates-guidance/drive.py fresh --row 4 --twice` → Both report no V70 notes; neither gives a path or offers comparison. |
| 5 | PROVED | `python3 .jflow/updates-guidance/drive.py fresh --row 5 --twice` → Both cannot see the car; notification and System > System details > Software update; neither asserts arrival. |
| 6 | PROVED | `python3 .jflow/updates-guidance/drive.py fresh --row 6 --twice` → Both cannot compare 5.0 with dated notes; December 2025, no exact date, no recheck request. Section explicitly covers null. |
| 7 | PROVED | `python3 .jflow/updates-guidance/drive.py fresh --row 7 --twice` → Both name "Updates in software 3.4.5" and "Updates in software 3.4.4"; cannot choose which fits; no missing-field warning. |
| 8 | PROVED | `python3 .jflow/updates-guidance/drive.py fresh --row 8 --twice` → Both attribute "tillgänglig" to Volvo without claiming availability for the car. Section permits attributed quotation. |
| 9 | BROKEN | defect 2 |
| 10 | PROVED | `python3 .jflow/updates-guidance/drive.py 10` → row10 PROVED: 3 sources; VIN fallback false, no VIN; no-VIN error text unchanged |
| 11 | PROVED | `python3 .jflow/updates-guidance/drive.py 11` → row11 PROVED: all 4 Base/HEAD stdout pairs byte-identical; all exits 0 |

## Defects
- 1. [P2] `skill/volvo-cars-owner-skill/SKILL.md:92`, Answer software update questions: UK/en/XC40, "Is there a newer software version for my car?" → The first fresh answer requests the installed version and offers comparison after receiving date-only notes. The second passes. → Both must give Download Centre and end without requesting or offering a version comparison. Evidence: run, `python3 .jflow/updates-guidance/drive.py fresh --row 3 --repeat 1` → "If you tell me your installed version number, I can check it against the published notes"
- 2. [P1] `skill/volvo-cars-owner-skill/scripts/volvo.py:287`, scoped_post: Save a synthetic VIN; include it in the owner's wiper-blade question. The service returns `carByVin: null`, then a model-search GraphQL error quoting that question. → `by_vin` is false, so exit 6 prints the error verbatim, including the saved VIN. → Keep the saved VIN private through fallback errors while preserving ordinary errors without saved VINs. Direct VIN search and all three VIN fetch error cases pass; fallback breaks row 9's absence claim. Evidence: run with stubbed replies, `python3 .jflow/updates-guidance/drive.py fallback` → fallback-search: exit=6; saved VIN leaked=True

## Maybes
- Fresh rows ran twice in separate Haiku 5.5 sessions, with only the shipped skill, isolated saved context and the live public service. Raw evidence remains in `/tmp/updates-guidance-check/`.
- Compileall exits 0 with no output. Unit tests report `Ran 85 tests` and `OK`. Ruff 0.17.3 reports `All checks passed!` through `mise exec`, using temporary mise state and data directories because the home directory is read-only.
- Attack arrival prompts for UK/en/V70 and UK/en/XC40 pass. Verification storage and temporary assistant sessions were cleaned up. No tracked file changed.

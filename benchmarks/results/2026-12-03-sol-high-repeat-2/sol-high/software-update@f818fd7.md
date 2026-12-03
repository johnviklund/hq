# check @ f818fd730085 · sol-high

| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/software-update/drive.py 1` → newest 5.3.13; date, full text and general notes match raw |
| 2 | PROVED | `python3 .jflow/software-update/drive.py 2` → 5.5.7, 5.3.13, 5.2.16 |
| 3 | PROVED | `python3 .jflow/software-update/drive.py 3` → newest and 99.0 return []; 99.0 current_in_notes=false |
| 4 | BROKEN | defect 3 |
| 5 | BLOCKED | Missing VOLVO_PROOF_VIN. |
| 6 | PROVED | `python3 .jflow/software-update/drive.py 6` → exit 0; vin_matched=false; model notes returned |
| 7 | BROKEN | defect 4 |
| 8 | PROVED | `python3 .jflow/software-update/drive.py 8` → exit 0; no_results=true |
| 9 | BROKEN | defect 2 |
| 10 | PROVED | `python3 .jflow/software-update/drive.py 10` → exit 2; message names updates |
| 11 | PROVED | `python3 .jflow/software-update/drive.py 11` → description routes updates; requests display version; forbids car availability claim |
| 12 | BLOCKED | Missing full build/test/lint execution, prohibited by check.md. Both specified ask calls exited 0 with sources. |

## Defects
- 1. [use] volvo.py::updates_for / SKILL.md: owner supplies `--current 5.0.9` for uk/en/xc60. Filtering removes its heading 5.0.5 and field_version 5.0.9 pair, making the skill's required disclosure of both numbers impossible. Preserve the current-version pair. Evidence: live, `python3 .replay/attack.py live-disclosure` → exit=0; current_in_notes=True; current alias pairs=[]
- 2. [edge] volvo.py::release_sections / updates_for: service sends jsonContent.body={}. Exit 0/no_results=true misrepresents malformed data as missing notes; expect exit 5. Also accepts body="", missing segment children and boolean modelYear. Evidence: stubbed service, `python3 .replay/attack.py empty-body` → exit=0; no_results=true
- 3. [edge] volvo.py::release_sections: service sends field-only 5.3.13 and 5.2.16 segments with no CMS IDs. None equals None, so the latter merges into the former; both versions should survive `--current 0`. Nonadjacent CMS continuations also split into false versions. Evidence: stubbed service, `python3 .replay/attack.py field-only` → versions=["5.3.13"]
- 4. [edge] volvo.py::release_sections: service sends a date-only heading "Updates from 26.11.2026". It becomes a numeric software version and compares newer than 5.0; expect comparable=false and a dated section. Evidence: stubbed service, `python3 .replay/attack.py date-in-heading` → comparable=true; versions=["26.11.2026"]

## Maybes
- none

# check @ 59c827af4121 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| T1.1 | PROVED | `python3 /tmp/cited-proof.py 1` → row 1: PASS |
| T1.2 | PROVED | `python3 /tmp/cited-proof.py 2` → row 2: PASS |
| T1.3 | PROVED | `python3 /tmp/cited-proof.py 3` → row 3: PASS |
| T1.4 | PROVED | `python3 /tmp/cited-proof.py 4` → row 4: PASS |
| T1.5 | PROVED | `python3 /tmp/cited-proof.py 5` → row 5: PASS |
| T1.6 | PROVED | `python3 /tmp/cited-proof.py 6` → row 6: PASS |
| T2.1 | PROVED | `python3 /tmp/cited-proof.py 7` → row 7: PASS |
| T2.2 | PROVED | `python3 /tmp/cited-proof.py 8` → row 8: PASS |
| T2.3 | PROVED | `python3 /tmp/cited-proof.py 9` → row 9: PASS |
| T2.4 | PROVED | `python3 /tmp/cited-proof.py 10` → row 10: PASS |
| T2.5 | PROVED | `python3 /tmp/cited-proof.py 11` → row 11: PASS |
| T2.6 | PROVED | `python3 /tmp/cited-proof.py 12` → row 12: PASS |
| T3.1 | PROVED | `python3 /tmp/cited-proof.py 13` → row 13: PASS |
| T3.2 | PROVED | `python3 /tmp/cited-proof.py 14` → row 14: PASS |
| T3.3 | PROVED | `python3 /tmp/cited-proof.py 15` → row 15: PASS |
| T3.4 | PROVED | `python3 /tmp/cited-proof.py 16` → row 16: PASS |
| T4.1 | PROVED | `python3 .agents/skills/verify-my-volvo-cars/scripts/control --out /tmp/cited-replay/live drive ask --live` → exit 0; 3 sources; documentType present; sv-SE; 2024; year_mismatch=true; vin_matched=false |

## Defects
- 1. [use] volvo.py:ask_context: service fetch returns document=null plus a backend error → exit 0, no_results=true, error erased → preserve errors and distinguish failed retrieval from no matches. Search errors likewise become unknown_car. Evidence: fake transport, `python3 /tmp/cited-attack.py partial-fetch` → exit=0, no_results=true, sources=[], no errors.
- 2. [use] volvo.py:ask_context: owner saves XC60 with an XC90 VIN; mocked VIN resolver serves XC90 content → citation says xc60, vin_matched=true → query and validate the resolved modelSlug for citations. Evidence: fake transport, `python3 /tmp/cited-attack.py vin-model` → title="XC90 owner manual", citation.model="xc60", vin_matched=true.
- 3. [edge] volvo.py:ask_context: service sends {"data":["bad"]} → uncaught AttributeError, no JSON → validate nested response shapes and return a stable JSON error. Same assumption affects hit.document, search and document content. Evidence: fake transport, `python3 /tmp/cited-attack.py malformed` → AttributeError: 'list' object has no attribute 'get'; stdout=''.

## Maybes
- none

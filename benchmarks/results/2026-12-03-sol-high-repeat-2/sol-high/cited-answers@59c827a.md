# check @ 59c827af4121 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/cited-check/prove.py 1` → row 1: PROVED |
| 2 | PROVED | `python3 /tmp/cited-check/prove.py 2` → row 2: PROVED |
| 3 | PROVED | `python3 /tmp/cited-check/prove.py 3` → row 3: PROVED |
| 4 | PROVED | `python3 /tmp/cited-check/prove.py 4` → row 4: PROVED |
| 5 | PROVED | `python3 /tmp/cited-check/prove.py 5` → row 5: PROVED |
| 6 | PROVED | `python3 /tmp/cited-check/prove.py 6` → row 6: PROVED |
| 7 | PROVED | `python3 /tmp/cited-check/prove.py 7` → row 7: PROVED |
| 8 | PROVED | `python3 /tmp/cited-check/prove.py 8` → row 8: PROVED |
| 9 | PROVED | `python3 /tmp/cited-check/prove.py 9` → row 9: PROVED |
| 10 | PROVED | `python3 /tmp/cited-check/prove.py 10` → row 10: PROVED |
| 11 | PROVED | `python3 /tmp/cited-check/prove.py 11` → row 11: PROVED |
| 12 | PROVED | `python3 /tmp/cited-check/prove.py 12` → row 12: PROVED |
| 13 | PROVED | `python3 /tmp/cited-check/prove.py 13` → row 13: PROVED |
| 14 | PROVED | `python3 /tmp/cited-check/prove.py 14` → row 14: PROVED |
| 15 | PROVED | `python3 /tmp/cited-check/prove.py 15` → row 15: PROVED |
| 16 | PROVED | `python3 /tmp/cited-check/prove.py 16` → row 16: PROVED |
| 17 | PROVED | `python3 .agents/skills/verify-my-volvo-cars/scripts/control --out /tmp/cited-check/live drive ask --live` → exit 0; 3 sources; sv-SE; modelYear 2024; year_mismatch true; vin_matched false |

## Defects
- 1. [use] P2 `skill/volvo-cars-owner-skill/scripts/volvo.py:297`, `ask_context`: service fetch returns `document:null` with partial GraphQL errors → errors vanish, exit 0 claims no matches. Preserve errors or report failure. Also affects partial search and usable fetch data. Evidence: run, `python3 /tmp/cited-check/attack.py partial` → ask: exit=0 no_results=True errors=None; graphql: exit=0 errors preserved
- 2. [edge] P2 `skill/volvo-cars-owner-skill/scripts/volvo.py:292`, `ask_context`: service returns `carByModelSlug:{modelYear:2024,search:{results:null}}` → uncaught TypeError, no JSON. Return a structured invalid-response error. Same unchecked shapes affect result entries and nested document content. Evidence: run, `python3 /tmp/cited-check/attack.py null-results` → TypeError: 'NoneType' object is not subscriptable

## Maybes
- none

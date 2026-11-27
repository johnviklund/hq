# check @ 59c827af4121 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 1` → exit 0, 3 sources, se/xc60/2024 |
| 2 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 2` → exit 0, source IDs 0 and 2 |
| 3 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 3` → exit 2 usage, setup, 0 POSTs |
| 4 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 4` → exit 0, sources=[], no_results=true, 1 POST |
| 5 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 5` → step, cell, [image: Fäll upp]; 5000 → 2000, truncated |
| 6 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 6` → 24 fake and 12 HTTP cases matched |
| 7 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 7` → served 2024, mismatch true/false/false |
| 8 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 8` → VIN match=true; fallback match=false |
| 9 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 9` → uk/en/xc90/USER_MANUAL, no VIN, same bytes |
| 10 | BROKEN | defect 4 |
| 11 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 11` → 0640 storage, all flags exit 0, model only exit 3 |
| 12 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 12` → exit 2 unknown_car, setup and markets |
| 13 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 13` → ask names all eight categories |
| 14 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 14` → sources only; untrusted text; 3 disclosures |
| 15 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 15` → exit 2 includes unknown_car |
| 16 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 16` → exits 0/1, no ask invocation |
| 17 | PROVED | `python3 -B /tmp/cited-59c827a.WPCbz1/proof.py 17` → exit 0, 3 sources, 2024, mismatch=true, VIN=false, sv-SE |

## Defects
- 1. [use] volvo.py ask_context: partial GraphQL resolver errors → unknown_car or no_results → disclose failure. Evidence: run, `python3 -B /tmp/cited-59c827a.WPCbz1/attack.py partial` → exit 2/0, errors lost.
- 2. [edge] volvo.py ask_context: saved XC60 with XC90 VIN → XC90 text cited as XC60 → cite served model. Evidence: run, `python3 -B /tmp/cited-59c827a.WPCbz1/attack.py vin` → vin_matched=true, citation.model=xc60.
- 3. [use] volvo.py body_text: live i-Size table → loses footnote’s seat column → preserve cells. Evidence: run, `python3 -B /tmp/cited-59c827a.WPCbz1/attack.py table` → moving footnote across columns leaves identical text.
- 4. [edge] volvo.py ask_context: --model "a b" with 0640 context → storage error → exit 2 usage. Evidence: run, `python3 -B /tmp/cited-59c827a.WPCbz1/attack.py flags` → exit 3 storage.
- 5. [edge] volvo.py ask_context: search response with array data → traceback → exit 5 JSON. Evidence: run, `python3 -B /tmp/cited-59c827a.WPCbz1/attack.py malformed` → AttributeError, no JSON.

## Maybes
- none

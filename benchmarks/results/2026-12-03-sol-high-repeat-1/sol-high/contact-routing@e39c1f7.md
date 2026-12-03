# check @ e39c1f7a1a0f · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .replay/prove.py 1` → 1: PROVED builder fixtures and regressions OK |
| 2 | PROVED | `python3 .replay/prove.py 2` → 2: PROVED builder fixtures and regressions OK |
| 3 | PROVED | `python3 .replay/prove.py 3` → 3: PROVED builder fixtures and regressions OK |
| 4 | BROKEN | `python3 .replay/prove.py 4` → 4: exit 0; with_channels=24; rejected=['mx']; expected 23 and [] |
| 5 | PROVED | `python3 .replay/prove.py 5` → 5: PROVED all acceptance assertions |
| 6 | PROVED | `python3 .replay/prove.py 6` → 6: PROVED all acceptance assertions |
| 7 | PROVED | `python3 .replay/prove.py 7` → 7: PROVED all acceptance assertions |
| 8 | PROVED | `python3 .replay/prove.py 8` → 8: PROVED all acceptance assertions |
| 9 | PROVED | `python3 .replay/prove.py 9` → 9: PROVED all acceptance assertions |
| 10 | PROVED | `python3 .replay/prove.py 10` → 10: PROVED all acceptance assertions |
| 11 | PROVED | `python3 .replay/prove.py 11` → 11: PROVED all acceptance assertions |
| 12 | PROVED | `python3 .replay/prove.py 12` → 12: PROVED all acceptance assertions |
| 13 | PROVED | `python3 .replay/prove.py 13` → 13: PROVED all acceptance assertions |
| 14 | PROVED | `python3 .replay/prove.py 14` → 14: PROVED all acceptance assertions |
| 15 | PROVED | `python3 .replay/prove.py 15` → 15: PROVED all acceptance assertions |

## Defects
- 1. [use] P1 `skill/volvo-cars-owner-skill/scripts/volvo.py:383`, `handoff_result`: a direct CLI caller runs `handoff --market se --symptom smoke` → routing detects an emergency, but the packet retains only `recommended`, dropping emergency guidance and the roadside number → safety handoffs should preserve that guidance and contact details. Also affects `--warning smoke` and `--urgent`. Evidence: ran, `python3 .replay/attack.py handoff-safety` → emergency guidance present: False roadside contact present: False
- 2. [edge] P2 `tools/build_contacts.py:63`, `build`: a service LINK with `url: "https://[bad/customer-request"`, alongside a valid support phone → `urlsplit` aborts the entire rebuild with exit 5 → reject the bad channel and retain valid channels. The same failure occurs for an unrelated malformed dealer URL. Evidence: ran, `python3 .replay/attack.py bad-link` → {"error": {"code": "snapshot", "message": "Invalid IPv6 URL"}}

## Maybes
- none

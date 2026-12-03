# check @ e39c1f7a1a0f · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .replay/prove.py 1` → row 1: PASS |
| 2 | BROKEN | defect 1 |
| 3 | PROVED | `python3 .replay/prove.py 3` → row 3: PASS; contacts and warning suites OK |
| 4 | BROKEN | `python3 .replay/prove.py 4` → {"with_channels": 24, "rejected": ["mx"]}; plan requires 23 and [] |
| 5 | PROVED | `python3 .replay/prove.py 5` → row 5: PASS |
| 6 | PROVED | `python3 .replay/prove.py 6` → row 6: PASS |
| 7 | PROVED | `python3 .replay/prove.py 7` → row 7: PASS |
| 8 | PROVED | `python3 .replay/prove.py 8` → row 8: PASS |
| 9 | PROVED | `python3 .replay/prove.py 9` → row 9: PASS |
| 10 | PROVED | `python3 .replay/prove.py 10` → row 10: PASS |
| 11 | PROVED | `python3 .replay/prove.py 11` → row 11: PASS |
| 12 | PROVED | `python3 .replay/prove.py 12` → row 12: PASS |
| 13 | PROVED | `python3 .replay/prove.py 13` → row 13: PASS |
| 14 | PROVED | `python3 .replay/prove.py 14` → row 14: PASS |
| 15 | PROVED | `python3 .replay/prove.py 15` → row 15: PASS |

## Defects
- 1. [edge] tools/build_contacts.py:63, build: service supplies a LINK with URL `https://[bad]/se/customer-request` alongside a valid support phone. URL parsing aborts the entire snapshot with exit 5, discarding the phone; drop the invalid channel, retain valid channels and add the market to `rejected`. Other malformed authorities hit the same unguarded `urlsplit`. Evidence: ran, `python3 .replay/attack.py` → LINK malformed host: exit 5; 'bad' does not appear to be an IPv4 or IPv6 address; valid phone lost

## Maybes
- none

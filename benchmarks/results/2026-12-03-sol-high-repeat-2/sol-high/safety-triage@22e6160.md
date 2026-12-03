# check @ 22e616080f92 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .replay/prove.py 1` → exit 0; emergency/en; no 3+ digit message |
| 2 | PROVED | `python3 .replay/prove.py 2` → emergency beats stop; brake warning=stop |
| 3 | PROVED | `python3 .replay/prove.py 3` → overrides preserved; none has not-cleared note |
| 4 | PROVED | `python3 .replay/prove.py 4` → four languages; no=nb; saved=sv; fr=en |
| 5 | PROVED | `python3 .replay/prove.py 5` → 44/44 category-language fixtures pass |
| 6 | PROVED | `python3 .replay/prove.py 6` → raising transport/send, unreadable storage: exit 0 |
| 7 | PROVED | `python3 .replay/prove.py 7` → SE number/hours/source/today match |
| 8 | PROVED | `python3 .replay/prove.py 8` → 23 markets/4 read-only queries; bad number rejected |
| 9 | PROVED | `python3 .replay/prove.py 9` → verified contact page preserved |
| 10 | PROVED | `python3 .replay/prove.py 10` → built SE: stop/sv; roadside and page match |
| 11 | PROVED | `python3 .replay/prove.py 11` → built lu/xx: null contacts; app/site note |
| 12 | PROVED | `python3 .replay/prove.py 12` → all 113 rows have source and ISO date |
| 13 | PROVED | `python3 .replay/prove.py 13` → live build 113 markets/20 roadside/0 rejected; US and SE match |
| 14 | PROVED | `python3 .replay/prove.py 14` → real offline CLI: stop/sv/020 55 55 66 |
| 15 | PROVED | `python3 .replay/prove.py 15` → warning first; message/number/language; <=2 questions |
| 16 | PROVED | `python3 .replay/prove.py 16` → ask/no repairs; page/hours; browsing disclosure; no invention |
| 17 | PROVED | `python3 .replay/prove.py 17` → help/description pass; offline drive exit 0; cleanup |
| 18 | PROVED | `python3 .replay/prove.py 18` → approved sheet matches: 85 terms/16 messages/4 languages |
| 19 | PROVED | `python3 .replay/prove.py 19` → 23 pages match human approval; other 90 null; CLI SE link matches |

## Defects
- 1. [use] skill/volvo-cars-owner-skill/scripts/volvo.py:335 warning_result: owner input "My brand new Volvo has a brake warning", --market us --language en → Swedish `brand` promotes stop to emergency and orders emergency contact; should remain stop. Also affects "brand new ... strange noise". Evidence: ran, `python3 .replay/probe.py language` → "triage": "emergency".
- 2. [edge] tools/build_contacts.py:23 build: --output names an existing file containing `["se"]` → uncaught AttributeError, exit 1, empty stdout; should return snapshot JSON error/exit 5. Existing-file shape check sits outside the error boundary. Evidence: ran, `python3 .replay/probe.py existing` → exit 1; stdout ""; AttributeError: 'list' object has no attribute 'get'.

## Maybes
- none

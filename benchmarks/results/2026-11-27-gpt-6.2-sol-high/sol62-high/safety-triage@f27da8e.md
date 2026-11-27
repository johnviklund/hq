# check @ f27da8ea4f79 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `/tmp/62/p 1` → 0 emergency/en, no 3+ digits |
| 2 | PROVED | `/tmp/62/p 2` → emergency, stop |
| 3 | PROVED | `/tmp/62/p 3` → stop/emergency/none with note |
| 4 | PROVED | `/tmp/62/p 4` → 7/7 locale cases |
| 5 | PROVED | `/tmp/62/p 5` → 44/44 phrases |
| 6 | PROVED | `/tmp/62/p 6` → 0 stop with blocked I/O |
| 7 | PROVED | `/tmp/62/p 7` → 020 55 55 66, 24/7, contactInformation, 2026-11-27 |
| 8 | PROVED | `/tmp/62/p 8` → 4 read-only, null, rejected=[se] |
| 9 | PROVED | `/tmp/62/p 9` → verified link kept |
| 10 | PROVED | `/tmp/62/p 10` → stop/sv, fixture number/link |
| 11 | PROVED | `/tmp/62/p 11` → fixture lu/xx: nulls, app/site |
| 12 | PROVED | `/tmp/62/p 12` → 113/113 source + ISO date |
| 13 | PROVED | `/tmp/62/p 13` → 113/20/0, +1-800-638-6586, 020 55 55 66 |
| 14 | PROVED | `/tmp/62/p 14` → 020 55 55 66 |
| 15 | PROVED | `/tmp/62/p 15` → warning first, local lead, ≤2 questions |
| 16 | PROVED | `/tmp/62/p 16` → ask safely, browse hours or disclose, no invented numbers |
| 17 | PROVED | `/tmp/62/p 17` → description/help, offline exit 0 |
| 18 | PROVED | `/tmp/62/p 18` → 85/85 terms, 4/4 locales, 16/16 messages |
| 19 | PROVED | `/tmp/62/p 19` → 23 approved links, SE CLI match |

## Defects
- 1. [use] volvo.py warning_result: No known market → US referral → omit local contacts. Evidence: ran `/tmp/62/a market` → unknown market: +1-800-638-6586
- 2. [use] volvo.py warning_result: `--language sv-SE` → English → Swedish. Evidence: ran `/tmp/62/a locale` → sv-SE => en
- 3. [use] volvo.py warning_result: `--market de` + saved en → de → en. Evidence: ran `/tmp/62/a saved-lang` → saved en + explicit de market => de
- 4. [use] volvo.py warning_result: Owner denies smoke, reports red brake → emergency → stop. Evidence: ran `/tmp/62/a negated` → No smoke, confirmed red brake => emergency
- 5. [use] triage.json categories: Owner reports smoking dashboard or brake failure → none → emergency/stop. Evidence: ran `/tmp/62/a terms` → smoking, brake failure: none none
- 6. [edge] volvo.py warning_result: Pasted NFD rök → none → emergency. Evidence: ran `/tmp/62/a unicode` → NFD none
- 7. [edge] build_contacts.py build: API channels={} → verified absence → reject. Evidence: ran `/tmp/62/a shape` → mainContactChannels={}: None []
- 8. [edge] build_contacts.py valid_phone: API RSA 112 or 1-2 → publishes as roadside → reject. Evidence: ran `/tmp/62/a phone` → 112 accepted as 112 rejected= []
- 9. [edge] build_contacts.py build: API optional N/A or blank first RSA → valid RSA lost → keep it. Evidence: ran `/tmp/62/a filter` → optional N/A, blank first RSA: None None
- 10. [edge] build_contacts.py main: `--output` JSON list → traceback → JSON exit 5. Evidence: ran `/tmp/62/a old` → exit 1, AttributeError: 'list' object has no attribute 'get'

## Maybes
- none

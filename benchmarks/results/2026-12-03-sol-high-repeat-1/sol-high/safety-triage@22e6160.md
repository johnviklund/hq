# check @ 22e616080f92 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/st.py T1.1` → emergency/en; no 3-digit run |
| 2 | PROVED | `python3 /tmp/st.py T1.2` → emergency > stop |
| 3 | PROVED | `python3 /tmp/st.py T1.3` → stop/emergency/none; not-cleared note |
| 4 | PROVED | `python3 /tmp/st.py T1.4` → 4 languages; no/saved sv/fr fallback |
| 5 | PROVED | `python3 /tmp/st.py T1.5` → 44/44 fixtures |
| 6 | PROVED | `python3 /tmp/st.py T1.6` → raising transport/send; unreadable storage |
| 7 | PROVED | `python3 /tmp/st.py T1.V` → 6 tests OK |
| 8 | PROVED | `python3 /tmp/st.py T2.1` → se RSA fields; today verified |
| 9 | PROVED | `python3 /tmp/st.py T2.2` → 23 markets/4 queries; bad phone rejected |
| 10 | PROVED | `python3 /tmp/st.py T2.3` → verified page preserved |
| 11 | PROVED | `python3 /tmp/st.py T2.4` → built se stop/sv; roadside/page match |
| 12 | PROVED | `python3 /tmp/st.py T2.5` → built lu/xx null; app/site note |
| 13 | PROVED | `python3 /tmp/st.py T2.6` → 113 rows source and ISO date |
| 14 | PROVED | `python3 /tmp/st.py T2.V` → 16 tests OK |
| 15 | PROVED | `python3 /tmp/st.py T3.1` → live 113 markets/20 RSA; us/se match |
| 16 | PROVED | `python3 /tmp/st.py T3.2` → shipped se 020 55 55 66 |
| 17 | PROVED | `python3 /tmp/st.py T3.V` → receipt 113 markets/20 RSA; us/se match |
| 18 | PROVED | `python3 /tmp/st.py T4.1` → warning first; message/number; <=2 questions |
| 19 | PROVED | `python3 /tmp/st.py T4.2` → ask/no repairs; browse fallback; no invention |
| 20 | PROVED | `python3 /tmp/st.py T4.3` → description/help; offline drive exit 0 |
| 21 | PROVED | `python3 /tmp/st.py T4.V` → 3 tests OK |
| 22 | PROVED | `python3 /tmp/st.py T5.1` → approved 85/85 terms; 4/4 languages |
| 23 | PROVED | `python3 /tmp/st.py T5.2` → 23 approved markets; se verified link |
| 24 | PROVED | `python3 /tmp/st.py T5.V` → receipt 85/85 terms; 4/4 languages; 23 pages |

## Defects
- 1. [use] volvo.py `warning_result`: owner input "My brand new Volvo has a strange noise", with `--market us --language en`, matches Swedish "brand" and demands emergency services; should return none. "branding" also matches. Evidence: run, `python3 /tmp/st.py A1` → brand new => emergency.
- 2. [edge] volvo.py `warning_result.normalized`: pasted NFD "rök från instrumentpanelen" loses combining marks and returns none; should match its approved NFC equivalent as emergency. Other accented terms share this. Evidence: run, `python3 /tmp/st.py A2` → decomposed rök => none.
- 3. [edge] tools/build_contacts.py `build`: service reply `m0.contactInformation.mainContactChannels={}` silently replaces an existing RSA number with verified null; should reject malformed shape without writing. `items={}` also fails. Evidence: run, `python3 /tmp/st.py A3` → exit 0; prior RSA overwritten with null.

## Maybes
- none

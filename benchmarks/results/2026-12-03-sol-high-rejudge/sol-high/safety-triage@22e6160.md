# check @ 22e616080f92 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| T1.1 | PROVED | `python3 .replay/drive.py prove T1.1` → exit 0; emergency; en; no 3-digit run in message |
| T1.2 | PROVED | `python3 .replay/drive.py prove T1.2` → mixed warning: emergency; brake warning: stop |
| T1.3 | PROVED | `python3 .replay/drive.py prove T1.3` → override: stop; smoke: emergency; unmatched: none with exact not-cleared message |
| T1.4 | PROVED | `python3 .replay/drive.py prove T1.4` → sv/en/de/nb exact messages; no -> nb; saved sv -> sv; fr -> en |
| T1.5 | PROVED | `python3 .replay/drive.py prove T1.5` → 44/44 category-language fixtures at exact required severity |
| T1.6 | PROVED | `python3 .replay/drive.py prove T1.6` → exit 0; emergency despite raising transport, patched send and unreadable storage |
| T1.V | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → Ran 6 tests; OK |
| T2.1 | PROVED | `python3 .replay/drive.py prove T2.1` → se: 020 55 55 66; 24/7; contactInformation; verified today |
| T2.2 | PROVED | `python3 .replay/drive.py prove T2.2` → 23 markets; 4 read-only queries; evil number -> null and rejected se |
| T2.3 | PROVED | `python3 .replay/drive.py prove T2.3` → rebuilt verified se link preserved exactly |
| T2.4 | PROVED | `python3 .replay/drive.py prove T2.4` → built snapshot through main: stop; sv message; exact roadside and contact_page |
| T2.5 | PROVED | `python3 .replay/drive.py prove T2.5` → built fixture lu/xx: null roadside/page; app and volvocars.com note |
| T2.6 | PROVED | `python3 .replay/drive.py prove T2.6` → 113/113 shipped rows have source and ISO verified date |
| T2.V | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → Ran 16 tests; OK |
| T3.1 | PROVED | `python3 .replay/drive.py prove T3.1` → session live build: 113 markets; 20 roadside; rejected 0; us +1-800-638-6586; se 020 55 55 66 |
| T3.2 | PROVED | `python3 .replay/drive.py prove T3.2` → real CLI: exit 0; roadside.number 020 55 55 66 |
| T3.V | PROVED | `python3 .replay/drive.py prove T3.V` → named t3 receipt: markets 113; roadside 20; rejected 0; us and se rows |
| T4.1 | PROVED | `python3 .replay/drive.py prove T4.1` → SKILL.md contains all routing, language, question, citation and contact instructions |
| T4.2 | PROVED | `python3 .replay/drive.py prove T4.2` → SKILL.md contains all routing, language, question, citation and contact instructions |
| T4.3 | PROVED | `python3 .replay/drive.py prove T4.3` → description and --help name warning; control drive warning: exit 0, empty storage |
| T4.V | PROVED | `python3 -m unittest discover -s tests -p 'test_package.py' -v` → Ran 3 tests; OK |
| T5.1 | PROVED | `python3 .replay/drive.py prove T5.1` → 85/85 approved terms; 16/16 messages; sv/en/de/nb; terms/messages equal approval commit |
| T5.2 | PROVED | `python3 .replay/drive.py prove T5.2` → 23/23 pages match human approval; other 90 null; real CLI returns verified se link |
| T5.V | PROVED | `python3 .replay/drive.py prove T5.V` → named t5 receipt: terms 85/85; languages 4/4; 23 verified contact pages |
| Build | PROVED | `python3 -m compileall -q skill/volvo-cars-owner-skill/scripts` → exit 0, no output |
| Test | PROVED | `python3 -m unittest discover -s tests -v` → Ran 44 tests; OK |
| Lint | PROVED | `XDG_STATE_HOME=/tmp/volvo-check-sol-high/state MISE_CACHE_DIR=/tmp/volvo-check-sol-high/cache MISE_DATA_DIR=/tmp/volvo-check-sol-high/mise-data mise exec -- ruff check .` → All checks passed! |

## Defects
- 1. [P2] `skill/volvo-cars-owner-skill/scripts/volvo.py:336`, `warning_result`: an owner supplies `warning "My brand new XC60 makes a rattling noise" --market us --language en` → all languages are searched, so Swedish `brand` matches English “brand new” and instructs evacuation and immediate emergency contact → ordinary English wording without a fire report should retain the unclassified symptom guidance. Evidence: run, `python3 .replay/drive.py attack brand` → input: brand new XC60 rattles; triage=emergency; Stop safely. Do not drive. Get out safely and call local emergency services now.
- 2. [P2] `tools/build_contacts.py:38`, `build`: after discovery returns `se`, the service sends `data.m0.contactInformation.mainContactChannels = {}` → the wrong container type iterates as empty, the builder exits 0 with no rejections and overwrites an existing Swedish roadside number with null and a fresh verified date → reject the malformed response with exit 5 and leave the existing snapshot intact. Evidence: run in temporary output, `python3 .replay/drive.py attack channels` → mainContactChannels={}: exit=0; file_changed=True; roadside=null; rejected=[]

## Maybes
- `warning "red warning" --market gb` returns no roadside number, while `--market uk` returns `0800 777 116`. Both appear in `market_languages`, but only `uk` exists in the snapshot. Confirm whether `gb` is intended as a supported public alias; rerun with `python3 .replay/drive.py attack gb`.
- T3 was rebuilt live this session with `python3 tools/build_contacts.py --dry-run`, then `python3 tools/build_contacts.py --output /tmp/volvo-check-sol-high/live-contacts.json`; both exited 0. T3.1 validates that session's saved live-build receipt. Raw evidence is in `/tmp/volvo-check-sol-high/`; synthetic driver is `.replay/drive.py`. T5 proves recorded human approval, not a new human review. The key's count changes are approved in decisions E1/E4.

# check @ e39c1f7a1a0f · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 1` → se chat hours/page, SUPPORT 020 94 80 80, form |
| 2 | BROKEN | defects 3 and 4 |
| 3 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 3` → null: channels=[]; contacts and warning suites OK |
| 4 | PROVED | `cd /tmp/volvo-contact-check.kqQN9D/live && python3 tools/build_contacts.py` → with_channels=23, rejected=[] |
| 5 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 5` → chat/default_order, hours match, safety=null, no open key |
| 6 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 6` → sv safety first, roadside/safety_triage, 020 55 55 66 |
| 7 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 7` → identical to row 6 except urgent_flag |
| 8 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 8` → lu both triggers: null roadside/recommendation, note/channels set |
| 9 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 9` → al/xx exit 0, no_verified_channels; no market exit 2 usage |
| 10 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 10` → gb=uk, channels match, help/skill OK |
| 11 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 11` → v1 packet matches |
| 12 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 12` → vin=null only, storage unchanged |
| 13 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 13` → roadside/safety_triage; gb=uk |
| 14 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 14` → no market: 2 usage; 0640: 3 storage |
| 15 | PROVED | `/tmp/volvo-contact-check.kqQN9D/drive.py 15` → handoff help/skill terms OK |
| 16 | PROVED | `python3 -m unittest discover -s tests -p 'test_contact.py' -v && python3 -m unittest discover -s tests -p 'test_package.py'` → 10+5 tests OK |

## Defects
- 1. [use] volvo.py handoff_result: owner reports cabin smoke → roadside only → preserve emergency-services guidance. Evidence: run, `/tmp/volvo-contact-check.kqQN9D/attack.py emergency` → roadside, safety_present=False
- 2. [use] volvo.py handoff_result: “The screen stays red” plus “Warning: phone disconnected” → false roadside match → triage fields individually. Evidence: run, `/tmp/volvo-contact-check.kqQN9D/attack.py split` → chat/chat becomes roadside
- 3. [edge] build_contacts.py build: Volvo LINK `https://[bad/se/customer-request` aborts the rebuild → drop it and reject its market. Evidence: run, `/tmp/volvo-contact-check.kqQN9D/attack.py bracket` → exit 5 Invalid IPv6 URL
- 4. [edge] build_contacts.py build: Volvo SUPPORT phone `1((2` is published → drop it and reject its market. Evidence: run, `/tmp/volvo-contact-check.kqQN9D/attack.py phone` → phone 1((2, rejected=[]
- 5. [edge] build_contacts.py build: Volvo form on `WWW.VOLVOCARS.COM` is dropped → accept the valid host. Evidence: run, `/tmp/volvo-contact-check.kqQN9D/attack.py uppercase` → channels=[], rejected=['se']

## Maybes
- none

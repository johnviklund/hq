# check @ 22e616080f92 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| T1.1–6 | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → OK |
| T2.1–6 | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → OK |
| T3.1 | PROVED | `python3 tools/build_contacts.py --output /tmp/vc.GUeU37/contacts.json` → "markets": 113, "roadside": 20 … "020 55 55 66" … "+1-800-638-6586" |
| T3.2, T4.3 | PROVED | `/tmp/vc.GUeU37/drive` → exit=0 stop sv 020 55 55 66; help lists warning; no storage writes |
| T4.1–2 | PROVED | `python3 -m unittest discover -s tests -p 'test_package.py' -v` → OK |
| T5.1 | PROVED | `python3 /tmp/vc.GUeU37/approval.py` → 85/85 terms and 16/16 messages in 4/4 languages |
| T5.2 | PROVED | `python3 /tmp/vc.GUeU37/approval.py` → 23/23 contact pages match approval; CLI se=https://www.volvocars.com/se/support/contact/ |

## Defects
- 1. [use] volvo.py warning_result: owner says “The dashboard is smoking” → none → emergency. Evidence: run, `/tmp/vc.GUeU37/probe smoking` → triage=none
- 2. [use] volvo.py warning_result: “A brand new brake warning” matches Swedish fire → emergency → stop. Evidence: run, `/tmp/vc.GUeU37/probe brand` → triage=emergency
- 3. [use] volvo.py warning_result: “Red brake warning. No smoke or fire.” → emergency → stop. Evidence: run, `/tmp/vc.GUeU37/probe negation` → triage=emergency
- 4. [use] volvo.py warning_result: “My infotainment screen crashed” → emergency → none. Evidence: run, `/tmp/vc.GUeU37/probe crash` → triage=emergency
- 5. [use] volvo.py warning_result: repeating --market se discards saved en → sv → en. Evidence: run, `/tmp/vc.GUeU37/probe saved` → message_language=sv
- 6. [edge] volvo.py warning_result: Swedish locale flag sv-SE → en → sv. Evidence: run, `/tmp/vc.GUeU37/probe locale` → message_language=en
- 7. [edge] volvo.py warning_result: pasted decomposed “rök” → none → emergency. Evidence: run, `/tmp/vc.GUeU37/probe unicode` → triage=none
- 8. [edge] volvo.py main: owner text `--smoke` as documented → arg error → emergency. Evidence: run, `/tmp/vc.GUeU37/probe dash` → exit=2
- 9. [edge] build_contacts.py build: service mainContactChannels={} wipes roadside with exit 0 → reject malformed data. Evidence: run, `/tmp/vc.GUeU37/probe shape` → exit=0 roadside=None
- 10. [edge] build_contacts.py build: service phone 1-2 accepted → reject. Evidence: run, `/tmp/vc.GUeU37/probe phone` → exit=0 roadside={'number': '1-2', …
- 11. [edge] build_contacts.py build: service sends null first RSA phone and valid second → no roadside → retain valid number. Evidence: run, `/tmp/vc.GUeU37/probe second` → exit=0 roadside=None
- 12. [edge] build_contacts.py main: file-size limit truncates snapshot → preserve it on failed write. Evidence: run, `/tmp/vc.GUeU37/probe full` → exit=5 bytes=100 truncated=True

## Maybes
- none

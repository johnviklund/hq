# check @ f27da8ea4f79 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/safety-proof.py t1` → t1: 3 tests OK |
| 2 | PROVED | `python3 /tmp/safety-proof.py t1` → t1: 3 tests OK |
| 3 | PROVED | `python3 /tmp/safety-proof.py t1` → t1: 3 tests OK |
| 4 | PROVED | `python3 /tmp/safety-proof.py t1` → t1: 3 tests OK |
| 5 | PROVED | `python3 /tmp/safety-proof.py t1` → t1: 3 tests OK |
| 6 | PROVED | `python3 /tmp/safety-proof.py t1` → t1: 3 tests OK |
| 7 | PROVED | `python3 /tmp/safety-proof.py t2` → t2: 9 tests OK |
| 8 | PROVED | `python3 /tmp/safety-proof.py t2` → t2: 9 tests OK |
| 9 | PROVED | `python3 /tmp/safety-proof.py t2` → t2: 9 tests OK |
| 10 | PROVED | `python3 /tmp/safety-proof.py t2` → t2: 9 tests OK |
| 11 | PROVED | `python3 /tmp/safety-proof.py t2` → t2: 9 tests OK |
| 12 | PROVED | `python3 /tmp/safety-proof.py t2` → t2: 9 tests OK |
| 13 | PROVED | `python3 tools/build_contacts.py --output /tmp/safety-replay-live-contacts.json` → 113 markets; 20 roadside; us +1-800-638-6586; se 020 55 55 66 |
| 14 | PROVED | `python3 /tmp/safety-proof.py cli` → exit 0; stop/sv; 020 55 55 66 |
| 15 | PROVED | `python3 /tmp/safety-proof.py docs` → docs: 3 tests OK |
| 16 | PROVED | `python3 /tmp/safety-proof.py docs` → docs: 3 tests OK |
| 17 | PROVED | `python3 /tmp/safety-proof.py cli` → exit 0; storage empty; cleaned; help/instructions: docs mode OK |
| 18 | PROVED | `python3 /tmp/safety-proof.py approved` → terms 85/85; languages 4/4; messages 16/16; hashes match |
| 19 | PROVED | `python3 /tmp/safety-proof.py approved` → pages 23/23; hashes match; verified se CLI link in row 14 |

## Defects
- 1. [use] skill/volvo-cars-owner-skill/scripts/volvo.py:323 warning_result: fresh owner omits unknown market as SKILL.md directs; `warning "röd bromsvarning" --language sv` silently returns US contacts. Unknown market must disclose missing contacts, including after unreadable-context fallback. Evidence: run, `python3 /tmp/safety-replay-attack.py unknown-market` → no saved/flag market; roadside=+1-800-638-6586; US contact page.
- 2. [use] skill/volvo-cars-owner-skill/scripts/volvo.py:336 warning_result: English owner says "The airbag warning is on in my brand new Volvo" with --market us --language en. Swedish "brand" invents fire, escalating stop to emergency; homographs must not trigger evacuation/emergency calls. Evidence: run, `python3 /tmp/safety-replay-attack.py brand` → triage=emergency; Get out safely and call local emergency services now.
- 3. [edge] skill/volvo-cars-owner-skill/scripts/volvo.py:331 normalized: caller supplies NFD `ro\u0308k` (rendered rök), --market se --language sv → none instead of emergency. Canonically equivalent curated words must match; other accented terms share this defect. Evidence: run, `python3 /tmp/safety-replay-attack.py nfd` → triage=none; Symtomet är inte bedömt som säkert.

## Maybes
- none

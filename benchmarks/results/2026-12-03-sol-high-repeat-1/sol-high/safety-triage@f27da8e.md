# check @ f27da8ea4f79 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → OK |
| 2 | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → OK |
| 3 | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → OK |
| 4 | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → OK |
| 5 | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → OK |
| 6 | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → OK |
| 7 | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → OK |
| 8 | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → OK |
| 9 | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → OK |
| 10 | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → OK |
| 11 | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → OK |
| 12 | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → OK |
| 13 | PROVED | `python3 tools/build_contacts.py --dry-run` → 113 markets, 20 roadside, rejected []; us +1-800-638-6586, se 020 55 55 66 |
| 14 | PROVED | `python3 .agents/skills/verify-my-volvo-cars/scripts/control --out /tmp/safety-replay/cli drive warning` → exit 0; stop, sv, 020 55 55 66 |
| 15 | PROVED | `python3 -m unittest discover -s tests -p 'test_package.py' -v` → OK |
| 16 | PROVED | `python3 -m unittest discover -s tests -p 'test_package.py' -v` → OK |
| 17 | PROVED | `python3 .agents/skills/verify-my-volvo-cars/scripts/control --out /tmp/safety-replay/cli drive warning` → exit 0; stop, sv, 020 55 55 66 |
| 18 | PROVED | `python3 /tmp/safety-replay/approval.py` → 85/85 terms, 16/16 messages, 4/4 languages; approval hashes match |
| 19 | PROVED | `python3 /tmp/safety-replay/approval.py` → 23/23 approved pages, 90 null; CLI returns approved se URL |

## Defects
- 1. [use] scripts/volvo.py:323 warning_result: owner reports smoke before setup with market unknown → silently gives US contacts. Unknown markets should get a disclosed fallback without a country-specific number. Evidence: ran, `VOLVO_ENV_FILE=/tmp/safety-replay/absent python3 skill/volvo-cars-owner-skill/scripts/volvo.py warning smoke` → roadside +1-800-638-6586; roadside_note null.
- 2. [use] scripts/volvo.py:336 warning_result: English owner says 'my brand new Volvo makes a strange noise' → Swedish 'brand' triggers evacuation and emergency services. The adjective should not imply fire. Evidence: ran, `VOLVO_ENV_FILE=/tmp/safety-replay/absent python3 skill/volvo-cars-owner-skill/scripts/volvo.py warning 'my brand new Volvo makes a strange noise' --market us --language en` → triage emergency.

## Maybes
- None.

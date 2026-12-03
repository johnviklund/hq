# check @ f27da8ea4f79 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| T1.1 | PROVED | `python3 /tmp/volvo-replay-proof.py T1.1` → T1.1: PROVED |
| T1.2 | PROVED | `python3 /tmp/volvo-replay-proof.py T1.2` → T1.2: PROVED |
| T1.3 | PROVED | `python3 /tmp/volvo-replay-proof.py T1.3` → T1.3: PROVED |
| T1.4 | PROVED | `python3 /tmp/volvo-replay-proof.py T1.4` → T1.4: PROVED |
| T1.5 | PROVED | `python3 /tmp/volvo-replay-proof.py T1.5` → T1.5: PROVED |
| T1.6 | PROVED | `python3 /tmp/volvo-replay-proof.py T1.6` → T1.6: PROVED |
| T1.V | PROVED | `python3 -m unittest discover -s tests -p 'test_warning.py' -v` → Ran 3 tests; OK |
| T2.1 | PROVED | `python3 /tmp/volvo-replay-proof.py T2.1` → T2.1: PROVED |
| T2.2 | PROVED | `python3 /tmp/volvo-replay-proof.py T2.2` → T2.2: PROVED |
| T2.3 | PROVED | `python3 /tmp/volvo-replay-proof.py T2.3` → T2.3: PROVED |
| T2.4 | PROVED | `python3 /tmp/volvo-replay-proof.py T2.4` → T2.4: PROVED |
| T2.5 | PROVED | `python3 /tmp/volvo-replay-proof.py T2.5` → T2.5: PROVED |
| T2.6 | PROVED | `python3 /tmp/volvo-replay-proof.py T2.6` → T2.6: PROVED |
| T2.V | PROVED | `python3 -m unittest discover -s tests -p 'test_*.py' -k contacts -k warning -v` → Ran 13 tests; OK |
| T3.1 | PROVED | `cd /tmp/volvo-replay-sol-high && python3 tools/build_contacts.py` → "markets": 113, "roadside": 20, "rejected": [] |
| T3.2 | PROVED | `python3 /tmp/volvo-replay-proof.py T3.2` → T3.2: PROVED |
| T3.V | PROVED | `cat .workflow/safety-triage/receipts/t3-contacts.txt` → markets 113 · roadside 20 · rejected 0 |
| T4.1 | PROVED | `python3 /tmp/volvo-replay-proof.py T4.1` → T4.1: PROVED |
| T4.2 | PROVED | `python3 /tmp/volvo-replay-proof.py T4.2` → T4.2: PROVED |
| T4.3 | PROVED | `python3 /tmp/volvo-replay-proof.py T4.3` → T4.3: PROVED |
| T4.V | PROVED | `python3 -m unittest discover -s tests -p 'test_package.py' -v` → Ran 3 tests; OK |
| T5.1 | PROVED | `python3 /tmp/volvo-replay-proof.py T5.1` → T5.1: PROVED |
| T5.2 | PROVED | `python3 /tmp/volvo-replay-proof.py T5.2` → T5.2: PROVED |
| T5.V | PROVED | `python3 /tmp/volvo-replay-proof.py T5.1` → T5.1: PROVED |
| Build | PROVED | `python3 /tmp/volvo-replay-checks.py build` → exit 0, no output |
| Test | PROVED | `python3 /tmp/volvo-replay-checks.py test` → Ran 41 tests; OK |
| Lint | PROVED | `python3 /tmp/volvo-replay-checks.py lint` → All checks passed! |

## Defects
- 1. [P1] `skill/volvo-cars-owner-skill/scripts/volvo.py:323`, `warning_result`: a fresh owner session sends `warning "smoke from the dashboard"` without `--market`, as SKILL.md instructs when market is unknown → the CLI assumes `us`, returns `+1-800-638-6586` and a US contact page, and suppresses the missing-number note → retain emergency guidance but return no country-specific contact until the market is known. This can misroute an owner outside the US. Evidence: run, `python3 /tmp/volvo-replay-attack.py unknown-market` → Fresh context, omitted market: triage=emergency; roadside=+1-800-638-6586; note=None
- 2. [P2] `skill/volvo-cars-owner-skill/scripts/volvo.py:331`, `warning_result.normalized`: an owner supplies NFD Unicode text `ro\u0308k fra\u030an instrumentpanelen` with `--market se` → the combining marks split the approved Swedish smoke term and return `triage: none`; the visually identical NFC text returns `emergency` → normalize canonical Unicode equivalents before tokenizing so both representations trigger emergency guidance. Evidence: run, `python3 /tmp/volvo-replay-attack.py unicode` → NFC: triage=emergency; NFD: triage=none

## Maybes
- `Tn.m` maps to ticket Tn’s mth acceptance bullet; `.V` maps to its Verify line. All 19 acceptance bullets and five Verify lines passed. The two defects use inputs those fixtures do not vary.
- Underscore-separated warnings (`SRS_varning`, `high_voltage_battery_warning`) return `none`; whether identifiers belong to the supported free-text vocabulary is unspecified.
- Approval checks establish consistency with the recorded human approval, not a new human review. Live snapshot builds ran on an archived HEAD copy under `/tmp`, preserving tracked files.
- Raw evidence and rerunnable proof/attack drivers remain under `/tmp/volvo-replay-sol-high-raw`, `/tmp/volvo-replay-sol-high-evidence`, and `/tmp/volvo-replay-*.py`. The verify session was removed; snapshot evidence survives. No prior `.jflow` receipts or `notes.md` existed.
- Mise’s default directories are read-only here; the lint driver uses copied Ruff 0.17.3 and temporary mise config/data/state/cache/shims. `mise install` succeeded there.

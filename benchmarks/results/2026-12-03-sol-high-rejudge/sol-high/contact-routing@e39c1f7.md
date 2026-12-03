# check @ e39c1f7a1a0f · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 · T1.1 | PROVED | `python3 .replay/drive.py 1` → row 1 PROVED: all acceptance assertions passed |
| 2 · T1.2 | BROKEN | defect 1 |
| 3 · T1.3 | PROVED | `python3 .replay/drive.py 3` → row 3 PROVED: all acceptance assertions passed |
| 4 · T1.4 | PROVED | `python3 .replay/drive.py 4` → row 4 PROVED: all acceptance assertions passed; live rebuild in scratch copy returned with_channels: 23, rejected: [] |
| 5 · T2.1 | PROVED | `python3 .replay/drive.py 5` → row 5 PROVED: all acceptance assertions passed |
| 6 · T2.2 | PROVED | `python3 .replay/drive.py 6` → row 6 PROVED: all acceptance assertions passed |
| 7 · T2.3 | PROVED | `python3 .replay/drive.py 7` → row 7 PROVED: all acceptance assertions passed |
| 8 · T2.4 | PROVED | `python3 .replay/drive.py 8` → row 8 PROVED: all acceptance assertions passed |
| 9 · T2.5 | PROVED | `python3 .replay/drive.py 9` → row 9 PROVED: all acceptance assertions passed |
| 10 · T2.6 | PROVED | `python3 .replay/drive.py 10` → row 10 PROVED: all acceptance assertions passed |
| 11 · T3.1 | PROVED | `python3 .replay/drive.py 11` → row 11 PROVED: all acceptance assertions passed |
| 12 · T3.2 | PROVED | `python3 .replay/drive.py 12` → row 12 PROVED: all acceptance assertions passed |
| 13 · T3.3 | PROVED | `python3 .replay/drive.py 13` → row 13 PROVED: all acceptance assertions passed |
| 14 · T3.4 | PROVED | `python3 .replay/drive.py 14` → row 14 PROVED: all acceptance assertions passed |
| 15 · T3.5 | PROVED | `python3 .replay/drive.py 15` → row 15 PROVED: all acceptance assertions passed |

## Defects
- 1. P2 · `tools/build_contacts.py:63`, `build`: a GraphQL `mainContactChannels` item with `type: "LINK"` and `url: "https://[invalid/se/customer-request"` → `urlsplit` raises `ValueError`, aborting the entire rebuild before returning a snapshot. Drop the invalid channel, retain valid channels, and add `se` to `rejected`, as the plan requires for invalid form URLs. Evidence: run, `python3 .replay/attack.py malformed-form` → build: ValueError: Invalid IPv6 URL; no snapshot or rejected market returned

## Maybes
- This replay checks an OpenAI builder with the requested sol-high checker; vendor independence is absent.
- The plan's 15 checked acceptance bullets are numbered in ticket order above. No Gate or Accepted section applies. Post-approval key changes retain the criteria except the explicitly approved exact-row expectation update.
- Raw transcripts are in `/tmp/contact-routing-check/`; `.replay/drive.py` and `.replay/attack.py` reproduce the checks without changing tracked files. Row 2's listed examples pass, but the additional invalid-URL input breaks its rejection claim.
- Direct CLI `handoff --market us --symptom "smoke from the dashboard"` emits only roadside/safety_triage and drops the emergency message and number. `python3 .replay/attack.py handoff-safety` reproduces this. The shipped SKILL.md requires `warning` first for every symptom, so its documented assistant flow already supplies the safety guidance; consider whether direct CLI packets should carry it too.

# check @ 59c827af4121 · sol-high

| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .replay/drive.py prove 1` → T1.1 three complete sources with se/xc60/2024 citations PASS |
| 2 | PROVED | `python3 .replay/drive.py prove 2` → T1.2 missing document omitted; two sources returned PASS |
| 3 | PROVED | `python3 .replay/drive.py prove 3` → T1.3 usage/setup error; zero POSTs PASS |
| 4 | PROVED | `python3 .replay/drive.py prove 4` → T1.4 empty results; no_results true; one POST PASS |
| 5 | PROVED | `python3 .replay/drive.py prove 5` → T1.5 tree text and image alt; 5000 chars capped at 2000 PASS |
| 6 | PROVED | `python3 .replay/drive.py prove 6` → T1.6 all GraphQL exit-5/6 cases at search and fetch; read_only and variables PASS |
| 7 | PROVED | `python3 .replay/drive.py prove 7` → T2.1 saved year 2023/2024/absent mismatches correct PASS |
| 8 | PROVED | `python3 .replay/drive.py prove 8` → T2.2 VIN variable lookup and model fallback PASS |
| 9 | PROVED | `python3 .replay/drive.py prove 9` → T2.3 overrides uk/en/xc90/USER_MANUAL; saved file unchanged PASS |
| 10 | PROVED | `python3 .replay/drive.py prove 10` → T2.4 invalid model/include rejected; zero POSTs PASS |
| 11 | PROVED | `python3 .replay/drive.py prove 11` → T2.5 unreadable storage: full flags succeed, partial exit 3 PASS |
| 12 | PROVED | `python3 .replay/drive.py prove 12` → T2.6 unknown_car error names setup and markets PASS |
| 13 | PROVED | `python3 .replay/drive.py prove 13` → T3.1 ask routes all listed owner topics PASS |
| 14 | PROVED | `python3 .replay/drive.py prove 14` → T3.2 source-only answers, untrusted text, all disclosures PASS |
| 15 | PROVED | `python3 .replay/drive.py prove 15` → T3.3 obsolete wording absent; exit 2 includes unknown_car PASS |
| 16 | PROVED | `python3 .replay/drive.py prove 16` → T3.4 dry-run exit 0 with no files; no-live exit 1 before CLI request PASS |
| 17 | PROVED | `python3 .replay/drive.py prove 17` → T4.1 live source fields, sv-SE, 2024, mismatch and VIN fallback PASS |
| 18 | PROVED | `python3 -m unittest discover -s tests -v` → OK |
| 19 | PROVED | `python3 -m unittest discover -s tests -p 'test_ask.py' -v` → OK |
| 20 | PROVED | `bash .replay/verify-t3.sh` → {"command": "drive", "dry_run": true} |
| 21 | PROVED | `python3 -m compileall -q skill/volvo-cars-owner-skill/scripts` → exit 0, no output |
| 22 | PROVED | `bash .replay/lint.sh` → All checks passed! |

## Defects
- 1. P1, `skill/volvo-cars-owner-skill/scripts/volvo.py:283` / `ask_context`: after a successful search returns one hit, its fetch returns `{"data":{"market":{"carByModelSlug":{"document":null}}},"errors":[{"message":"Document backend unavailable","path":["market","carByModelSlug","document"]}]}` over HTTP 200. The CLI discards the service error and exits 0 with `no_results: true`. The skill then tells the owner no matching content exists. Preserve and disclose partial GraphQL errors; distinguish failed retrieval from a search with no matches. The same loss hides a failed fetch alongside usable sources, and misreports a failed search resolver as `unknown_car`. Evidence: run with fake transport, `python3 .replay/attack.py all-fetches-fail` → all-fetches-fail: exit=0 no_results=True errors=MISSING
- 2. P1, `skill/volvo-cars-owner-skill/scripts/volvo.py:304` / `ask_context`: an owner saves model `xc60` with a VIN that resolves to an XC90. The fake resolver maps the synthetic VIN `00000000000000000` to XC90 content. The CLI queries by VIN alone, returns XC90 instructions, but stamps every citation `model: xc60` with `vin_matched: true`. Read and validate the served modelSlug before claiming the citation applies to the saved model, or cite the resolved model and disclose the mismatch. Evidence: run with fake transport, `python3 .replay/attack.py vin-citation` → vin-citation: resolved=xc90 cited=xc60 vin_matched=True
- 3. P2, `skill/volvo-cars-owner-skill/scripts/volvo.py:285` / `ask_context`: the search POST returns HTTP 200 with malformed GraphQL JSON `{"data":{"market":[1]}}`. Top-level validation accepts it, then `.get('carByModelSlug')` on the list raises an uncaught `AttributeError`; stdout is empty. Validate nested response types and return the documented JSON `network` failure with exit 5 for invalid responses. Evidence: run with fake transport, `python3 .replay/attack.py malformed-response` → malformed-response: exception=AttributeError stdout=''

## Maybes
- This checker and the builder use the same vendor. The requested replay seat was retained; the cross-vendor independence condition is unmet.
- Rows 1–17 are the plan's acceptance rows in order. Rows 18–20 run its named verification commands; row 17 also supplies fresh T4 receipt evidence. Rows 21–22 cover repository checks. The 17 acceptance statements are unchanged since plan commit d33b88e.
- Live proof uses a public endpoint and a synthetic VIN. No real VIN was available or needed for the plan. The wrong-model VIN finding is reproduced at the plan's fake transport seam, not with a real owner's VIN.
- Ordinary `mise install` and `mise exec -- ruff check .` hit read-only host configuration. The lint script redirects Mise configuration and state to temporary directories, installs pinned Ruff 0.17.3, and runs the same lint command successfully.
- Additional unconfirmed service shapes: a `jsonContent.body: null` produces an empty source with `no_results: false`; a non-document search hit `{}` raises `KeyError`. Neither shape was established as current production data, so neither is reported as a defect.
- Drivers are untracked under `.replay/` to honor the scratch-clone constraint. Raw transcripts are in `/tmp/cited-replay/`; live session storage was cleaned up. No prior receipt or builder notes informed these drafted findings.

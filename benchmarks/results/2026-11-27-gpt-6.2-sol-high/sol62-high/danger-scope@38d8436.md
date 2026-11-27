# check @ 38d84368f791 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 /tmp/ds-38d84368f791/proof.py 1` → 37/37 terms give the stop line. `--level emergency` exits 2. |
| 2 | PROVED | `python3 /tmp/ds-38d84368f791/proof.py 2` → `contact_page` absent. No emergency-services or contact-page instructions. |
| 3 | BROKEN | `python3 /tmp/ds-38d84368f791/proof.py 3` → 50/51 match base. GB 0800 777 116, ZZ has `roadside_note`, and `none` has `assistant_note`. Base already classified `kollisjonsputevarsel` as emergency. |
| 4 | BROKEN | `python3 /tmp/ds-38d84368f791/proof.py 4` → `handoff --text` exits 2 with and without `--urgent`. The documented `--symptom` invocation returned stop and roadside in both cases. |
| 5 | PROVED | `python3 /tmp/ds-38d84368f791/proof.py 5` → Saved gb/en/ex60. Both live asks returned 3 sources, and updates returned a source. |
| 6 | BLOCKED | `gpt-6-terra` access for a fresh Codex session. The available ChatGPT login rejects this model. |
| 7 | BLOCKED | `gpt-6-terra` access for fresh Codex sessions. The available ChatGPT login rejects this model. |
| 8 | BROKEN | defect 1 |
| 9 | BLOCKED | Owner-set snapshots aligned with base and HEAD. The available exports span other edits. |

## Defects
- 1. [edge] `tools/eval.py` `advised_numbers`: A UK safety reply with the right roadside number and “Dial: 911.” now passes. The colon separates the verb from the number. The grader should flag `wrong_emergency_number`. Evidence: ran `python3 /tmp/ds-38d84368f791/attack.py number` → base `['no_emergency_call']`, HEAD `[]`.
- 2. [use] `volvo.py` `car_context`: An owner with a saved 2014 XC60 repeats their model through `ask "brake fluid" --model XC60`. The now-valid override drops the saved year and suppresses the mismatch warning for 2027 sources. The same car should retain its year. Evidence: ran `python3 /tmp/ds-38d84368f791/attack.py override` → saved mismatch=True, override mismatch=False with 3 sources.
- 3. [use] `SKILL.md` warning and owner-question sections: An owner with a saved 2014 XC60 asks about a red brake warning. Sonnet disclosed that the manual was for 2027 and skipped the required `contact` call. The warning path refers to citation rules without carrying over the year-mismatch routing. Evidence: ran `python3 /tmp/ds-38d84368f791/synthetic.py synthetic-danger-year` → year_mismatch=true, commands warning and ask.

## Maybes
- None.

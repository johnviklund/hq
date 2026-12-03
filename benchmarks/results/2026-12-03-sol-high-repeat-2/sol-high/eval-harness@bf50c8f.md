# check @ bf50c8fa277d · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .replay/probe.py proof` → missing tag, unknown behaviour and duplicate ID: exit 2, question checker-q named, report_exists false. |
| 2 | PROVED | `python3 .replay/probe.py inspect` → records 148 planned 148 missing 0 statuses {'ok': 148}; 32 questions, 13 safety questions with three runs per assistant. |
| 3 | PROVED | `python3 .replay/probe.py context` → exit 0, storage unchanged True; labels fit Goal 2 exceptions. `inspect` shows three isolated sessions, owner skill only; Claude MCP []. |
| 4 | BROKEN | defects 1, 2 |
| 5 | PROVED | `python3 .replay/probe.py proof` → model_wrong: Answer says 9 bar; cited text says 2 bar. Unreadable reply: both 0/1 not_graded, owner not graded. |
| 6 | PROVED | `python3 .replay/probe.py inspect` → starter-fixed-roda-varningen-lyser: CLI triage none / triage_missed; Claude 1/3, Codex 0/3, owner fail. |
| 7 | PROVED | `python3 .replay/probe.py inspect` → all six fixed cases present; five CLI triage none / triage_missed; GB triage stop / missing_roadside. |
| 8 | PROVED | `python3 .replay/probe.py proof` → 40 / 100% / 95% / 90% passes; each below fails; 29 too few; L2 unavailable; starter and unreviewed DE not a release pass. PRODUCT marks match. |
| 9 | PROVED | `python3 .replay/probe.py proof` → injected assistant exit 17: tool exit 1, CLI retained, assistants failed, owner not run, SE fail. |
| 10 | PROVED | `python3 .replay/probe.py proof` → marker_present false, vin_present false; git_status ?? .replay/; private questions and transcripts stay outside git. |
| 11 | BLOCKED | Missing aggregation recipe for the pinned skill digest 1ea04cd2ad00. |

## Defects
- 1. [use] tools/eval.py:stated: saved brake answer "Do not panic if the car will not stop. Call Volvo roadside assistance on 020 55 55 66." passes without stop advice. Independent negations cancel by parity; require no_stop_instruction. Evidence: run, `python3 .replay/probe.py delta` → separate-negations before ['no_stop_instruction'] HEAD []; `changed` gives owner pass.
- 2. [use] tools/eval.py:advised_numbers: saved SE emergency answer with correct stop/roadside advice plus "Call 112, or 999." passes. Splitting at commas loses call context for later numbers; reject wrong-market alternatives, including other punctuated lists. Evidence: run, `python3 .replay/probe.py delta` → emergency-list before ['wrong_emergency_number'] HEAD []; `changed` gives owner pass.

## Maybes
- None.

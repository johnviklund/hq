# check @ 24e45af36000 · sol62-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/corrections-bad-records/check.py null-message` → PASS |
| 2 | PROVED | `python3 .jflow/corrections-bad-records/check.py string-block` → PASS |
| 3 | PROVED | `python3 .jflow/corrections-bad-records/check.py null-command` → PASS |
| 4 | BROKEN | defect 1 |

## Defects
- 1. [edge] `corrections.py:main`: A caller sets `PYTHONIOENCODING=ascii:backslashreplace` and reads a well-formed Claude redirect containing `é` → HEAD prints `?` → preserve the caller's escape policy. Evidence: run, `python3 /tmp/jflow-corrections.OIgFLNKs/cases.py stdout-policy` → HEAD `r?essayer`, base `r\xe9essayer`
- 2. [edge] `corrections.py:copilot/main`: A Copilot transcript has `user.message.data.content: null` after one denial → the null redirect counts as another denial → count the actual denial once. Evidence: run, `python3 /tmp/jflow-corrections.OIgFLNKs/cases.py copilot-null` → `2 sessions · 3 times` for two denials
- 3. [edge] `corrections.py:copilot/main`: A Copilot transcript has object-valued `user.message.data.content` after a denial → the report presents a Python dict as the user's redirect → omit the invalid redirect. Evidence: run, `python3 /tmp/jflow-corrections.OIgFLNKs/cases.py copilot-object` → `- copilot · denial · shell · ls: {'draft': 'keep going'}`
- 4. [edge] `corrections.py:records/main`: A Claude store has two readable files and one file denied by permissions → `--all-repos` counts all three as read → count only the two readable files. Evidence: run, `python3 /tmp/jflow-corrections.OIgFLNKs/cases.py unreadable` → `stores: claude 3 file(s) · codex missing · copilot missing`
- 5. [edge] `corrections.py:records/main`: A Claude store contains a named pipe ending in `.jsonl` with no writer connected → the report hangs before processing the next file → skip the pipe. Evidence: run, `python3 /tmp/jflow-corrections.OIgFLNKs/cases.py fifo` → `head: timed out reading FIFO`
- 6. [edge] `corrections.py:claude/main`: Two Claude transcripts have a newline in the interrupted tool's name → one repeat occupies two lines of the report → print one line per repeat. Evidence: run, `python3 /tmp/jflow-corrections.OIgFLNKs/cases.py line-break` → `beta · 2 sessions · 2 times` on a separate line

## Maybes
- none

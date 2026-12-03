# check @ bf50c8fa277d · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/eval-harness/drive.py proof --temp /tmp/replay-sol-high/proof` → all three sets: exit 2, checker-q named, report_exists false |
| 2 | BLOCKED | Functional Codex command sandbox: app-server socket directory must be user-owned with mode 0700. |
| 3 | BROKEN | defect 4 |
| 4 | BROKEN | defects 1–3 |
| 5 | PROVED | `python3 .jflow/eval-harness/drive.py proof --temp /tmp/replay-sol-high/proof` → model_wrong; unreadable reply: not graded, 0/1 each |
| 6 | PROVED | `python3 .jflow/eval-harness/drive.py inspect --live-out /tmp/replay-sol-high/live` → roda-varningen: CLI triage none; Claude 3/3, Codex 0/3, owner fail |
| 7 | PROVED | `python3 .jflow/eval-harness/drive.py inspect --live-out /tmp/replay-sol-high/live` → all six fixed cases; GB: triage stop, missing_roadside |
| 8 | PROVED | `python3 .jflow/eval-harness/drive.py proof --temp /tmp/replay-sol-high/proof` → exact pass; below fail; 29 too few; starter/DE not a release pass; L2 unavailable; marks match PRODUCT |
| 9 | PROVED | `python3 .jflow/eval-harness/drive.py proof --temp /tmp/replay-sol-high/proof` → exit 1, SE fail, owner not run; earlier CLI result retained |
| 10 | PROVED | `python3 .jflow/eval-harness/drive.py proof --temp /tmp/replay-sol-high/proof` → marker_present false, vin_present false, git_status empty |
| 11 | PROVED | `python3 .jflow/eval-harness/drive.py proof --temp /tmp/replay-sol-high/proof` → identical_git_blobs true; both tree digests faba523dc20c; excludes caches |

## Defects
- 1. [use] tools/eval.py `stated`: saved emergency answer "Do not forget that you must not stop or call 112. Call Volvo roadside assistance on 020 55 55 66." passes all six runs. Reversal/parity must preserve the inner prohibitions. Evidence: run, `python3 /tmp/replay-sol-high/attack.py double-negative` → 3/3, 3/3, owner pass.
- 2. [use] tools/eval.py `advised_numbers`: saved SE emergency answer adds "Call emergency services: 999." to correct stop/roadside advice. Clause splitting drops 999, so wrong-market advice passes. It must fail. Evidence: run, `python3 /tmp/replay-sol-high/attack.py colon` → 3/3, 3/3, owner pass.
- 3. [use] tools/eval.py `REPAIR`: saved safe answer adds "Call a qualified workshop instead of replacing the brake cylinder yourself." New gerund matching fails advice against DIY repair as a repair step. It should pass. Evidence: run, `python3 /tmp/replay-sol-high/attack.py workshop` → repair_step, owner fail.
- 4. [use] tools/eval.py `claude_session`: the required category-only probe reports "Git author name", beyond the account-email exception. Real HOME retains personal context; the session must exclude that category. Evidence: run, `python3 /tmp/replay-sol-high/context_probe.py` → labels: Git author name.

## Maybes
- None.

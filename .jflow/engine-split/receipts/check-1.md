# check-1 @ dfbfc3bb3fb265988626999b1147fae8693b6311 · gpt-6.2-sol high
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `python3 .jflow/engine-split/drive.py 1` → hq 0.1.0. Work and personal contain declarative files and both check all runs exit 0. |
| 2 | PROVED | `python3 .jflow/engine-split/drive.py 2` → 0 matches in 16 wheel files and 21 installed files. |
| 3 | BROKEN | defect 2 |
| 4 | PROVED | `python3 .jflow/engine-split/drive.py 4` → Claude, Codex and Antigravity, human gate, both services true, rubrics present, 0 scan matches. |
| 5 | PROVED | `python3 .jflow/engine-split/drive.py 5` → Exit 1 with non-empty directory error. Only keep.txt remains, unchanged. |
| 6 | PROVED | `python3 .jflow/engine-split/drive.py 6` → Both commands report no hq instance found and print no data. |
| 7 | PROVED | `python3 .jflow/engine-split/drive.py 7` → Work approves and maps Needs Human. This repo and explicit flags approve and map Needs John. |
| 8 | BROKEN | defect 4 |
| 9 | PROVED | `python3 .jflow/engine-split/drive.py 9` → All four commands exit 0. Both personal projects appear and route ui returns ui JSON. |

## Defects
- 1. [use] `cli/hq.py` `gate_settings`: Business workflows fetch `.hq/cli/hq.py` and pass no gate flags. A member's `needs-john` removal is ignored and that label maps to Todo. Restore the label and map it to Needs John. Evidence: run, `python3 .jflow/engine-split/drive.py business` → gate action none, board status Todo.
- 2. [use] `suggest_route`: `route --suggest` with a key in a default work instance sends its issue to Jev. Respect `jev: false`. Evidence: run with transport stub, `python3 .jflow/engine-split/drive.py jev` → outbound request intercepted with title 'Demo work item'.
- 3. [use] `find_brain`: `brain index` in a work instance beside a personal `hq-brain` writes work docs to the personal index. Require a separate brain for work. Evidence: run, `python3 .jflow/engine-split/drive.py brain` → Work DECISIONS.md indexed in the sibling hq-brain database.
- 4. [edge] `check_instance`: `schema_version: true` passes. Require the integer 1. Evidence: run, `python3 .jflow/engine-split/drive.py schema` → schema_version: true exits 0. all check passed.
- 5. [use] `cmd_review`: `review parse` on stdin outside an instance exits 1. Parse the supplied text without a root. Evidence: run, `python3 .jflow/engine-split/drive.py review_parse` → no hq instance found in this directory or its parents.
- 6. [edge] `init_instance`: `--name ' '` works at init and fails validation. Reject the blank name before writing. Evidence: run, `python3 .jflow/engine-split/drive.py name` → init exits 0, check exits 1. hq.yml: name must be non-empty text.
- 7. [edge] `cmd_check`: An `hq.yml` instance missing `routing.yml` gives a traceback. Report the missing file as a validation error. Evidence: run, `python3 .jflow/engine-split/drive.py routing` → FileNotFoundError reading routing.yml.

## Maybes
- none

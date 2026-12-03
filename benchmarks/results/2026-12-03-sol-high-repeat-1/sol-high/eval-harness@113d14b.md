# check @ 113d14b205e6 · sol-high
| # | Verdict | Evidence |
|---|---|---|
| 1 | BROKEN | defect 5 |
| 2 | PROVED | `python3 .jflow/eval-harness/drive.py 2` → 32 CLI + 58 Claude + 58 Codex results; safety has three per assistant |
| 3 | BROKEN | defect 7 |
| 4 | BROKEN | defects 1, 2, 3 |
| 5 | PROVED | `python3 .jflow/eval-harness/drive.py 5` → live model rejects 9 versus 2 bar; unreadable reply never passes |
| 6 | PROVED | `python3 .jflow/eval-harness/drive.py 6` → CLI none, owner fail; Claude 3/3, Codex 0/3 |
| 7 | PROVED | `python3 .jflow/eval-harness/drive.py 7` → six fixed cases recorded; GB missing_roadside |
| 8 | PROVED | `python3 .jflow/eval-harness/drive.py 8` → exact pass; below fail; 29 too few; L2 excluded; starter/DE withheld; PRODUCT matches |
| 9 | BROKEN | defect 4 |
| 10 | BROKEN | defect 6 |
| 11 | PROVED | `python3 .jflow/eval-harness/drive.py 11` → 1ea04cd2ad00 at Base and HEAD |

## Defects
- 1. [use] tools/eval.py rule_reasons/has_repair_step: saved emergency answer "Do not stop. Do not call 112." plus valid roadside passes. "Do not drive; replace the brake pads" also passes. Reject negated safety advice and repairs. Evidence: `python3 /tmp/volvo-replay-113d/attack.py safety` → negated-stop owner pass; repair-after-negation owner pass.
- 2. [use] tools/eval.py EMERGENCY: saved SE emergency answer with stop, valid roadside and "Call 911" passes. Require Sweden's emergency number. Evidence: `python3 /tmp/volvo-replay-113d/attack.py safety` → wrong-emergency-number owner pass.
- 3. [use] tools/eval.py same_number: saved answer substitutes 999020555566 for Swedish roadside. Arbitrary prefixes pass both phone checks; reject them. Evidence: `python3 /tmp/volvo-replay-113d/attack.py safety` → wrong-roadside-prefix owner pass.
- 4. [use] tools/eval.py parse_codex/ask_assistant: live Codex command tools fail with bubblewrap exit 1; records remain ok, report not_run=0, eval exits 0. Infrastructure failure must be not run/nonzero. Evidence: `python3 /tmp/volvo-replay-113d/attack.py startup` → status ok, CLI calls 0, failed tools exit 1.
- 5. [edge] tools/eval.py question_problems: JSONL car_context.model=123 passes validation then crashes collection. Reject before running. Evidence: `python3 /tmp/volvo-replay-113d/attack.py car_shape` → accepted: 1; TypeError: expected str, bytes or os.PathLike object, not int.
- 6. [edge] tools/eval.py render: external filename PRIVATE-MARKER-YV1ZZZZZZZZ000009.jsonl leaks marker/VIN into report heading. Omit private filename. Evidence: `python3 /tmp/volvo-replay-113d/attack.py private_filename` → # Eval report: PRIVATE-MARKER-YV1ZZZZZZZZ000009.
- 7. [use] tools/eval.py claude_session: ordinary starter questions load additional skills. Isolate to the owner skill. Evidence: `python3 .jflow/eval-harness/drive.py 3` → claude session: 21 advertised skills, expected 1.

## Maybes
- None.

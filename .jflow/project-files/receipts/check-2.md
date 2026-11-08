# check-2 @ 2d4f0ef · claude-opus-5-5 high (wrong vendor: the seat is gpt-6.1-sol, builder is also Claude)
| # | Verdict | Evidence |
|---|---|---|
| 1 | PROVED | `uv run hq check projects` → `projects check passed`, exit 0; both files hold goal 1's values field by field |
| 2 | PROVED | `uv run python .jflow/project-files/drive.py` → all five cases exit=1, e.g. `projects/my-volvo-cars/project.yml: seat 'build' needs reason` |
| 3 | PROVED | same drive.py, case `OK: seat with reason and allowed model` → `check projects exit=0`, `projects check passed` |
| 4 | PROVED | same drive.py, case `ALL: missing field` → `check all exit=1`, `projects/my-volvo-cars/project.yml: missing 'owners'` |
| 5 | PROVED | `uv run hq projects` → `my-volvo-cars: johnviklund/my-volvo-cars` and `oma-space-launch: johnviklund/oma-space-launch`, exit 0 |
| 6 | PROVED | `uv run hq projects --repo johnviklund/oma-space-launch` → `oma-space-launch` exit 0; `--repo johnviklund/nope` → `hq: unknown repo 'johnviklund/nope'` exit 1 |
| 7 | PROVED | `git diff --numstat e641bde -- cli/` → `84  2  cli/hq.py`, 82 net |
| 8 | PROVED | `uv run hq check all` → `all check passed` exit 0; `uv run hq route ui` → JSON for `ui`, exit 0 |

## Defects
- none

## Maybes
- The only code change since check-1 removes `test_scores_code_budget` from `tests/test_scores.py`. The other 12 tests there pass. scores-v0 no longer has a test guarding its CLI budget, but its receipt keeps the original proof.
- This check ran on the same vendor as the builder, so it is less independent than the skill asks for.

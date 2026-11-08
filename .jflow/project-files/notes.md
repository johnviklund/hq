# Builder notes

- This fresh builder session uses gpt-6.1-sol at high effort, rather than the configured Opus 5.5 seat.
- Model IDs follow TEAM.md. Grok uses `grok` because routing.yml lets Grok Bot pick its version per task.
- Repo ownership and lookup ignore case, as GitHub repo names do. Lane names accept any string.
- The validator checks the specified field types, including literal booleans, without restricting lane names or effort values.
- Extra cases cover malformed YAML, wrong field types, blank reasons and case variants. These catch parser failures, invalid records and duplicate ownership that the five required bad files do not cover.
- Pre-existing untracked `artifacts/` and `temp.md` belong to the user and stay outside this commit.
- Validation passes all 95 cases in `tests/test_projects.py` and `tests/test_hq.py`, run with cached pytest and PyYAML through `uv run --offline --no-project`.
- Builder checks cover Proof rows 1–6 and 8 through the CLI tests. Row 7 measures 82 net CLI lines against the 120-line bar.
- The human approves both projects' data rules and all three check-1 observations with "option A". No reusable control verb remains in the checker driver.
- Done verification exposes a stale scores-v0 budget test. It counts all CLI additions since that older run's Base, including project-files. Remove this one-time assertion; scores-v0's receipt keeps its original proof, and its completed delta remains 126 net CLI lines against 150.
- Check-1's row 7 contains literal tabs that fail Markdown lint. Replace them with spaces without changing the evidence.
- Full verification now passes 110 tests, Markdown lint, YAML lint and the CLI checks. Link checking finds three existing GitHub 404s already covered by TODO.md; the Cursor links no longer fail.
- Check-2 proves all eight rows with no defect. No code changes after its checked commit, 2d4f0ef.
- Check-2's same-vendor observation misidentifies the builder. The run record names gpt-6.1-sol for build and fix, and claude-opus-5-5 for both checks; the vendor separation is satisfied.
- Final checks pass all 110 tests, Markdown lint, YAML lint, `hq check all` and `hq docs --check`. The three existing GitHub link failures remain tracked in TODO.md.
- The approved observations remain as documented choices. No new follow-up item or reusable control verb remains; the temporary checker driver is removed at done.
- jflow: 4 sessions · 1 fix rounds · 8 rows · 0 accepted · check clean · net code +82 · tests +120 · docs +1

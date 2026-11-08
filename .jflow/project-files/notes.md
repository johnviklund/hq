# Builder notes

- This fresh builder session uses gpt-6.1-sol at high effort, rather than the configured Opus 5.5 seat.
- Model IDs follow TEAM.md. Grok uses `grok` because routing.yml lets Grok Bot pick its version per task.
- Repo ownership and lookup ignore case, as GitHub repo names do. Lane names accept any string.
- The validator checks the specified field types, including literal booleans, without restricting lane names or effort values.
- Extra cases cover malformed YAML, wrong field types, blank reasons and case variants. These catch parser failures, invalid records and duplicate ownership that the five required bad files do not cover.
- Pre-existing untracked `artifacts/` and `temp.md` belong to the user and stay outside this commit.
- Validation passes all 95 cases in `tests/test_projects.py` and `tests/test_hq.py`, run with cached pytest and PyYAML through `uv run --offline --no-project`.
- Builder checks cover Proof rows 1–6 and 8 through the CLI tests. Row 7 measures 82 net CLI lines against the 120-line bar.

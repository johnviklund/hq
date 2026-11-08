# Builder notes

- This fresh builder session uses GPT-6.1 Sol at high effort. The jflow builder seat names Opus 5.5.
  Check therefore belongs to a fresh Opus 5.5 session at high effort.
- The human approved seven finished runs in Proof row 1 with "Option A". The correction has its own spec commit.
- Each run uses its first build and first check records for its seats. A missing build falls back
  to its first fix, live or done record. This gives the older `danger-scope` run its recorded builder.
- Seat totals group finished summaries by those seats. Checker defects per check divides total
  defects by total checks. Clean share counts known first-check results. Both footers count each
  finished run once, even though it contributes to two roles.
- Model keys replace dots with dashes, then display dots between digits. Effort remains a separate key.
- Each proof row has a regression test. Row 4 has two cases for filtered and unfiltered medians.
  Raw build evidence belongs in `/tmp/scores-v0-build`, outside git.
- Existing untracked `artifacts/` and `temp.md` belong to the user and remain untouched.
- The human approved four skipped runs in Proof row 6 with "option A". Its correction has its own spec commit.
  Five is the skipped total across all four repos.
- Builder proof passes for all ten rows. The real-repo driver compares all seven finished summaries,
  checks seat totals, exercises the default list and explicit override, and compares git status and `.hq/` files.
  Fourteen targeted tests pass, including the filtered median, malformed input and existing CLI checks.
- Test dependencies use the repo's existing pytest and PyYAML in an isolated `/tmp/hq-scores-uv-cache` environment.
  Full repo checks and pushing remain for `jflow done`.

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
- Check-1 defect 1 reproduces for CLI arguments and the list file. Resolve repo paths before
  deduplication so trailing slashes, relative paths, home expansion and symlinks count once.
  Both regression cases fail before the fix and pass after it. Sixteen targeted tests pass.
- Check-1 maybes retain existing choices. `--since` uses the recorded date; relative repo paths
  use the current folder. Empty records contribute no metrics. Numeric precision and the shared
  overall median stay as described above and in the spec's per-seat median columns.
- The human confirms the seat table answers the trial question and says, "Yes, keep these choices and finish".
  All ten Proof rows are proved, with no open defect. The checker driver has no reusable control verb.
- Done checks pass: 76 tests, `hq check all`, Markdown lint, YAML lint and the secret scan.
  Markdown lint required separating two existing quotations in the research document.
  Link checking finds seven failures on existing Cursor and GitHub targets present at Base.
  The human approves finishing with those failures. `TODO.md` tracks that follow-up.
- Concurrent commits change roadmap documentation and its page build hint after check-2.
  The scores implementation and tests match the checked commit; the full suite passes again.
  The recorder includes those concurrent commits in its totals.
- The roadmap's daily check will republish its page. This session has no Artifact publishing tool.
- jflow: 6 sessions · 2 fix rounds · 10 rows · 0 accepted · check 1 defects · net code +126 · tests +186 · docs +30

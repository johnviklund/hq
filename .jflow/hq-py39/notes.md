# hq-py39 notes

- Takeover 2026-11-23: the builder session could not be resumed, so a fresh session on the
  builder's model (claude-opus-5-5) took over the branch, spec.md, notes.md and check-1. It
  records its steps with `--session fresh`.
- The code already ran on Python 3.9: `cli/hq.py` uses `from __future__ import annotations`, and
  `cli/roadmap_page.py` imports cleanly on 3.9. The only blocker was `requires-python = ">=3.10"`.
  pyyaml, markdown and pytest 8 all resolve on 3.9, so no dependency changed and no Ask first
  item came up.
- CI: the 3.9 run is two extra steps in the `tests` job, after the current run, guarded by
  `hashFiles('cli/hq.py') != ''`. `checks.yml` is copied into business repos, and the guard keeps
  them from running a second, pointless test pass. It uses `actions/setup-python@v5` with
  `"3.9"`; Python 3.9 is past end of life, so if GitHub drops its 3.9 build for `ubuntu-latest`,
  this step fails loudly rather than silently skipping.
- Fix 1 (check-1 defect 1): the tests now import the installed `hq` when there is one.
  `tests/conftest.py` tries `import hq` first and puts `cli/` on `sys.path` only when that fails,
  so a plain checkout with no install still works. `roadmap_page` is not in the package, so
  `test_roadmap_page.py` keeps its own `cli/` path line. The new test asks a clean Python, run from
  a temp folder, where `hq` installs, and compares that with the `hq` the suite loaded. It reads no
  package metadata, because a pip build leaves `cli/hq_cli.egg-info` behind, and that points back
  at the checkout once `cli/` is on the path. On Python 3.9 with `.[test]` installed: 141 passed.
  With the old import order: the new test fails.
- Fix 2 (check-2 defect 1): the tests that launch `hq` as a separate process now run the
  `hq.py` the suite imported, so the installed copy when there is one (`HQ` in
  `test_instance.py`, `run` in `test_projects.py`). `test_packaged_files_are_clean` still reads
  the checkout's `cli/hq.py`, because it checks the files that go into the package. The test from
  fix 1 now also checks `HQ`. On Python 3.9 with `.[test]` installed: 141 passed, and the
  checker's audit-hook command shows only site-packages `hq.py`. With `HQ` pointed back at the
  checkout: that test fails.
- `test_scores_keeps_route_and_scorecard_help` fails when pytest runs from outside the repo
  (it finds no hq instance from the working directory). True on 3.14 too and not from this
  change; run pytest from the repo root.
- Tests: one for Row 3 (the pyproject line) and one for Row 4 (the CI steps). Rows 1 and 2 need a
  3.9 interpreter; the new CI steps are their standing test.

Yes: done · "yes" · 2026-11-23

jflow: 7 sessions · 2 fix rounds · 5 rows · 0 accepted · check 2 defects · net code +0 · tests +29 · docs +0

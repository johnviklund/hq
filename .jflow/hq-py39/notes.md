# hq-py39 notes

- The code already ran on Python 3.9: `cli/hq.py` uses `from __future__ import annotations`, and
  `cli/roadmap_page.py` imports cleanly on 3.9. The only blocker was `requires-python = ">=3.10"`.
  pyyaml, markdown and pytest 8 all resolve on 3.9, so no dependency changed and no Ask first
  item came up.
- CI: the 3.9 run is two extra steps in the `tests` job, after the current run, guarded by
  `hashFiles('cli/hq.py') != ''`. `checks.yml` is copied into business repos, and the guard keeps
  them from running a second, pointless test pass. It uses `actions/setup-python@v5` with
  `"3.9"`; Python 3.9 is past end of life, so if GitHub drops its 3.9 build for `ubuntu-latest`,
  this step fails loudly rather than silently skipping.
- The tests put `cli/` first on `sys.path`, so under an installed package they import the repo's
  source, not the copy in site-packages. Both are the same file, and Row 1 exercises the installed
  `hq` entry point directly. Left as is.
- `test_scores_keeps_route_and_scorecard_help` fails when pytest runs from outside the repo
  (it finds no hq instance from the working directory). True on 3.14 too and not from this
  change; run pytest from the repo root.
- Tests: one for Row 3 (the pyproject line) and one for Row 4 (the CI steps). Rows 1 and 2 need a
  3.9 interpreter; the new CI steps are their standing test.

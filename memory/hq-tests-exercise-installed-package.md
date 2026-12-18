# HQ package tests must exercise the installed module in imports and subprocesses
Applies when: The Python 3.9 suite passed after installation, but independent checks found checkout imports and subsequently found CLI subprocesses launching the checkout.
Root cause: Tests inserted cli/ into sys.path unconditionally and subprocess helpers hard-coded the source path. Build-generated egg-info also made package metadata an unreliable indicator of the loaded module.
Fix: Try importing hq before adding cli/ as a fallback. Launch subprocesses using sys.modules['hq'].__file__. Compare the loaded path with a clean interpreter started from a temporary directory. Keep source-file hygiene checks pointed at the checkout and run pytest from the repository root.
Evidence: dream:jflow/hq/hq-py39
Occurrences: 1 · Last confirmed: 2026-12-18 · Status: active

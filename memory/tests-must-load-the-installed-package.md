# Verify that package tests exercise the installed artifact
Applies when: The test suite passed after a fresh install, but both the imported module path and the CLI subprocess path pointed into the checkout.
Root cause: Tests put the source directory on the import path and launched the CLI from a hard-coded checkout path. Build-generated egg-info could also point back to the checkout.
Fix: Import the package first and add the source directory only as a fallback for checkout-only runs. Launch CLI subprocesses from the imported module's file. Compare the suite's import path with a clean interpreter started outside the checkout, and audit which script subprocesses execute.
Evidence: dream:jflow/hq/hq-py39
Occurrences: 1 · Last confirmed: 2026-11-30 · Status: active

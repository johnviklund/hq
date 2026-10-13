---
title: CI was green although the repo had no tests
tags: [ci, tests, mvp]
applies-to: all
status: promoted
source: ["hq bootstrap review, see DECISIONS.md 2026-10-13"]
created: 2026-10-13
last-confirmed: 2026-10-13
promoted-to: skills/engineering/build-and-deploy/SKILL.md
---

**Symptom:** the `tests` job passed in a repo with no tests at all.

**Cause:** the original `checks.yml` echoed "no tests" and treated pytest exit code 5 (no tests collected) as success.

**Fix:** business repos set the repo variable `REQUIRE_TESTS=true`; `checks.yml` then fails when no tests run.
